from dataclasses import replace
from datetime import date, timedelta

from leetcode_coach_mcp.models import Mistake
from leetcode_coach_mcp.storage import Storage


def test_schedule(db, config):
    day = date(2026, 1, 31)
    m = Mistake(
        title_slug="a",
        title="A",
        difficulty="Easy",
        tags=["array", "array"],
        error_type="WA",
        root_cause="index",
        key_takeaway="check",
    )
    db.save(m, day)
    assert not db.due(day) and len(db.due(day, 1)) == 1
    assert Storage(replace(config, site="com")).notes() == []
    assert db.weak_tags() == [{"tag": "array", "weight": 1}]
    for i, n in enumerate([1, 3, 7, 14, 30]):
        day += timedelta(days=n)
        assert not db.due(day - timedelta(days=1))
        assert db.due(day)[0]["stage"] == i
        result = db.review("a", True, "done", day)
    assert result["mastered"] and not db.due(day, 365) and not db.weak_tags()
    result = db.review("a", False, "again", day)
    assert result["stage"] == 0 and not result["mastered"]
    assert db.due(day + timedelta(days=9))[0]["failures"] == 1
    assert db.weak_tags()[0]["weight"] == 2
    db.save(m.model_copy(update={"title": "updated"}), day)
    assert [x["title"] for x in db.notes()] == ["updated"]
    with db.transaction() as conn:
        assert conn.execute("select count(*) from reviews").fetchone()[0] == 6
