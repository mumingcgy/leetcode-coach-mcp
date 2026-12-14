import pytest

from leetcode_coach_mcp.config import Config


@pytest.fixture(autouse=True)
def clear_leetcode_env(monkeypatch):
    for key in (
        "SITE",
        "USERNAME",
        "SESSION",
        "CSRF_TOKEN",
        "TIMEZONE",
        "DB_PATH",
        "NOTES_DIR",
        "INTERVIEW_KB_DIR",
    ):
        monkeypatch.delenv("LEETCODE_" + key, raising=False)


@pytest.mark.parametrize(
    "site,expected",
    [
        ("", "cn"),
        ("  ", "cn"),
        ("CN", "cn"),
        ("https://leetcode.cn/", "cn"),
        (" HTTP://LEETCODE.COM/  ", "com"),
        ("leetcode.com", "com"),
        ("https://leetcode./", "cn"),
    ],
)
def test_site(monkeypatch, site, expected):
    monkeypatch.setenv("LEETCODE_SITE", site)
    assert Config.from_env().site == expected


def test_unknown_host(monkeypatch):
    monkeypatch.setenv("LEETCODE_SITE", "https://leetcode.cn.example/")
    with pytest.raises(ValueError, match="LEETCODE_SITE"):
        Config.from_env()


@pytest.mark.parametrize(
    "zone,expected", [("", "Asia/Shanghai"), ("  ", "Asia/Shanghai"), (" UTC ", "UTC")]
)
def test_trim(monkeypatch, zone, expected):
    monkeypatch.setenv("LEETCODE_TIMEZONE", zone)
    monkeypatch.setenv("LEETCODE_USERNAME", " Alice-123 ")
    monkeypatch.setenv("LEETCODE_SESSION", "  Fake-session  ")
    monkeypatch.setenv("LEETCODE_CSRF_TOKEN", "  Fake-token  ")
    cfg = Config.from_env()
    assert cfg.timezone == expected
    assert (cfg.username, cfg.session, cfg.csrf) == (
        "Alice-123",
        "Fake-session",
        "Fake-token",
    )


@pytest.mark.parametrize("name", ["USERNAME", "SESSION", "CSRF_TOKEN"])
@pytest.mark.parametrize("separator", [" ", ";", ",", "\t", "\n", "中"])
def test_invalid_internal_character(monkeypatch, name, separator):
    monkeypatch.setenv("LEETCODE_" + name, "  private" + separator + "value  ")
    with pytest.raises(ValueError) as err:
        Config.from_env()
    assert "private" not in str(err.value)
