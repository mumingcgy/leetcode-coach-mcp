import asyncio
import json
import os
from dataclasses import replace
from datetime import date

import httpx
from mcp.shared.memory import create_connected_server_and_client_session

from leetcode_coach_mcp.config import Config
from leetcode_coach_mcp.server import create_server


def mock(request):
    q = json.loads(request.content)["query"]
    problem = {
        "titleSlug": "two-sum",
        "title": "Sum",
        "difficulty": "Easy",
        "topicTags": [{"slug": "array"}],
        "content": "<p>test</p>",
    }
    if "Recent" in q:
        data = {
            "recentACSubmissions": [{"submitTime": 1704067200, "question": problem}]
        }
    elif "Catalog" in q:
        data = {"problemsetQuestionList": {"questions": [problem]}}
    elif "History" in q:
        data = {
            "userStatus": {"isSignedIn": True},
            "submissionList": {
                "hasNext": False,
                "submissions": [
                    {
                        "id": i,
                        "titleSlug": "two-sum",
                        "statusDisplay": status,
                        "timestamp": 1704067200,
                    }
                    for i, status in enumerate(
                        ["Accepted", "Time Limit Exceeded", "Wrong Answer"], 1
                    )
                ],
            },
        }
    elif "Failure" in q:
        data = {"submissionDetails": {"lastTestcase": "1", "code": "return 2"}}
    else:
        data = {"question": problem}
    return httpx.Response(200, json={"data": data})


async def test_mcp(config):
    server = create_server(config, httpx.MockTransport(mock))
    async with create_connected_server_and_client_session(server) as s:
        assert len((await s.list_tools()).tools) == 12
        assert len((await s.list_resources()).resources) == 4
        assert len((await s.list_prompts()).prompts) == 4

        async def call(name, **kwargs):
            result = await s.call_tool(name, kwargs)
            assert not result.isError
            return result.structuredContent

        summary = await call("get_today_summary", date="2024-01-01")
        assert summary["completed"] == 1 and summary["non_ac"] is None
        assert "save_mistake_note" in (await call("get_wrong_submissions"))["error"]
        assert (await call("get_problem_detail", title_slug="two-sum"))[
            "markdown"
        ] == "test"
        assert not (await call("recommend_problems"))["recommendations"]
        slug = {"title_slug": "two-sum"}
        result = await call(
            "save_mistake_note",
            **slug,
            error_type="WA",
            root_cause="loop",
            key_takeaway="bound",
        )
        assert result["tags"] == ["array"]
        assert result["note_path"] and "related_agent_topics" in result
        assert (
            await call(
                "import_company_list",
                company="extra",
                items=[{"title_slug": "two-sum"}],
            )
        )["imported"] == 1
        assert (await call("get_company_problems", company="字节"))["problems"]
        plan = await call(
            "generate_company_study_plan", companies="字节、小红书", days=2
        )
        assert len(plan["schedule"]) == 2
        assert (await call("export_mistake_notes"))["count"] == 1
        normalized = await call("export_mistake_notes", title_slug=" TWO-Sum ")
        assert normalized["title_slug"] == "two-sum"
        assert (
            await call("get_company_problems", company="extra", only_unsolved=False)
        )["problems"][0]["solved"] is True
        assert (await call("cross_reference_interview_kb", query="RAG"))["topics"]
        for path in ("plans/current", "companies/catalog"):
            data = json.loads(
                (await s.read_resource("leetcode://" + path)).contents[0].text
            )
            assert (
                data == plan if path == "plans/current" else len(data["companies"]) == 5
            )
        assert (await call("get_due_reviews", include_upcoming_days=1))["count"] == 1
        assert (await call("record_review_result", **slug, passed=True))["stage"] == 1
        for path in ("profile/weak-tags", "reviews/today"):
            data = json.loads(
                (await s.read_resource("leetcode://" + path)).contents[0].text
            )
            assert bool(data) == path.startswith("profile")
        for p in (await s.list_prompts()).prompts:
            prompt = await s.get_prompt(
                p.name,
                {"company": "腾讯"}
                if p.name == "company_interview_sprint"
                else {}
                if p.name == "daily_review_report"
                else slug,
            )
            assert "get_" in prompt.messages[0].content.text


async def test_private(config, monkeypatch):
    monkeypatch.setattr(Config, "today", lambda self: date(2024, 1, 1))
    server = create_server(
        replace(config, session="fake", site="com"), httpx.MockTransport(mock)
    )
    async with create_connected_server_and_client_session(server) as s:
        r = (await s.call_tool("get_today_summary", {})).structuredContent
        assert r["completed"] == r["ac"] == r["difficulty"]["Easy"] == 1
        assert r["non_ac"] == 2 and r["problems"][0]["attempts"] == 3
        for code in [True, False]:
            r = (
                await s.call_tool("get_wrong_submissions", {"include_code": code})
            ).structuredContent
            assert r["frequent_tags"] == {"array": 2}
            assert ("code" in r["submissions"][0]) == code


async def test_offline_save(config):
    def offline(req):
        return httpx.Response(403)

    server = create_server(config, httpx.MockTransport(offline))
    async with create_connected_server_and_client_session(server) as s:
        r = await s.call_tool(
            "save_mistake_note",
            {
                "title_slug": "offline",
                "error_type": "WA",
                "root_cause": "a",
                "key_takeaway": "b",
            },
        )
        assert r.structuredContent["title"] == "offline"


async def test_cli_stdio(tmp_path):
    messages = [
        {
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1"},
            },
        },
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith("LEETCODE_")}
    env.update(
        LEETCODE_DB_PATH=str(tmp_path / "cli.db"),
        LEETCODE_SESSION="fake-private",
        LEETCODE_CSRF_TOKEN="fake-other",
    )
    proc = await asyncio.create_subprocess_exec(
        "leetcode-coach-mcp",
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(25):
            for m in messages:
                proc.stdin.write((json.dumps(dict(m, jsonrpc="2.0")) + "\n").encode())
                await proc.stdin.drain()
                if "id" not in m:
                    continue
                line = await proc.stdout.readline()
                assert b"fake-" not in line
                response = json.loads(line)
                assert response["id"] == m["id"]
                if m["id"] == 1:
                    assert "capabilities" in response["result"]
                else:
                    assert len(response["result"]["tools"]) == 12
            proc.stdin.close()
            out, err = await proc.communicate()
            assert proc.returncode == 0 and not out and b"fake-" not in err
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


async def test_normalized_slugs(config):
    requests = []

    def handler(req):
        requests.append(json.loads(req.content)["variables"]["slug"])
        return mock(req)

    server = create_server(config, httpx.MockTransport(handler))
    async with create_connected_server_and_client_session(server) as session:
        detail = await session.call_tool(
            "get_problem_detail", {"title_slug": "  TWO-Sum  "}
        )
        assert detail.structuredContent["title_slug"] == "two-sum"
        for slug in (" Two-SUM ", "two-sum"):
            saved = await session.call_tool(
                "save_mistake_note",
                {
                    "title_slug": slug,
                    "error_type": "WA",
                    "root_cause": "index",
                    "key_takeaway": "check",
                },
            )
            assert saved.structuredContent["title_slug"] == "two-sum"
        due = await session.call_tool("get_due_reviews", {"include_upcoming_days": 1})
        assert due.structuredContent["count"] == 1
        result = await session.call_tool(
            "record_review_result", {"title_slug": "  TWO-SUM ", "passed": True}
        )
        assert result.structuredContent["stage"] == 1
    assert requests == ["two-sum"]
