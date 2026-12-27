"""The demo-data script must never touch a production or remote database."""

import pytest

from app.core.config import settings
from app.scripts import seed_demo


@pytest.mark.parametrize(("env", "url"), [
    ("production", "postgresql+asyncpg://gis:x@localhost:5432/gis"),
    ("development", "postgresql+asyncpg://gis:x@db.example.com:5432/gis"),
])
def test_refuses_production_and_remote_databases(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], env: str, url: str
) -> None:
    monkeypatch.setattr(settings, "ENV", env)
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    assert seed_demo.main(["--email", "someone@example.com"]) == 2
    assert "refused" in capsys.readouterr().err
