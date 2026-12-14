import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Config:
    site: str = "cn"
    username: str = ""
    session: str = field(default="", repr=False)
    csrf: str = field(default="", repr=False)
    db_path: Path = Path.home() / ".leetcode-coach" / "coach.db"
    timezone: str = "Asia/Shanghai"
    notes_dir: Path = Path.home() / ".leetcode-coach" / "notes"
    interview_kb_dir: Path | None = None

    def __post_init__(self):
        if self.site not in ("cn", "com"):
            raise ValueError("LEETCODE_SITE 仅支持 cn/com")
        for value in (self.username, self.session, self.csrf):
            if value and (
                not value.isascii()
                or not value.isprintable()
                or any(c in value for c in ";, ")
            ):
                raise ValueError(
                    "用户名和 Cookie 值仅允许可打印 ASCII，不能包含空格、分号或逗号"
                )
        ZoneInfo(self.timezone)

    @classmethod
    def from_env(cls):
        e = os.environ
        site = e.get("LEETCODE_SITE", "").strip().lower()
        for prefix in ("https://", "http://"):
            if site.startswith(prefix):
                site = site.removeprefix(prefix)
                break
        kb = e.get("LEETCODE_INTERVIEW_KB_DIR", "").strip()
        return cls(
            site.removeprefix("leetcode.").rstrip("/") or cls.site,
            e.get("LEETCODE_USERNAME", "").strip(),
            e.get("LEETCODE_SESSION", "").strip(),
            e.get("LEETCODE_CSRF_TOKEN", "").strip(),
            Path(e.get("LEETCODE_DB_PATH") or cls.db_path).expanduser(),
            e.get("LEETCODE_TIMEZONE", "").strip() or cls.timezone,
            Path(e.get("LEETCODE_NOTES_DIR", "").strip() or cls.notes_dir).expanduser(),
            Path(kb).expanduser() if kb else None,
        )

    @property
    def base(self):
        return f"https://leetcode.{self.site}"

    @property
    def mode(self):
        return "authenticated" if self.session else "public"

    @property
    def zone(self):
        return ZoneInfo(self.timezone)

    def today(self):
        return datetime.now(self.zone).date()
