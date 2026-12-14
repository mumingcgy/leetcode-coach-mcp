import asyncio
import json
import os
import re
import time
from datetime import datetime

import httpx

from . import queries as q
from .config import Config
from .html_utils import clean
from .models import Candidate, Problem, Submission
from .storage import Storage


def _sanitize_no_proxy():
    """父进程可能给 NO_PROXY 追加 "[::1]"；httpx 会把它当 URL 模式解析并抛
    ValueError: invalid literal for int()，导致任何请求都发不出去。"""
    for key in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(key)
        if value and "[" in value:
            kept = [
                part for part in value.split(",") if not part.strip().startswith("[")
            ]
            os.environ[key] = ",".join(kept)


class CoachError(Exception):
    """Only fixed, safe messages may cross the MCP boundary."""


def is_solved(status):
    return str(status).lower() in ("ac", "accepted", "solved", "finished")


def require_login(data):
    if not (data.get("userStatus") or {}).get("isSignedIn"):
        raise CoachError("登录状态无效，请更新 LEETCODE_SESSION 并检查站点")


class Client:
    def __init__(self, cfg: Config, db: Storage, transport=None):
        self.cfg = cfg
        self.db = db
        self.site = cfg.site
        self.transport = transport
        self.lock = asyncio.Lock()
        self.next_request = 0.0

    async def query(self, query, variables=None):
        headers = {
            "Referer": self.cfg.base + "/",
            "Origin": self.cfg.base,
            "User-Agent": "leetcode-coach-mcp/0.2.0",
        }
        if self.cfg.session:
            headers["Cookie"] = "LEETCODE_SESSION=" + self.cfg.session
            if self.cfg.csrf:
                headers["Cookie"] += "; csrftoken=" + self.cfg.csrf
                headers["X-CSRFToken"] = self.cfg.csrf
        path = (
            "/graphql/noj-go/"
            if self.site == "cn" and query == q.RECENT["cn"]
            else "/graphql/"
        )
        _sanitize_no_proxy()
        async with httpx.AsyncClient(
            transport=self.transport, timeout=10, follow_redirects=False
        ) as http:
            for attempt in range(3):
                async with self.lock:
                    await asyncio.sleep(max(0, self.next_request - time.monotonic()))
                    self.next_request = time.monotonic() + 0.25
                try:
                    response = await http.post(
                        self.cfg.base + path,
                        headers=headers,
                        json={"query": query, "variables": variables or {}},
                    )
                    if response.status_code in (401, 403):
                        raise CoachError(
                            "访问被拒绝，请检查站点、SESSION、CSRF 配置或稍后再试"
                        )
                    if response.status_code != 429 and response.status_code < 500:
                        if response.status_code != 200:
                            raise CoachError(
                                "LeetCode 查询被拒绝，请核对站点或接口版本"
                            )
                        data = response.json()
                        # Treat even successful responses as untrusted. Never return echoed credentials.
                        if self.cfg.session:
                            payload = json.dumps(data, ensure_ascii=False)
                            if any(
                                secret and json.dumps(secret)[1:-1] in payload
                                for secret in (self.cfg.session, self.cfg.csrf)
                            ):
                                raise CoachError(
                                    "上游响应包含敏感凭据，已拦截并拒绝返回"
                                )
                        if data.get("errors") or not data.get("data"):
                            raise CoachError(
                                "GraphQL 查询失败，请检查登录状态或接口版本"
                            )
                        return data["data"]
                except (httpx.HTTPError, ValueError):
                    pass
                if attempt < 2:
                    await asyncio.sleep(0.5 * 2**attempt)
        raise CoachError("LeetCode 请求失败或限流，请稍后再试")

    def candidate(self, row):
        slug = row["titleSlug"]
        title = (
            (row.get("translatedTitle") or row.get("titleCn"))
            if self.site == "cn"
            else None
        )
        return Candidate(
            title_slug=slug,
            title=title or row.get("title") or slug,
            difficulty=(row.get("difficulty") or "Unknown").capitalize(),
            tags=[t["slug"] for t in row.get("topicTags") or []],
            url=f"{self.cfg.base}/problems/{slug}/",
            paid=bool(row.get("paidOnly") or row.get("isPaidOnly")),
            solved=None if row.get("status") is None else is_solved(row["status"]),
        )

    async def problem(self, slug=None, daily=False):
        if daily:
            data = await self.query(q.DAILY[self.site])
            if self.site == "cn":
                records = data.get("todayRecord")
                record = records[0] if records else None
            else:
                record = data.get("activeDailyCodingChallengeQuestion")
            question = (record or {}).get("question")
            slug = (question or {}).get("titleSlug")
            if not slug:
                raise CoachError("暂时无法获取每日一题，请稍后再试")
        if not slug:
            raise CoachError("请填写 title_slug 或设置 daily=true")
        if cached := self.db.cached(slug):
            return cached
        row = (await self.query(q.QUESTION, {"slug": slug}))["question"]
        if not row:
            raise CoachError("未找到题目，请检查 title_slug")
        similar = row.get("similarQuestions") or []
        if isinstance(similar, str):
            try:
                similar = json.loads(similar) or []
            except ValueError:
                similar = []
        html = row.get("translatedContent") if self.site == "cn" else None
        problem = Problem(
            **self.candidate(row).model_dump(),
            markdown=clean(html or row.get("content")),
            hints=[clean(h) for h in row.get("hints") or []],
            similar=[self.candidate(s) for s in similar if s.get("titleSlug")],
        )
        if not problem.paid:
            self.db.cache(problem)
        return problem

    async def failure(self, id, include_code):
        submission_id = str(id) if self.site == "cn" else int(id)
        data = await self.query(
            q.DETAIL[self.site], {"id": submission_id, "code": include_code}
        )
        row = data.get("submissionDetail") or data.get("submissionDetails") or {}
        output = row.get("outputDetail") or row
        result = {
            k: str(output[k])[:1500]
            for k in (q.ERRORS + " input").split()
            if output.get(k) is not None
        }
        if include_code:
            result["code"] = row.get("code")
        return (row.get("question") or {}).get("titleSlug"), result

    async def recent(self, user):
        if not user:
            raise CoachError(
                "公开模式需要传 username 或配置 LEETCODE_USERNAME（个人主页标识）"
            )
        data = await self.query(q.RECENT[self.site], {"user": user})
        rows = (
            data.get("recentACSubmissions") or data.get("recentAcSubmissionList") or []
        )
        return [
            Submission(
                title_slug=(r.get("question") or r)["titleSlug"],
                timestamp=int(r.get("submitTime") or r["timestamp"]),
                status="Accepted",
            )
            for r in rows
        ]

    async def submissions(self, start, end, user=None, wrong_limit=None):
        def day(ts):
            return datetime.fromtimestamp(int(ts), self.cfg.zone).date()

        if not self.cfg.session:
            rows = await self.recent(user or self.cfg.username)
            if not user or user == self.cfg.username:
                self.db.mark_solved(r.title_slug for r in rows)
            return [r for r in rows if start <= day(r.timestamp) <= end]
        results = []
        offset, key = 0, ""
        seen = set()
        while True:
            data = await self.query(
                q.HISTORY[self.site], {"offset": offset, "key": key}
            )
            require_login(data)
            page = data.get("submissionList") or {}
            rows = page.get("submissions")
            if not isinstance(rows, list):
                raise CoachError("无法读取提交列表")
            previous = len(seen)
            for row in rows:
                id = str(row["id"])
                if id in seen:
                    continue
                seen.add(id)
                when = day(row["timestamp"])
                if when < start:
                    return results
                if when > end:
                    continue
                slug = row.get("titleSlug")
                if not slug:
                    match = re.search(r"/problems/([^/?#]+)", row.get("url") or "")
                    slug = match[1] if match else (await self.failure(id, False))[0]
                if not slug:
                    raise CoachError("无法识别提交对应题目，请检查提交详情权限")
                item = Submission(
                    id=id,
                    title_slug=slug,
                    timestamp=row["timestamp"],
                    status=row["statusDisplay"],
                    lang=row.get("lang") or "",
                )
                if item.accepted:
                    self.db.mark_solved([slug])
                    if wrong_limit:
                        continue
                results.append(item)
                if wrong_limit and len(results) >= wrong_limit:
                    return results
            if not page["hasNext"]:
                return results
            if len(seen) == previous:
                raise CoachError("提交分页未推进，请稍后再试")
            offset += len(rows)
            key = page["lastKey"] or ""

    async def catalog(self, tag, difficulty, skip=0):
        data = await self.query(
            q.CATALOG[self.site],
            {"filters": q.filters(self.site, tag, difficulty), "skip": skip},
        )
        if self.cfg.session:
            require_login(data)
        group = data.get("problemsetQuestionList") or data.get(
            "problemsetQuestionListV2"
        )
        questions = (group or {}).get("questions")
        if not isinstance(questions, list):
            raise CoachError("无法读取题库列表，请稍后再试")
        return [self.candidate(r) for r in questions]
