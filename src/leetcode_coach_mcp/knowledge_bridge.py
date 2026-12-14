"""Local Markdown discovery and explicit, scoped backlink updates."""

import json
import os
import re
import stat
import tempfile
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

import yaml

from .client import CoachError
from .planner import catalog

TOPICS = json.loads(
    files(__package__).joinpath("agent_kb_map.json").read_text(encoding="utf8")
)
START = "<!-- leetcode-coach:start -->"
END = "<!-- leetcode-coach:end -->"
MAX_DOC = 512 * 1024


def safe_slug(slug):
    if (
        not re.fullmatch("[a-z0-9-]{1,150}", slug)
        or slug == "index"
        or re.fullmatch("con|prn|aux|nul|com[1-9]|lpt[1-9]", slug)
    ):
        raise CoachError("题目标识无效或与保留文件名冲突")
    return slug


def relative_link(path, folder):
    try:
        return quote(Path(os.path.relpath(path, folder)).as_posix())
    except ValueError:
        return path.resolve().as_uri()


def atomic_write(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(content)
        except Exception:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        if path.exists():
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def linked(path):
    try:
        return path.is_symlink() or bool(
            getattr(path.lstat(), "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
    except OSError:
        return True


def kb_path(root, name):
    if not root or not name:
        raise CoachError("回写需要 LEETCODE_INTERVIEW_KB_DIR 和 kb_file")
    base = root.resolve()
    path = Path(name)
    if (
        ".." in path.parts
        or path.suffix.lower() != ".md"
        or path.drive.startswith("\\\\")
    ):
        raise CoachError("只允许题库内的 Markdown 文件")
    path = base / path
    if not path.is_relative_to(base) or not path.resolve().is_relative_to(base):
        raise CoachError("目标超出面经目录")
    current = base
    for part in path.relative_to(base).parts:
        current = current / part
        if (
            part.startswith(".")
            or part.lower() == "node_modules"
            or ":" in part
            or linked(current)
        ):
            raise CoachError("不允许隐藏路径或链接")
    if not path.is_file() or path.stat().st_size > MAX_DOC:
        raise CoachError("需要不超过 512 KiB 的 Markdown 文件")
    return path


def terms(topic):
    return {
        term.casefold()
        for term in (topic["topic_id"], topic["title"], *topic["keywords"])
    }


def scan_kb(root, query=None, *, slugs=None):
    if not root or not root.is_dir():
        return []
    base = root.resolve()
    docs = []
    count = 0
    for folder, dirs, names in os.walk(base):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d.lower() != "node_modules"
            and not linked(Path(folder) / d)
        )
        for name in sorted(names):
            if name.startswith(".") or not name.lower().endswith(".md"):
                continue
            if count >= 500:
                return docs
            try:
                path = kb_path(base, str(Path(folder) / name))
                count += 1
                text = path.read_text(encoding="utf-8-sig")
            except (CoachError, UnicodeError, OSError, RuntimeError):
                continue
            text = re.sub(
                re.escape(START) + ".*?" + re.escape(END), "", text, flags=re.S
            )
            front = {}
            match = re.match(r"\A---\n(.*?)\n---(?:\n|$)", text[:8192], re.S)
            if match:
                try:
                    parsed = yaml.safe_load(match[1])
                    if isinstance(parsed, dict):
                        front = parsed
                except (yaml.YAMLError, RecursionError, ValueError):
                    pass
            tags = front.get("tags", [])
            if isinstance(tags, str):
                tags = [x for x in re.split("[,， ]+", tags) if x]
            tags = (
                [t[:80] for t in tags[:40] if isinstance(t, str)]
                if isinstance(tags, list)
                else []
            )
            heading = re.search(r"^#\s+(.+)$", text, re.M)
            title = front.get("title")
            if not isinstance(title, str):
                title = heading[1] if heading else path.stem
            rel = path.relative_to(base).as_posix()
            # Index exact tokens in the original frontmatter and body, never
            # filenames or generated backlinks. Keep only requested slugs in bulk.
            content = text.casefold()
            mentions = set()
            if slugs is None or slugs:
                for token in re.finditer(r"[a-z0-9_-]+", content):
                    if slugs is None or token[0] in slugs:
                        mentions.add(token[0])
            hay = rel.casefold() + "\n" + content
            scores = {}
            for topic in TOPICS:
                score = sum(word in hay for word in terms(topic))
                if score:
                    scores[topic["topic_id"]] = score
            docs.append(
                {
                    "path": rel,
                    "title": title[:200],
                    "tags": tags,
                    "scores": scores,
                    "mentions": sorted(mentions),
                    "direct": bool(query and query.casefold() in hay),
                }
            )
    return docs


def related_topics(slug, tags, query=None):
    key = (query or "").casefold()
    exact = [t for t in TOPICS if key and key in terms(t)]
    return [
        t
        for t in TOPICS
        if slug in t["related_slugs"]
        or set(tags).intersection(t["related_tags"])
        or (
            t in exact if exact else key and any(key in s or s in key for s in terms(t))
        )
    ]


def match_docs(docs, topics, slug=None):
    result = []
    for doc in docs:
        score = 5 * doc["direct"] + sum(
            doc["scores"].get(t["topic_id"], 0) for t in topics
        )
        if slug and slug in doc["mentions"]:
            score += 100
        if score:
            result.append(
                {**{k: doc[k] for k in ("path", "title", "tags")}, "score": score}
            )
    return sorted(result, key=lambda d: (-d["score"], d["path"]))


def update_backlink(cfg, kb_file, slugs, dry_run):
    path = kb_path(cfg.interview_kb_dir, kb_file)
    original = path.read_bytes()
    text = original.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    if (
        text.count(START) != text.count(END)
        or text.count(START) > 1
        or text.find(START) > text.find(END)
    ):
        raise CoachError("托管块不完整或重复，已停止回写")
    before, marker, tail = text.partition(START)
    inner, _, after = tail.partition(END)
    lines = list(dict.fromkeys(line for line in inner.splitlines() if line.strip()))
    for slug in sorted(set(slugs)):
        safe_slug(slug)
        url = relative_link(cfg.notes_dir / (slug + ".md"), path.parent)
        prefix = f"- [[{slug}]] "
        entry = prefix + f"[复盘笔记]({url}) · [题目]({cfg.base}/problems/{slug}/)"
        positions = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        if positions:
            lines[positions[0]] = entry
            for i in reversed(positions[1:]):
                lines.pop(i)
        else:
            lines.append(entry)
    block = newline.join([START, *lines, END])
    if not marker:
        before += newline if text.endswith("\n") else newline * 2
        after = newline
    updated = (before + block + after).encode("utf-8")
    changed = updated != original
    if len(updated) > MAX_DOC:
        raise CoachError("回写后文件超过 512 KiB")
    if changed and not dry_run:
        if (
            kb_path(cfg.interview_kb_dir, kb_file) != path
            or path.read_bytes() != original
        ):
            raise CoachError("文件已变更，请重新预览")
        atomic_write(path, updated)
    return {
        "dry_run": dry_run,
        "changed": changed,
        "written": changed and not dry_run,
        "preview": block,
        "action": "unchanged" if not changed else "update" if marker else "append",
        "links": len(lines),
    }


def cross_reference_interview_kb(
    client,
    query=None,
    title_slug=None,
    kb_file=None,
    write_backlink=False,
    dry_run=True,
):
    cfg, db = client.cfg, client.db
    query = (query or "").strip()
    slug = safe_slug(title_slug.strip().lower()) if title_slug else None
    if not query and not slug:
        raise CoachError("请提供 query 或 title_slug")
    companies = catalog(db)
    notes = db.notes()
    tags = {tag for m in notes if m["title_slug"] == slug for tag in m["tags"]}
    for rows in companies.values():
        if slug in rows:
            tags.update(rows[slug]["tags"])
    if slug and (problem := db.cached(slug)):
        tags.update(problem.tags)
    docs = scan_kb(cfg.interview_kb_dir, query, slugs={slug} if slug else set())
    topics = related_topics(slug, tags, query)
    if query and not topics:
        hits = {k for doc in docs if doc["direct"] for k in doc["scores"]}
        topics = [t for t in TOPICS if t["topic_id"] in hits]
    slugs = {s for t in topics for s in t["related_slugs"]}
    if slug:
        slugs.add(slug)
    related_tags = {tag for t in topics for tag in t["related_tags"]}
    mistakes = [
        {k: m[k] for k in ("title_slug", "title", "tags", "stage", "next_review")}
        for m in notes
        if m["title_slug"] in slugs or related_tags.intersection(m["tags"])
    ]
    questions = [
        {**r, "company": company, "url": f"{cfg.base}/problems/{s}/"}
        for company, rows in companies.items()
        for s, r in rows.items()
        if s in slugs
    ]
    result = {
        "topics": topics,
        "documents": match_docs(docs, topics, slug),
        "mistakes": mistakes,
        "company_problems": sorted(
            questions, key=lambda r: (r["title_slug"] != slug, -r["frequency"])
        ),
    }
    if write_backlink:
        targets = [slug] if slug else [m["title_slug"] for m in mistakes]
        if not targets:
            raise CoachError("没有可回写的错题，请指定 title_slug")
        result["backlink"] = update_backlink(cfg, kb_file, targets, dry_run)
    return result
