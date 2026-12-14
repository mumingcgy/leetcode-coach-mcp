import json
from importlib.resources import files

from . import queries
from .client import Client, CoachError, is_solved, require_login
from .models import Candidate

PLANS = json.loads(
    files(__package__).joinpath("plans.json").read_text(encoding="utf-8")
)


async def recommend(client: Client, limit, difficulty, tag, study_plan):
    study_plan = (study_plan or "").strip().lower() or None
    tag = (tag or "").strip().lower().replace(" ", "-") or None
    if study_plan and study_plan not in PLANS:
        raise CoachError("题单仅支持 hot100 / interview150")
    if difficulty:
        difficulty = difficulty.capitalize()
        if difficulty not in ("Easy", "Medium", "Hard"):
            raise CoachError("难度仅支持 Easy / Medium / Hard")
    db = client.db
    weights = {x["tag"]: x["weight"] for x in db.weak_tags()}
    notes = db.notes()
    excluded = db.solved() | {m["title_slug"] for m in notes}
    warnings = []
    if client.cfg.mode == "public":
        warnings.append("公开模式只能排除本地已知和公开近期 AC，可能包含历史已通过题。")
        if client.cfg.username:
            try:
                recent = await client.recent(client.cfg.username)
                excluded.update(r.title_slug for r in recent)
                db.mark_solved(r.title_slug for r in recent)
            except CoachError:
                warnings.append("近期 AC 暂不可用")
    links = {}
    misses = 0
    for m in notes:
        if m["mastered"]:
            continue
        p = db.cached(m["title_slug"])
        if not p and misses < 3:
            misses += 1
            try:
                p = await client.problem(m["title_slug"])
            except CoachError:
                continue
        if p:
            for other in p.similar:
                links[other.title_slug] = p.title_slug
    candidates = {}

    def add(c):
        s = c.title_slug
        if c.solved or c.paid:
            excluded.add(s)
        if s in excluded:
            return
        if study_plan and s not in PLANS[study_plan]:
            return
        if tag and tag not in c.tags:
            return
        if difficulty and difficulty != c.difficulty:
            return
        hits = sorted(set(c.tags) & weights.keys())
        reasons = []
        score = sum(weights[t] for t in hits)
        if hits:
            reasons.append("巩固薄弱标签 " + ", ".join(hits))
        if s in links:
            score += 3
            reasons.append("关联错题 " + links[s])
        if study_plan:
            reasons.append("题单 " + study_plan)
        if tag:
            reasons.append("目标标签 " + tag)
        reasons.append(c.difficulty + " 练习")
        candidates[s] = (score, {**c.model_dump(), "reason": "，".join(reasons)})

    # Sample both weak tags before deciding whether an unfiltered fallback is needed.
    focuses = [tag] if tag else [*list(weights)[:2], None]
    for focus in focuses:
        if focus is None and len(candidates) >= limit:
            break
        for skip in range(0, 400, 100):
            try:
                batch = await client.catalog(focus, difficulty, skip)
            except CoachError:
                if focus and not tag and not client.cfg.session:
                    break
                raise
            for c in batch:
                add(c)
            if len(candidates) >= limit or len(batch) < 100:
                break
    for slug in [
        s
        for s in links
        if s not in candidates
        and s not in excluded
        and (not study_plan or s in PLANS[study_plan])
    ][:4]:
        try:
            p = await client.problem(slug)
        except CoachError:
            continue
        if client.cfg.session:
            try:
                data = await client.query(queries.STATUS, {"slug": slug})
            except CoachError as exc:
                warnings.append(f"无法确认相似题 {slug} 的状态，已跳过。{exc}")
                continue
            require_login(data)
            question = data.get("question")
            if not question:
                warnings.append(f"无法确认相似题 {slug} 的状态，已跳过")
                continue
            if is_solved(question.get("status")):
                db.mark_solved([slug])
                excluded.add(slug)
                continue
        add(Candidate.model_validate(p.model_dump()))
    top = sorted(candidates.values(), key=lambda x: -x[0])[:limit]
    return {
        "recommendations": [x for _, x in top],
        "due_count": len(db.due(client.cfg.today())),
        "warnings": warnings,
    }
