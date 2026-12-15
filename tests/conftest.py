import pytest
from fastapi.testclient import TestClient

from rift.api import create_app
from rift.config import Settings
from rift.db import migrate


@pytest.fixture
def config(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "RIFT_DATABASE_URL", "sqlite+aiosqlite:///" + (tmp_path / "unit.db").as_posix()
    )
    migrate()
    return Settings(_env_file=None, inline_worker=False)


@pytest.fixture
def api(config):
    with TestClient(create_app(config)) as client:
        yield client
