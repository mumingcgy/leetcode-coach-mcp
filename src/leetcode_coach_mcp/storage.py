import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta

from .config import Config
from .models import Mistake, Problem

INTERVALS = (1, 3, 7, 14, 30)


class Storage:
    def __init__(self, config: Config):
        self.path = config.db_path
        self.site = config.site
        self.zone = config.zone
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.transaction() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS cache(
              site TEXT,slug TEXT,body TEXT,expires REAL,PRIMARY KEY(site,slug));
            CREATE TABLE IF NOT EXISTS mistakes(
              site TEXT,slug TEXT,body TEXT,stage INTEGER,due TEXT,failures INTEGER,
              PRIMARY KEY(site,slug));
            CREATE INDEX IF NOT EXISTS review_dates ON mistakes(site,due);
            CREATE TABLE IF NOT EXISTS reviews(
              site TEXT,slug TEXT,day TEXT,passed INTEGER,note TEXT);
            CREATE TABLE IF NOT EXISTS solved(
              site TEXT,slug TEXT,PRIMARY KEY(site,slug));
            CREATE TABLE IF NOT EXISTS company_problems(
              company TEXT, slug TEXT, title TEXT, difficulty TEXT, tags_json TEXT,
              frequency INTEGER, interview_note TEXT, updated_at TEXT, PRIMARY KEY(company, slug));
            CREATE TABLE IF NOT EXISTS study_plans(
              site TEXT, plan_id TEXT, companies_json TEXT, created_at TEXT, plan_json TEXT,
              PRIMARY KEY(site, plan_id));
            """)

    def store_company(self, company, rows, merge):
        now = datetime.now(self.zone).isoformat()
        with self.transaction() as db:
            if not merge:
                db.execute("DELETE FROM company_problems WHERE company=?", (company,))
            db.executemany(
                "INSERT OR REPLACE INTO company_problems VALUES(?,?,?,?,?,?,?,?)",
                (
                    (
                        company,
                        r["title_slug"],
                        r["title"],
                        r["difficulty"],
                        json.dumps(r["tags"]),
                        r["frequency"],
                        r["interview_note"],
                        now,
                    )
                    for r in rows
                ),
            )

    def company_rows(self):
        with self.transaction() as db:
            rows = db.execute("""SELECT company,slug AS title_slug,title,difficulty,tags_json,
                                frequency,interview_note FROM company_problems ORDER BY company,slug""")
            result = []
            for row in rows:
                item = dict(row)
                item["tags"] = json.loads(item.pop("tags_json"))
                result.append(item)
            return result

    def save_plan(self, plan):
        with self.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO study_plans VALUES(?,?,?,?,?)",
                (
                    self.site,
                    "current",
                    json.dumps(plan["companies"]),
                    datetime.now(self.zone).isoformat(),
                    json.dumps(plan, ensure_ascii=False),
                ),
            )

    def current_plan(self):
        with self.transaction() as db:
            row = db.execute(
                "SELECT plan_json FROM study_plans WHERE site=? AND plan_id='current'",
                (self.site,),
            ).fetchone()
            return json.loads(row[0]) if row else None

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def cached(self, slug):
        with self.transaction() as db:
            row = db.execute(
                "SELECT body FROM cache WHERE site=? AND slug=? AND expires>?",
                (self.site, slug, time.time()),
            ).fetchone()
            return Problem.model_validate_json(row[0]) if row else None

    def cache(self, problem: Problem):
        with self.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO cache VALUES(?,?,?,?)",
                (
                    self.site,
                    problem.title_slug,
                    problem.model_dump_json(),
                    time.time() + 86400,
                ),
            )

    def mark_solved(self, slugs):
        with self.transaction() as db:
            db.executemany(
                "INSERT OR IGNORE INTO solved VALUES(?,?)",
                ((self.site, s) for s in slugs),
            )

    def solved(self):
        with self.transaction() as db:
            return {
                r[0]
                for r in db.execute(
                    "SELECT slug FROM solved WHERE site=?", (self.site,)
                )
            }

    @staticmethod
    def unpack(row):
        return {
            **json.loads(row["body"]),
            "stage": row["stage"],
            "next_review": row["due"],
            "mastered": row["due"] is None,
            "failures": row["failures"],
        }

    def save(self, note: Mistake, today: date):
        with self.transaction() as db:
            row = db.execute(
                """INSERT INTO mistakes VALUES(?,?,?,0,?,0)
              ON CONFLICT(site,slug) DO UPDATE SET body=excluded.body,stage=0,due=excluded.due
              RETURNING *""",
                (
                    self.site,
                    note.title_slug,
                    note.model_dump_json(),
                    (today + timedelta(days=1)).isoformat(),
                ),
            ).fetchone()
            return self.unpack(row)

    def review(self, slug, passed, note, today):
        with self.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM mistakes WHERE site=? AND slug=?", (self.site, slug)
            ).fetchone()
            if not row:
                raise ValueError("请先使用 save_mistake_note 保存错题")
            stage = min(row["stage"] + 1, len(INTERVALS)) if passed else 0
            due = (
                (today + timedelta(days=INTERVALS[stage])).isoformat()
                if stage < len(INTERVALS)
                else None
            )
            db.execute(
                "INSERT INTO reviews VALUES(?,?,?,?,?)",
                (self.site, slug, today.isoformat(), passed, note),
            )
            return self.unpack(
                db.execute(
                    """UPDATE mistakes SET stage=?,due=?,failures=failures+?
              WHERE site=? AND slug=? RETURNING *""",
                    (stage, due, int(not passed), self.site, slug),
                ).fetchone()
            )

    def notes(self, until=None):
        with self.transaction() as db:
            rows = db.execute(
                """SELECT * FROM mistakes WHERE site=? AND (? IS NULL OR due<=?)
                             ORDER BY due,slug""",
                (self.site, until, until),
            )
            return [self.unpack(r) for r in rows]

    def due(self, today, days=0):
        return self.notes((today + timedelta(days=days)).isoformat())

    def weak_tags(self):
        weights = {}
        for m in self.notes():
            if m["mastered"]:
                continue
            for tag in set(m["tags"]):
                weights[tag] = weights.get(tag, 0) + (1 + m["failures"]) / (
                    1 + m["stage"]
                )
        return [
            {"tag": k, "weight": round(v, 3)}
            for k, v in sorted(weights.items(), key=lambda item: (-item[1], item[0]))
        ]
