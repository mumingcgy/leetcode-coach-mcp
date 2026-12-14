import pytest

from leetcode_coach_mcp.config import Config
from leetcode_coach_mcp.storage import Storage


@pytest.fixture
def config(tmp_path):
    return Config(
        db_path=tmp_path / "test.sqlite", username="alice", notes_dir=tmp_path / "notes"
    )


@pytest.fixture
def db(config):
    return Storage(config)
