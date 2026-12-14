from dataclasses import replace
from pathlib import Path

import httpx
import pytest
import yaml
from mcp.shared.memory import create_connected_server_and_client_session

from leetcode_coach_mcp.client import Client, CoachError
from leetcode_coach_mcp.config import Config
from leetcode_coach_mcp.knowledge_bridge import (
    END,
    START,
    TOPICS,
    scan_kb,
)
from leetcode_coach_mcp.knowledge_bridge import cross_reference_interview_kb as cross
from leetcode_coach_mcp.models import Mistake
from leetcode_coach_mcp.notes import export_mistake_notes as export
from leetcode_coach_mcp.server import create_server


@pytest.fixture
def local(config, db, tmp_path):
    folder = tmp_path / "kb"
    folder.mkdir()
    cfg = replace(config, interview_kb_dir=folder)
    (folder / "cache.md").write_bytes(
        "---\r\ntags: [LRU, 缓存]\r\n---\r\n# 缓存设计\r\n正文\r\n".encode()
    )
    (folder / "search.md").write_text("# RAG\n多路召回融合", encoding="utf8")
    for slug in ("lru-cache", "merge-k-sorted-lists"):
        db.save(
            Mistake(
                title_slug=slug,
                title="测试: #1",
                difficulty="Medium",
                tags=["linked-list"],
                error_type="WA",
                root_cause="根因",
                key_takeaway="模板",
                wrong_code_snippet="return 1",
            ),
            cfg.today(),
        )
    return Client(cfg, db)


def test_paths(monkeypatch):
    monkeypatch.setenv("LEETCODE_NOTES_DIR", " ~/notes ")
    monkeypatch.setenv("LEETCODE_INTERVIEW_KB_DIR", " ~/kb ")
    cfg = Config.from_env()
    assert (
        cfg.notes_dir == Path.home() / "notes"
        and cfg.interview_kb_dir == Path.home() / "kb"
    )
    monkeypatch.setenv("LEETCODE_NOTES_DIR", " ")
    monkeypatch.setenv("LEETCODE_INTERVIEW_KB_DIR", " ")
    cfg = Config.from_env()
    assert cfg.notes_dir == Config.notes_dir and cfg.interview_kb_dir is None


def test_export(local):
    out = export(local)
    assert out["count"] == 2
    p = local.cfg.notes_dir / "lru-cache.md"
    front, body = p.read_text(encoding="utf8").split("---", 2)[1:]
    meta = yaml.safe_load(front)
    assert meta["stage"] == 0 and not meta["mastered"] and meta["title"] == "测试: #1"
    assert "bytedance" in meta["companies"] and "cache" in meta["related_agent_topics"]
    assert all(
        x in body
        for x in (
            "[[cache]]",
            "../kb/cache.md",
            "https://leetcode.cn/problems/lru-cache/",
            "return 1",
            "根因",
            "模板",
            "5/5",
        )
    )
    index = Path(out["index_path"])
    assert "linked-list" in index.read_text(encoding="utf8")
    local.db.review("lru-cache", True, "", local.cfg.today())
    index.write_text("old")
    export(local, "lru-cache", False)
    assert index.read_text() == "old" and "stage: 1" in p.read_text(encoding="utf8")
    export(local)
    assert "lru-cache.md" in index.read_text(encoding="utf8")


@pytest.mark.parametrize(
    "slug", ["../evil", "a/b", "index", "CON", "bad.md", "xx\\file", ""]
)
def test_bad_slug(local, slug):
    with pytest.raises(CoachError):
        export(local, slug)


@pytest.mark.parametrize(
    "mention",
    [
        "参考 [[trapping-rain-water]]",
        "复习trapping-rain-water。",
        "---\nleetcode: TRAPPING-RAIN-WATER\n---\n",
        "---\nproblems: [trapping-rain-water]\n---\n",
        "---\ntags:\n  - trapping-rain-water\n---\n",
    ],
)
def test_explicit_reference_outside_topics(local, mention, monkeypatch, tmp_path):
    slug = "trapping-rain-water"
    kb = local.cfg.interview_kb_dir
    (kb / "water.md").write_text(mention, encoding="utf8")
    (kb / "noise.md").write_text(
        f"{slug}-ii prefix-{slug} x_{slug}\n{START}\n[[{slug}]]\n{END}", encoding="utf8"
    )
    local.db.save(
        Mistake(
            title_slug=slug,
            title="接雨水",
            difficulty="Hard",
            tags=["array"],
            error_type="WA",
            root_cause="边界",
            key_takeaway="双指针",
        ),
        local.cfg.today(),
    )
    monkeypatch.chdir(tmp_path)
    local.cfg = replace(local.cfg, interview_kb_dir=Path("kb"))
    result = cross(local, title_slug=slug)
    assert result["topics"] == []
    assert [doc["path"] for doc in result["documents"]] == ["water.md"]
    assert result["documents"][0]["score"] > 0
    path = Path(export(local, slug)["note_path"])
    text = path.read_text(encoding="utf8")
    assert "[[water]]" in text and "../kb/water.md" in text
    assert "暂无匹配专题。" not in text and "[[noise]]" not in text
    export(local)
    assert path.read_text(encoding="utf8") == text


def test_explicit_mention_ranks_above_topic(local):
    (local.cfg.interview_kb_dir / "manual.md").write_text(
        "[[lru-cache]]", encoding="utf8"
    )
    result = cross(local, title_slug="lru-cache")
    assert result["documents"][0]["path"] == "manual.md"
    assert result["documents"][1]["path"] == "cache.md"


def test_export_normalizes_slug(local):
    result = export(local, " LRU-Cache ")
    assert result["title_slug"] == "lru-cache"
    assert Path(result["note_path"]).name == "lru-cache.md"
    assert result["count"] == 1


def test_both_directions(local):
    assert len(TOPICS) >= 12
    result = cross(local, title_slug="lru-cache")
    assert result["topics"][0]["topic_id"] == "cache"
    assert result["documents"][0]["tags"] == ["LRU", "缓存"]
    assert result["company_problems"][0]["interview_note"]
    result = cross(local, query="RAG")
    assert result["documents"][0]["path"] == "search.md"
    assert result["mistakes"][0]["title_slug"] == "merge-k-sorted-lists"
    assert result["company_problems"]
    assert cross(local, query="Multi-Agent")["topics"][0]["topic_id"] == "dag"
    assert cross(local, query="上下文窗口")["topics"][0]["topic_id"] == "window"


def test_backlink(local):
    path = local.cfg.interview_kb_dir / "cache.md"
    original = path.read_bytes()
    args = {"title_slug": "lru-cache", "kb_file": "cache.md", "write_backlink": True}
    preview = cross(local, **args)["backlink"]
    assert (
        preview["dry_run"]
        and START in preview["preview"]
        and original == path.read_bytes()
    )
    assert cross(local, **args, dry_run=False)["backlink"]["written"]
    first = path.read_bytes()
    assert first.startswith(original) and first.count(START.encode()) == 1
    assert not cross(local, **args, dry_run=False)["backlink"]["changed"]
    assert first == path.read_bytes()
    path.write_bytes(first + b"END OF BODY")
    args["title_slug"] = "lfu-cache"
    cross(local, **args, dry_run=False)
    merged = path.read_bytes()
    assert merged.startswith(original) and merged.endswith(b"END OF BODY")
    assert merged.count(b"[[lru-cache]]") == merged.count(b"[[lfu-cache]]") == 1
    assert merged.count(END.encode()) == 1
    path.write_bytes(original + START.encode())
    with pytest.raises(CoachError):
        cross(local, **args, dry_run=False)
    assert path.read_bytes() == original + START.encode()


@pytest.mark.parametrize(
    "name", ["../escape.md", "test.txt", "foo/../cache.md", ".git/test.md"]
)
def test_reject_path(local, name):
    with pytest.raises(CoachError):
        cross(
            local,
            title_slug="lru-cache",
            kb_file=name,
            write_backlink=True,
            dry_run=False,
        )


def test_scan(local):
    folder = local.cfg.interview_kb_dir
    for n in (".git", "node_modules", ".hidden"):
        (folder / n).mkdir()
        (folder / n / "test.md").write_text("LRU")
    (folder / "huge.md").write_bytes(b"L" * (512 * 1024 + 1))
    (folder / "test.txt").write_text("LRU")
    assert len(scan_kb(folder)) == 2


def test_max_docs(local, monkeypatch):
    folder = local.cfg.interview_kb_dir
    monkeypatch.setattr(
        "leetcode_coach_mcp.knowledge_bridge.os.walk",
        lambda root: [(folder, [], ["cache.md"] * 501)],
    )
    assert len(scan_kb(folder)) == 500


def test_resolved_escape(local, tmp_path, monkeypatch):
    target = local.cfg.interview_kb_dir / "cache.md"
    outside = tmp_path / "external.md"
    original = Path.resolve

    def redirect(path, *args, **kwargs):
        return outside if path == target else original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirect)
    with pytest.raises(CoachError, match="超出"):
        cross(
            local,
            title_slug="lru-cache",
            kb_file="cache.md",
            write_backlink=True,
            dry_run=False,
        )
    assert not outside.exists()


def test_symlink(local, tmp_path):
    dest = tmp_path / "outside.md"
    dest.write_text("original")
    try:
        (local.cfg.interview_kb_dir / "link.md").symlink_to(dest)
    except OSError:
        # Exercise an escaping resolved path even without Windows symlink privileges.
        with pytest.raises(CoachError):
            cross(
                local,
                title_slug="lru-cache",
                kb_file=str(dest),
                write_backlink=True,
                dry_run=False,
            )
    else:
        with pytest.raises(CoachError):
            cross(
                local,
                title_slug="lru-cache",
                kb_file="link.md",
                write_backlink=True,
                dry_run=False,
            )
    assert dest.read_text() == "original"


async def test_auto_export_failure(config, db):
    def offline(req):
        raise AssertionError("unexpected HTTP")

    server = create_server(config, httpx.MockTransport(offline))
    args = {
        "title_slug": "lru-cache",
        "title": "LRU",
        "tags": ["design"],
        "difficulty": "Medium",
        "error_type": "WA",
        "root_cause": "a",
        "key_takeaway": "b",
    }
    async with create_connected_server_and_client_session(server) as s:
        result = (
            await s.call_tool("save_mistake_note", {**args, "auto_export": False})
        ).structuredContent
        assert "note_path" not in result and not config.notes_dir.exists()
        config.notes_dir.write_text("file instead of directory")
        result = (
            await s.call_tool("save_mistake_note", {**args, "root_cause": "changed"})
        ).structuredContent
        assert result["export_warning"] and db.notes()[0]["root_cause"] == "changed"
