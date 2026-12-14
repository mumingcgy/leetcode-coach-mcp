import json
from dataclasses import replace
from datetime import date, datetime

import httpx
import pytest

from leetcode_coach_mcp.client import Client, CoachError
from leetcode_coach_mcp.config import Config
from leetcode_coach_mcp.storage import Storage


@pytest.mark.parametrize("site", ["cn", "com"])
async def test_daily_and_cache(config, site):
    cfg = replace(config, site=site)
    calls = []

    def respond(request):
        assert "cookie" not in request.headers
        assert request.url.host == "leetcode." + site
        calls.append(request)
        record = {"question": {"titleSlug": "two-sum"}}
        if len(calls) == 1:
            data = (
                {"todayRecord": [record]}
                if site == "cn"
                else {"activeDailyCodingChallengeQuestion": record}
            )
        else:
            data = {
                "question": {
                    "titleSlug": "two-sum",
                    "title": "Sum",
                    "translatedTitle": "求和",
                    "difficulty": "Easy",
                    "translatedContent": "<p>中文</p><script>bad</script>",
                    "content": "<p>English</p>",
                    "hints": ["<code>x</code>"],
                    "similarQuestions": json.dumps([{"titleSlug": "3sum"}]),
                }
            }
        return httpx.Response(200, json={"data": data})

    c = Client(cfg, Storage(cfg), httpx.MockTransport(respond))
    p = await c.problem(daily=True)
    assert p.markdown == ("中文" if site == "cn" else "English")
    assert p.hints == ["`x`"] and p.similar[0].url.endswith("/3sum/")
    assert p == await c.problem("two-sum") and len(calls) == 2


@pytest.mark.parametrize("site", ["cn", "com"])
@pytest.mark.parametrize("tz", ["Asia/Shanghai", "America/New_York"])
async def test_midnight(config, site, tz):
    cfg = replace(config, site=site, timezone=tz)
    start = int(datetime(2026, 3, 8, tzinfo=cfg.zone).timestamp())
    end = int(datetime(2026, 3, 9, tzinfo=cfg.zone).timestamp())

    def handler(req):
        ts = [end, end - 1, start, start - 1]
        if site == "cn":
            assert req.url.path == "/graphql/noj-go/"
            data = {
                "recentACSubmissions": [
                    {"submitTime": t, "question": {"titleSlug": "x"}} for t in ts
                ]
            }
        else:
            data = {
                "recentAcSubmissionList": [
                    {"timestamp": str(t), "titleSlug": "x"} for t in ts
                ]
            }
        return httpx.Response(200, json={"data": data})

    c = Client(cfg, Storage(cfg), httpx.MockTransport(handler))
    d = date(2026, 3, 8)
    assert [s.timestamp for s in await c.submissions(d, d)] == [end - 1, start]


@pytest.mark.parametrize("site", ["cn", "com"])
async def test_history(config, site):
    cfg = replace(config, site=site, session="private-value", csrf="private-token")

    def respond(req):
        assert (
            req.headers["x-csrftoken"] == cfg.csrf
            and cfg.session in req.headers["cookie"]
        )
        request = json.loads(req.content)
        v = request["variables"]
        if "Failure" in request["query"]:
            assert isinstance(v["id"], str if site == "cn" else int)
            info = {"lastTestcase": "[1]", "runtimeError": "oops"}
            data = (
                {
                    "submissionDetail": {
                        "outputDetail": info,
                        "question": {"titleSlug": "x"},
                        "code": "secret",
                    }
                }
                if site == "cn"
                else {"submissionDetails": {**info, "code": "secret"}}
            )
        else:
            assert v["key"] == ("next" if v["offset"] else "")
            row = {
                "id": v["offset"] + 1,
                "timestamp": "1704067200",
                "statusDisplay": "Wrong Answer" if v["offset"] else "Accepted",
            }
            row.update(
                {"url": "/submissions/detail/1/"}
                if site == "cn"
                else {"titleSlug": "x"}
            )
            data = {
                "userStatus": {"isSignedIn": True},
                "submissionList": {
                    "submissions": [row],
                    "lastKey": "next",
                    "hasNext": not v["offset"],
                },
            }
        return httpx.Response(200, json={"data": data})

    c = Client(cfg, Storage(cfg), httpx.MockTransport(respond))
    d = date(2024, 1, 1)
    rows = await c.submissions(d, d, wrong_limit=1)
    assert len(rows) == 1 and rows[0].title_slug == "x" and not rows[0].accepted
    assert "code" not in (await c.failure(2, False))[1]
    assert (await c.failure(2, True))[1] == {
        "code": "secret",
        "runtimeError": "oops",
        "lastTestcase": "[1]",
    }


async def test_secrets_and_retry(config, capsys, caplog):
    cfg = replace(config, session="fake-session", csrf="fake-csrf")
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout(cfg.session)
        return httpx.Response(
            200, json={"errors": [{"message": cfg.csrf + cfg.session}]}
        )

    c = Client(cfg, Storage(cfg), httpx.MockTransport(handler))
    with pytest.raises(CoachError) as err:
        await c.problem("x")
    assert len(calls) == 2
    assert err.value.__context__ is None
    output = repr(cfg) + str(err.value) + caplog.text + str(capsys.readouterr())
    assert cfg.session not in output and cfg.csrf not in output


def test_reject_header_injection():
    with pytest.raises(ValueError) as e:
        Config(session="a; fake=secret")
    assert "secret" not in str(e.value)


@pytest.mark.parametrize("operation", ["catalog", "history", "echo"])
async def test_expired_or_echo(config, operation):
    cfg = replace(config, session="fake-test-secret")

    def handler(req):
        return httpx.Response(
            200,
            json={
                "data": {
                    "userStatus": {"isSignedIn": False},
                    "question": {
                        "titleSlug": "x",
                        "content": cfg.session if operation == "echo" else "ok",
                    },
                }
            },
        )

    c = Client(cfg, Storage(cfg), httpx.MockTransport(handler))
    with pytest.raises(CoachError) as err:
        if operation == "catalog":
            await c.catalog(None, None)
        elif operation == "history":
            await c.submissions(date.today(), date.today())
        else:
            await c.problem("x")
    assert cfg.session not in str(err.value)
    assert "???" not in str(err.value)
    assert str(err.value) == (
        "上游响应包含敏感凭据，已拦截并拒绝返回"
        if operation == "echo"
        else "登录状态无效，请更新 LEETCODE_SESSION 并检查站点"
    )
    assert not c.db.cached("x")


@pytest.mark.parametrize(
    "site,data",
    [
        ("cn", {"todayRecord": []}),
        ("cn", {"todayRecord": None}),
        ("cn", {"todayRecord": [{"question": None}]}),
        ("com", {"activeDailyCodingChallengeQuestion": None}),
        ("com", {"activeDailyCodingChallengeQuestion": {"question": {}}}),
    ],
)
async def test_missing_daily(config, site, data):
    cfg = replace(config, site=site)
    c = Client(
        cfg,
        Storage(cfg),
        httpx.MockTransport(lambda req: httpx.Response(200, json={"data": data})),
    )
    with pytest.raises(CoachError, match="每日一题"):
        await c.problem(daily=True)


@pytest.mark.parametrize("page", [None, {}, {"submissions": None}])
async def test_missing_history(config, page):
    cfg = replace(config, session="private-session")
    data = {"userStatus": {"isSignedIn": True}, "submissionList": page}
    c = Client(
        cfg,
        Storage(cfg),
        httpx.MockTransport(lambda req: httpx.Response(200, json={"data": data})),
    )
    with pytest.raises(CoachError, match="提交列表"):
        await c.submissions(date(2026, 1, 1), date(2026, 1, 1))


@pytest.mark.parametrize("site", ["cn", "com"])
@pytest.mark.parametrize("group", [None, {}, {"questions": None}, {"questions": []}])
async def test_missing_catalog(config, site, group):
    cfg = replace(config, site=site)
    key = "problemsetQuestionList" if site == "cn" else "problemsetQuestionListV2"
    c = Client(
        cfg,
        Storage(cfg),
        httpx.MockTransport(
            lambda req: httpx.Response(200, json={"data": {key: group}})
        ),
    )
    if group == {"questions": []}:
        assert await c.catalog(None, None) == []
    else:
        with pytest.raises(CoachError, match="题库列表"):
            await c.catalog(None, None)
