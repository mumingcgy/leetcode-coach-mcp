import json
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest

from leetcode_coach_mcp.client import Client, CoachError
from leetcode_coach_mcp.models import Mistake
from leetcode_coach_mcp.recommender import PLANS, recommend


@pytest.mark.parametrize("site", ["cn", "com"])
async def test_ranking(config, site):
    from leetcode_coach_mcp.storage import Storage

    cfg = replace(config, site=site, username="")
    db = Storage(cfg)

    def row(slug, **extra):
        return {
            "titleSlug": slug,
            "difficulty": "MEDIUM",
            "topicTags": [{"slug": "array"}],
            **extra,
        }

    def handler(req):
        if b"Catalog" in req.content:
            key = (
                "problemsetQuestionList" if site == "cn" else "problemsetQuestionListV2"
            )
            data = {
                key: {
                    "questions": [
                        row("3sum"),
                        row("jump-game"),
                        row("two-sum", difficulty="EASY"),
                        row("rotate-array", paidOnly=True),
                        row("group-anagrams", topicTags=[]),
                        row("merge-intervals", status="AC"),
                        row("outside"),
                        row("product-of-array-except-self"),
                    ]
                }
            }
        else:
            data = {
                "question": row(
                    "x", similarQuestions=[row("product-of-array-except-self")]
                )
            }
        return httpx.Response(200, json={"data": data})

    c = Client(cfg, db, httpx.MockTransport(handler))
    await c.problem("x")
    db.mark_solved(["jump-game"])
    db.save(
        Mistake(
            title_slug="x",
            title="X",
            difficulty="Easy",
            tags=["array"],
            error_type="WA",
            root_cause="a",
            key_takeaway="b",
        ),
        cfg.today() - timedelta(days=1),
    )
    r = await recommend(c, 5, "medium", "array", "hot100")
    assert r["due_count"] == 1
    assert [p["title_slug"] for p in r["recommendations"]] == [
        "product-of-array-except-self",
        "3sum",
    ]
    assert "薄弱" in r["recommendations"][0]["reason"]
    assert len(PLANS["hot100"]) == 100 and len(PLANS["interview150"]) == 150


def seed_note(config, db, tags):
    db.save(
        Mistake(
            title_slug="original",
            title="Original",
            difficulty="Easy",
            tags=tags,
            error_type="WA",
            root_cause="a",
            key_takeaway="b",
        ),
        config.today(),
    )


async def test_normalized_filters(config, db):
    def handler(req):
        filters = json.loads(req.content)["variables"]["filters"]
        assert filters["tags"] == ["hash-table"]
        rows = [
            {"titleSlug": slug, "topicTags": [{"slug": "hash-table"}]}
            for slug in ("outside", "two-sum")
        ]
        return httpx.Response(
            200, json={"data": {"problemsetQuestionList": {"questions": rows}}}
        )

    client = Client(replace(config, username=""), db, httpx.MockTransport(handler))
    result = await recommend(client, 1, None, " Hash Table ", " HOT100 ")
    assert [r["title_slug"] for r in result["recommendations"]] == ["two-sum"]


async def test_both_weak_tags_compete_for_one_slot(config, db):
    seed_note(config, db, ["array", "graph"])
    calls = []

    def handler(req):
        body = json.loads(req.content)
        if "Catalog" in body["query"]:
            v = body["variables"]
            focus = v["filters"]["tags"][0]
            calls.append((focus, v["skip"]))
            tags = ["array"] if focus == "array" else ["array", "graph"]
            row = {
                "titleSlug": focus + "-problem",
                "topicTags": [{"slug": t} for t in tags],
            }
            data = {"problemsetQuestionList": {"questions": [row]}}
        else:
            data = {"question": {"titleSlug": "original"}}
        return httpx.Response(200, json={"data": data})

    client = Client(replace(config, username=""), db, httpx.MockTransport(handler))
    result = await recommend(client, 1, None, None, None)
    assert calls == [("array", 0), ("graph", 0)]
    assert result["recommendations"][0]["title_slug"] == "graph-problem"


@pytest.mark.parametrize("case", ["expired", "denied", "missing", "solved", "new"])
async def test_similar_status(config, db, case):
    seed_note(config, db, [])

    def handler(req):
        body = json.loads(req.content)
        data = {"userStatus": {"isSignedIn": True}}
        if "Catalog" in body["query"]:
            data["problemsetQuestionList"] = {"questions": []}
        elif "Status(" in body["query"]:
            if case == "denied":
                return httpx.Response(403)
            assert "userStatus" in body["query"] and "isSignedIn" in body["query"]
            data["userStatus"]["isSignedIn"] = case != "expired"
            data["question"] = (
                None
                if case == "missing"
                else {"status": "AC" if case == "solved" else None}
            )
        else:
            slug = body["variables"]["slug"]
            data["question"] = {
                "titleSlug": slug,
                "similarQuestions": [{"titleSlug": "related"}],
            }
        return httpx.Response(200, json={"data": data})

    client = Client(
        replace(config, session="test-session"), db, httpx.MockTransport(handler)
    )
    if case == "expired":
        with pytest.raises(CoachError, match="登录状态无效"):
            await recommend(client, 1, None, None, None)
        return
    result = await recommend(client, 1, None, None, None)
    assert [r["title_slug"] for r in result["recommendations"]] == (
        ["related"] if case == "new" else []
    )
    assert db.solved() == ({"related"} if case == "solved" else set())
    assert bool(result["warnings"]) == (case in {"missing", "denied"})
