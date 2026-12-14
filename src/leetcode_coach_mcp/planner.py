"""Offline company catalog, import and calendar scheduling."""

import csv
import io
import json
import re
from datetime import date, timedelta
from importlib.resources import files
from pathlib import Path

from .client import CoachError

SNAPSHOT = json.loads(
    files(__package__).joinpath("companies.json").read_text(encoding="utf-8")
)
SOURCE = "社区公开面经参考快照（2026-12-14），热度 1–5 为相对分级，非官方统计。自定义记录优先。"
ALIASES = {
    "bytedance": ["字节", "字节跳动", "tt", "tiktok"],
    "xiaohongshu": ["小红书", "xhs", "red"],
    "alibaba": ["阿里", "阿里巴巴", "淘天", "阿里云", "ali"],
    "tencent": ["腾讯", "鹅厂", "tx", "wechat"],
}
MAX_BYTES = 2 * 1024 * 1024


def normalize_company(name):
    key = "".join(name.lower().split())
    if not re.fullmatch(r"[\w.-]{1,64}", key) or not any(x.isalnum() for x in key):
        raise CoachError("请提供有效公司名称")
    return next((k for k, v in ALIASES.items() if key in v), key)


def catalog(db):
    result = {
        company: {r["title_slug"]: r for r in rows}
        for company, rows in SNAPSHOT.items()
    }
    for r in db.company_rows():
        result.setdefault(r.pop("company"), {})[r["title_slug"]] = r
    return result


def company_catalog(db):
    return {
        "source": SOURCE,
        "companies": [
            {"company": key, "aliases": ALIASES.get(key, []), "count": len(rows)}
            for key, rows in catalog(db).items()
        ],
    }


def level(value):
    if not value:
        return None
    result = value.strip().capitalize()
    if result not in ("Easy", "Medium", "Hard"):
        raise CoachError("难度仅支持 Easy / Medium / Hard")
    return result


def identifier(value):
    token = "-".join(value.lower().split())
    if len(token) > 150 or not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", token):
        raise CoachError("题目标识或标签格式无效")
    return token


def validate_row(row):
    if not isinstance(row, dict) or set(row) - {
        "title_slug",
        "title",
        "tags",
        "difficulty",
        "frequency",
        "interview_note",
    }:
        raise CoachError("题单字段不正确")
    slug = identifier(row["title_slug"])
    # Only absent, null and blank cells use defaults. Keep false and 0
    # for validation rather than silently turning them into valid values.
    row = {
        k: v
        for k, v in row.items()
        if v is not None and not (isinstance(v, str) and not v.strip())
    }
    tags = row.get("tags", [])
    if isinstance(tags, str):
        tags = (
            json.loads(tags)
            if tags.strip().startswith("[")
            else [t for t in re.split("[,;|，、]", tags) if t.strip()]
        )
    if not isinstance(tags, list) or len(tags) > 50:
        raise CoachError("标签数量或格式无效")
    if any(
        not isinstance(row.get(k, ""), str)
        for k in ("title", "interview_note", "difficulty")
    ):
        raise CoachError("题名、追问和难度必须为文本")
    title = row.get("title", slug).strip()
    note = row.get("interview_note", "").strip()
    freq = row.get("frequency", 3)
    if (
        not title
        or len(title) > 200
        or len(note) > 500
        or not (title + note).isprintable()
        or any(c in title + note for c in "<>")
    ):
        raise CoachError("题名或追问字段无效")
    if type(freq) not in (str, int) or not re.fullmatch("[1-5]", str(freq).strip()):
        raise CoachError("热度必须为 1 到 5 的整数")
    return {
        "title_slug": slug,
        "title": title,
        "tags": list(dict.fromkeys(identifier(t) for t in tags)),
        "difficulty": level(row.get("difficulty")) or "Medium",
        "frequency": int(freq),
        "interview_note": note,
    }


def import_company_list(storage, company, items=None, file_path=None, merge=True):
    name = normalize_company(company)
    if (items is None) == (file_path is None):
        raise CoachError("请只提供 items 或 file_path 之一")
    try:
        if file_path is not None:
            path = Path(file_path).expanduser()
            if path.drive.startswith("\\\\"):
                raise CoachError("请使用本机文件路径")
            ext = path.suffix.lower()
            if (
                ext not in {".csv", ".json"}
                or path.is_symlink()
                or not path.is_file()
                or path.stat().st_size > MAX_BYTES
            ):
                raise CoachError("仅允许不超过 2 MiB 的本地 JSON / CSV 普通文件")
            with path.open("rb") as f:
                raw = f.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise CoachError("文件超过 2 MiB")
            text = raw.decode("utf-8-sig")
            items = (
                json.loads(text)
                if ext == ".json"
                else list(csv.DictReader(io.StringIO(text), strict=True))
            )
        if not isinstance(items, list) or not 1 <= len(items) <= 5000:
            raise CoachError("请提供 1 到 5000 道题")
        rows = {}
        for item in items:
            r = validate_row(item)
            rows[r["title_slug"]] = r
    except (
        KeyError,
        TypeError,
        AttributeError,
        ValueError,
        OSError,
        csv.Error,
        RecursionError,
    ):
        raise CoachError("导入失败，请检查 UTF-8 文件、题目标识及字段格式") from None
    storage.store_company(name, rows.values(), merge)
    return {"company": name, "imported": len(rows), "merge": merge}


def ranked(client, names, difficulty, focus=(), similar=()):
    data = catalog(client.db)
    weights = {r["tag"]: r["weight"] for r in client.db.weak_tags()}
    grouped = {}
    difficulty = level(difficulty)
    for name in names:
        if name not in data:
            raise CoachError("未收录公司，请先用 import_company_list 导入")
        for slug, r in data[name].items():
            if difficulty and r["difficulty"] != difficulty:
                continue
            item = grouped.setdefault(
                slug,
                {
                    **r,
                    "url": f"{client.cfg.base}/problems/{slug}/",
                    "companies": [],
                    "frequency_by_company": {},
                    "interview_notes": {},
                },
            )
            item["companies"].append(name)
            item["frequency_by_company"][name] = r["frequency"]
            item["interview_notes"][name] = r["interview_note"]
            item["tags"] = list(dict.fromkeys(item["tags"] + r["tags"]))
    for slug, r in grouped.items():
        hits = sorted(set(r["tags"]) & weights.keys())
        weight = sum(weights[k] for k in hits)
        freq = sum(r["frequency_by_company"].values())
        bonus = 3 * (len(r["companies"]) - 1)
        related = 3 if slug in similar else 0
        emphasis = 4 * len(set(r["tags"]).intersection(focus))
        r.update(
            weak_tags=hits,
            weak_tag_weight=weight,
            company_freq_sum=freq,
            multi_company_bonus=bonus,
            similar_to_mistake_bonus=related,
            focus_tag_bonus=emphasis,
            priority=round(freq * 2 + weight * 2.5 + bonus + related + emphasis, 4),
        )
    return sorted(grouped.values(), key=lambda r: (-r["priority"], r["title_slug"]))


def get_company_problems(
    client, company, limit=20, difficulty=None, tag=None, only_unsolved=True
):
    if not 1 <= limit <= 5000:
        raise CoachError("limit 范围为 1 到 5000")
    name = normalize_company(company)
    tag = identifier(tag) if tag else None
    all_solved = client.db.solved()
    rows = [
        {**r, "solved": r["title_slug"] in all_solved}
        for r in ranked(client, [name], difficulty)
        if (not only_unsolved or r["title_slug"] not in all_solved)
        and (not tag or tag in r["tags"])
    ]
    return {
        "company": name,
        "source": SOURCE,
        "total": len(rows),
        "problems": rows[:limit],
    }


def generate_company_study_plan(
    client,
    companies,
    days=14,
    daily_target=3,
    difficulty=None,
    focus_tags=None,
    include_reviews=True,
    save_plan=True,
):
    if not 1 <= days <= 90 or not 1 <= daily_target <= 10:
        raise CoachError("days 范围 1–90，daily_target 范围 1–10")
    parts = [companies] if isinstance(companies, str) else companies
    names = list(
        dict.fromkeys(
            normalize_company(n)
            for part in parts
            for n in re.split("[,，、]", part)
            if n.strip()
        )
    )
    if not names:
        raise CoachError("请至少提供一家公司")
    db = client.db
    today = client.cfg.today()
    schedule = []
    for i in range(days):
        phase = "热身" if i < days * 0.3 else "攻坚" if i < days * 0.75 else "强化"
        schedule.append(
            {
                "day": i + 1,
                "date": (today + timedelta(days=i)).isoformat(),
                "phase": phase,
                "reviews": [],
                "problems": [],
            }
        )
    active = set()
    scheduled = set()
    similar = set()
    for m in db.notes():
        if m["mastered"]:
            continue
        slug = m["title_slug"]
        active.add(slug)
        if p := db.cached(slug):
            similar.update(c.title_slug for c in p.similar)
        index = max(0, (date.fromisoformat(m["next_review"]) - today).days)
        if include_reviews and index < days:
            schedule[index]["reviews"].append(
                {
                    k: m[k]
                    for k in (
                        "title_slug",
                        "title",
                        "stage",
                        "next_review",
                        "tags",
                        "difficulty",
                    )
                }
            )
            scheduled.add(slug)
    excluded = (db.solved() - active) | scheduled
    rows = ranked(
        client, names, difficulty, {identifier(t) for t in focus_tags or []}, similar
    )
    pool = {r["title_slug"]: r for r in rows if r["title_slug"] not in excluded}
    for day in schedule:
        theme = set()

        def fit(r):
            score = r["priority"] + 2 * len(theme.intersection(r["tags"]))
            if day["phase"] == "热身":
                score += {"Easy": 3, "Medium": 1, "Hard": -6}[r["difficulty"]]
            elif day["phase"] == "攻坚":
                score += min(r["weak_tag_weight"], 5) + (
                    3 if r["difficulty"] != "Easy" else 0
                )
            else:
                score += (
                    5
                    if r["title_slug"] in active or r["similar_to_mistake_bonus"]
                    else len(r["companies"])
                )
            return score

        remaining_days = days - day["day"] + 1
        quota = min(daily_target, (len(pool) + remaining_days - 1) // remaining_days)
        for _ in range(quota):
            chosen = max(pool.values(), key=fit)
            day["problems"].append(pool.pop(chosen["title_slug"]))
            theme.update(chosen["tags"])
    plan = {
        "plan_id": "current" if save_plan else None,
        "companies": names,
        "days": days,
        "daily_target": daily_target,
        "source": SOURCE,
        "schedule": schedule,
        "scheduled_count": sum(len(d["problems"]) for d in schedule),
    }
    if save_plan:
        db.save_plan(plan)
    return plan
