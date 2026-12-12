from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.config import Settings
from app.ml_auth import get_valid_access_token
from app.models import OAuthToken


def _settings(**overrides) -> Settings:
    values = {"_env_file": None}
    values.update(overrides)
    return Settings(**values)


def test_uses_cached_valid_token(session):
    session.add(
        OAuthToken(
            provider="mercadolivre",
            access_token="cache",
            refresh_token="r1",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
    )
    session.commit()
    assert get_valid_access_token(session, _settings(ml_access_token="manual")) == "cache"


def test_refreshes_expired_token(monkeypatch, session):
    session.add(
        OAuthToken(
            provider="mercadolivre",
            access_token="velho",
            refresh_token="r1",
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
        )
    )
    session.commit()

    calls = {}

    class FakeResponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {"access_token": "novo", "refresh_token": "r2", "expires_in": 21600}

    def fake_post(url, data=None, timeout=None):
        calls.update(data)
        return FakeResponse()

    monkeypatch.setattr("app.ml_auth.httpx.post", fake_post)
    settings = _settings(ml_client_id="id", ml_client_secret="segredo")
    assert get_valid_access_token(session, settings) == "novo"
    assert calls["grant_type"] == "refresh_token"
    assert calls["refresh_token"] == "r1"

    stored = session.scalar(select(OAuthToken))
    assert stored.access_token == "novo"
    assert stored.refresh_token == "r2"
    assert stored.expires_at is not None


def test_falls_back_to_manual_token_without_credentials(session):
    assert get_valid_access_token(session, _settings(ml_access_token="manual")) == "manual"
