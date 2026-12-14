"""Render disposable Markdown views of the SQLite mistake notebook."""

import re
from collections import defaultdict

import yaml

from .client import CoachError
from .knowledge_bridge import (
    atomic_write,
    match_docs,
    related_topics,
    relative_link,
    safe_slug,
    scan_kb,
)
from .planner import catalog


def render_note(cfg, m, companies, docs):
    slug = safe_slug(m["title_slug"])
    tags = set(m["tags"])
    for row in companies.values():
        tags.update(row["tags"])
    topics = related_topics(slug, tags)
    meta = {
        k: m[k]
        for k in (
            "title_slug",
            "title",
            "difficulty",
            "tags",
            "error_type",
            "stage",
            "next_review",
            "mastered",
        )
    }
    meta.update(
        companies=list(companies), related_agent_topics=[t["topic_id"] for t in topics]
    )
    front = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).rstrip()
    lines = [
        "---",
        front,
        "---",
        "",
        f"# {m['title']}",
        "",
        f"[查看题目]({cfg.base}/problems/{slug}/) · {m['difficulty']}",
        "",
        "## 错误类型",
        m["error_type"],
        "",
        "## 根因",
        m["root_cause"],
        "",
        "## 核心模板",
        m["key_takeaway"],
    ]
    if code := m["wrong_code_snippet"]:
        fence = "`" * max(3, 1 + max(map(len, re.findall("`+", code)), default=0))
        lines += ["", "## 错题代码", fence, code, fence]
    lines += ["", "## 大厂高频考点与追问", ""]
    for name, r in companies.items():
        lines.append(f"- {name} · {r['frequency']}/5 · {r['interview_note']}")
    if not companies:
        lines.append("暂无匹配题单。")
    lines += ["", "## 关联 Agent 面经与工程场景", ""]
    for t in topics:
        lines += ["### " + t["title"], t["bridge_insight"], ""]
    matched_docs = match_docs(docs, topics, slug)
    for doc in matched_docs:
        rel = doc["path"]
        url = relative_link(
            cfg.interview_kb_dir.resolve() / rel, cfg.notes_dir.resolve()
        )
        lines.append(f"- [[{rel[:-3]}]] · [{doc['title']}]({url})")
    if not topics and not matched_docs:
        lines.append("暂无匹配专题。")
    return "\n".join(lines) + "\n", meta["related_agent_topics"]


def index_text(notes, by_slug, today):
    groups = defaultdict(list)
    for m in notes:
        slug = m["title_slug"]
        link = f"[{m['title']}]({slug}.md)"
        if m["next_review"]:
            status = "待复习" if m["next_review"] <= today.isoformat() else "后续复习"
            groups[status].append(f"{m['next_review']} · {link}")
        for name in by_slug[slug]:
            groups["公司 · " + name].append(link)
        for tag in m["tags"]:
            groups["标签 · " + tag].append(link)
    lines = ["# 错题复盘索引", ""]
    for group in ["待复习", "后续复习", *sorted(set(groups) - {"待复习", "后续复习"})]:
        lines += ["## " + group, "", *["- " + s for s in groups[group]], ""]
    return "\n".join(lines)


def export_mistake_notes(client, title_slug=None, update_index=True):
    cfg, db = client.cfg, client.db
    if title_slug is not None:
        title_slug = safe_slug(title_slug.strip().lower())
    notes = []
    skipped = 0
    for m in db.notes():
        try:
            safe_slug(m["title_slug"])
        except CoachError:
            skipped += 1
            continue
        notes.append(m)
    selected = [m for m in notes if not title_slug or m["title_slug"] == title_slug]
    if title_slug and not selected:
        raise CoachError("未找到错题笔记")
    base = cfg.notes_dir.resolve()
    if cfg.interview_kb_dir and base.is_relative_to(cfg.interview_kb_dir.resolve()):
        raise CoachError("请使用独立的笔记导出目录，以免覆盖面经正文")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    by_slug = defaultdict(dict)
    for name, rows in catalog(db).items():
        for slug, r in rows.items():
            by_slug[slug][name] = r
    docs = scan_kb(cfg.interview_kb_dir, slugs={m["title_slug"] for m in selected})
    exported = []

    def write(filename, body):
        path = base / filename
        if path.is_symlink() or path.resolve().parent != base:
            raise CoachError("笔记路径不安全")
        atomic_write(path, body.encode("utf-8"))
        return str(path)

    for m in selected:
        slug = m["title_slug"]
        text, topics = render_note(cfg, m, by_slug[slug], docs)
        exported.append(
            {
                "title_slug": slug,
                "note_path": write(slug + ".md", text),
                "related_agent_topics": topics,
            }
        )
    result = {"exported": exported, "count": len(exported), "skipped": skipped}
    if update_index:
        indexed = [m for m in notes if (base / (m["title_slug"] + ".md")).is_file()]
        result["index_path"] = write(
            "INDEX.md", index_text(indexed, by_slug, cfg.today())
        )
    if title_slug:
        result.update(exported[0])
    return result
