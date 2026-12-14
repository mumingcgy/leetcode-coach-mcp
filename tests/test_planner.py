import json
import re
from dataclasses import replace
from datetime import date, timedelta

import pytest

from leetcode_coach_mcp.client import Client, CoachError
from leetcode_coach_mcp.config import Config
from leetcode_coach_mcp.models import Candidate, Mistake, Problem
from leetcode_coach_mcp.planner import (
    ALIASES,
    SNAPSHOT,
    get_company_problems,
    import_company_list,
    normalize_company,
)
from leetcode_coach_mcp.planner import generate_company_study_plan as plan
from leetcode_coach_mcp.storage import Storage


@pytest.mark.parametrize("company", list(ALIASES))
def test_snapshot(company):
    rows = SNAPSHOT[company]
    assert 25 <= len(rows) <= 35
    assert len({x["title_slug"] for x in rows}) == len(rows)
    for alias in [company, *ALIASES[company]]:
        assert normalize_company(" " + alias.upper() + " ") == company
    for r in rows:
        assert re.fullmatch("[a-z0-9-]+", r["title_slug"])
        assert r["tags"] and r["interview_note"] and 1 <= r["frequency"] <= 5
        assert r["difficulty"] in {"Easy", "Medium", "Hard"}


def test_catalog(config, db):
    c = Client(config, db)
    row = {
        "title_slug": " LRU Cache ",
        "difficulty": "hard",
        "title": "覆盖",
        "tags": ["Hash Table"],
        "frequency": 1,
    }
    import_company_list(db, "tt", [row])
    result = get_company_problems(c, "字节", difficulty="Hard", tag="Hash Table")
    match = next(x for x in result["problems"] if x["title_slug"] == "lru-cache")
    assert (
        match["title"] == "覆盖"
        and match["url"] == "https://leetcode.cn/problems/lru-cache/"
    )
    db.mark_solved(["lru-cache"])
    assert (
        result["total"]
        == get_company_problems(c, "tt", difficulty="hard", tag="hash-table")["total"]
        + 1
    )
    all_rows = get_company_problems(c, "tt", limit=100, only_unsolved=False)
    assert all_rows["total"] == len(SNAPSHOT["bytedance"])
    statuses = {r["title_slug"]: r["solved"] for r in all_rows["problems"]}
    assert statuses["lru-cache"] is True and statuses["two-sum"] is False
    remaining = get_company_problems(c, "tt", limit=100)["problems"]
    assert len(remaining) == len(statuses) - 1
    assert all(
        r["solved"] is False and r["title_slug"] != "lru-cache" for r in remaining
    )


@pytest.mark.parametrize(
    "ext,blank", [("csv", ""), ("csv", "  "), ("json", None), ("json", "  ")]
)
def test_import_optional_defaults(tmp_path, db, ext, blank):
    path = tmp_path / ("defaults." + ext)
    fields = ["title", "frequency", "tags", "difficulty", "interview_note"]
    if ext == "csv":
        data = (
            "title_slug,"
            + ",".join(fields)
            + "\nTwo Sum,"
            + ",".join([blank] * len(fields))
        )
    else:
        data = json.dumps([{"title_slug": "Two Sum", **dict.fromkeys(fields, blank)}])
    path.write_text(data, encoding="utf8")
    import_company_list(db, "sample", file_path=str(path))
    assert db.company_rows() == [
        {
            "company": "sample",
            "title_slug": "two-sum",
            "title": "two-sum",
            "difficulty": "Medium",
            "tags": [],
            "frequency": 3,
            "interview_note": "",
        }
    ]


def test_import(tmp_path, db, config):
    src = tmp_path / "x.json"
    src.write_text(json.dumps([{"title_slug": "test-one", "tags": ["array"]}]))
    import_company_list(db, "New Co", file_path=str(src))
    csv = tmp_path / "list.csv"
    csv.write_text(
        "title_slug,title,frequency,tags,difficulty,interview_note\ntest-two,测试,4,array|stack,Easy,边界",
        encoding="utf-8-sig",
    )
    import_company_list(db, "newco", file_path=str(csv))
    assert len(db.company_rows()) == 2
    import_company_list(db, "newco", file_path=str(csv), merge=False)
    assert db.company_rows()[0]["tags"] == ["array", "stack"]
    for bad in [
        {"title_slug": "../x"},
        {"title_slug": "x", "frequency": 6},
        {"title_slug": "x", "frequency": 0},
        {"title_slug": "x", "frequency": True},
        {"title_slug": "x", "tags": False},
        {"title_slug": "x", "difficulty": False},
        {"title_slug": "x", "title": "<script>"},
        {"title_slug": "x", "interview_note": "bad<>"},
        {"title_slug": "x", "tags": ["!"]},
        {"title_slug": "x", "difficulty": "unknown"},
    ]:
        with pytest.raises(CoachError):
            import_company_list(db, "newco", [bad], merge=False)
    assert len(db.company_rows()) == 1
    src.write_bytes(b" " * (2 * 1024 * 1024 + 1))
    with pytest.raises(CoachError):
        import_company_list(db, "newco", file_path=str(src))
    with pytest.raises(CoachError):
        import_company_list(db, "newco", file_path=str(tmp_path / "text.md"))


def test_calendar(config, db, monkeypatch):
    today = date(2026, 12, 31)
    monkeypatch.setattr(Config, "today", lambda self: today)
    client = Client(config, db)
    rows = [
        {"title_slug": slug, "tags": ["stack"], "frequency": 4}
        for slug in ["old", "tomorrow", "common", "done", "related"]
    ]
    import_company_list(db, "alpha", rows)
    import_company_list(db, "beta", [rows[2]])
    db.mark_solved(["done", "old"])
    for slug, offset in [("old", -7), ("tomorrow", 0), ("outside", 2)]:
        db.save(
            Mistake(
                title_slug=slug,
                title=slug,
                difficulty="Easy",
                tags=["stack"],
                error_type="WA",
                root_cause="a",
                key_takeaway="b",
            ),
            today + timedelta(days=offset),
        )
    db.cache(
        Problem(
            title_slug="old",
            title="old",
            difficulty="Easy",
            url="",
            markdown="",
            hints=[],
            similar=[
                Candidate(title_slug="related", title="r", difficulty="Medium", url="")
            ],
        )
    )
    result = plan(
        client, "Alpha、beta,ALPHA", days=3, daily_target=1, focus_tags=["Stack"]
    )
    assert db.current_plan() == result
    assert Storage(replace(config, site="com")).current_plan() is None
    a, b, c = result["schedule"]
    assert [a["reviews"][0]["title_slug"], b["reviews"][0]["title_slug"]] == [
        "old",
        "tomorrow",
    ]
    assert not c["reviews"] and b["date"] == "2027-01-01"
    first = a["problems"][0]
    assert first["title_slug"] == "common" and first["companies"] == ["alpha", "beta"]
    assert first["priority"] == 8 * 2 + 3 * 2.5 + 3 + 4
    assert b["problems"][0]["similar_to_mistake_bonus"] == 3 and not c["problems"]
    assert result["scheduled_count"] == 2
    preview = plan(
        client,
        ["alpha"],
        days=1,
        daily_target=10,
        include_reviews=False,
        save_plan=False,
    )
    assert preview["scheduled_count"] == 4 and not preview["schedule"][0]["reviews"]
    assert db.current_plan() == result


@pytest.mark.parametrize("days,target", [(0, 3), (91, 1), (1, 0), (2, 11)])
def test_bounds(config, db, days, target):
    with pytest.raises(CoachError):
        plan(Client(config, db), "阿里", days, target)


def test_phase_and_no_duplicates(config, db):
    rows = [
        {"title_slug": "p" + str(i), "difficulty": d}
        for i, d in enumerate(["Hard", "Easy", "Medium", "Easy", "Hard"])
    ]
    import_company_list(db, "sample", rows)
    result = plan(Client(config, db), "sample", days=5, daily_target=1)
    problems = [d["problems"][0] for d in result["schedule"]]
    assert len({p["title_slug"] for p in problems}) == 5
    assert problems[0]["difficulty"] == "Easy" and problems[2]["difficulty"] != "Easy"
