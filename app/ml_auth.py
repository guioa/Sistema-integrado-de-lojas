"""OAuth do Mercado Livre: autorização única e renovação automática do token.

O access token do ML expira em ~6h. Guardamos access/refresh no banco
(tabela oauth_tokens) e renovamos sozinhos quando necessário.
"""

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import OAuthToken

log = logging.getLogger(__name__)

PROVIDER = "mercadolivre"
TOKEN_URL = "https://api.mercadolibre.com/oauth/token"
AUTHORIZATION_URL = "https://auth.mercadolivre.com.br/authorization"
SAFETY_MARGIN = timedelta(minutes=5)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def authorization_url(settings: Settings, redirect_uri: str) -> str:
    params = {
        "response_type": "code",
        "client_id": settings.ml_client_id,
        "redirect_uri": redirect_uri,
    }
    return f"{AUTHORIZATION_URL}?{urlencode(params)}"


def _save_token(session: Session, data: dict) -> OAuthToken:
    token = session.scalar(select(OAuthToken).where(OAuthToken.provider == PROVIDER))
    if token is None:
        token = OAuthToken(provider=PROVIDER, access_token="")
        session.add(token)
    token.access_token = data["access_token"]
    if data.get("refresh_token"):
        token.refresh_token = data["refresh_token"]
    expires_in = int(data.get("expires_in", 21600))
    token.expires_at = _now() + timedelta(seconds=expires_in)
    token.updated_at = _now()
    session.commit()
    return token


def get_valid_access_token(session: Session, settings: Settings) -> str:
    """Retorna um access token válido, renovando via refresh token se preciso."""
    token = session.scalar(select(OAuthToken).where(OAuthToken.provider == PROVIDER))
    if (
        token
        and token.access_token
        and token.expires_at
        and _aware(token.expires_at) > _now() + SAFETY_MARGIN
    ):
        return token.access_token

    refresh = (token.refresh_token if token else None) or settings.ml_refresh_token
    if not (settings.ml_client_id and settings.ml_client_secret and refresh):
        return settings.ml_access_token

    try:
        response = httpx.post(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "client_id": settings.ml_client_id,
                "client_secret": settings.ml_client_secret,
                "refresh_token": refresh,
            },
            timeout=settings.request_timeout,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        # Não logar a URL/resposta: pode conter dados do token.
        log.error("Falha ao renovar token do Mercado Livre (%s)", type(exc).__name__)
        return settings.ml_access_token

    return _save_token(session, response.json()).access_token


def exchange_code(
    session: Session, settings: Settings, code: str, redirect_uri: str
) -> OAuthToken:
    """Troca o code da autorização por access + refresh token."""
    response = httpx.post(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": settings.ml_client_id,
            "client_secret": settings.ml_client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        },
        timeout=settings.request_timeout,
    )
    response.raise_for_status()
    return _save_token(session, response.json())


def validate_access_token(access_token: str, timeout: float = 20.0) -> str | None:
    """Retorna o nickname do usuário se o token for válido, senão None."""
    if not access_token:
        return None
    try:
        response = httpx.get(
            "https://api.mercadolibre.com/users/me",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=timeout,
        )
        if response.status_code != 200:
            return None
        return response.json().get("nickname") or "usuario"
    except httpx.HTTPError:
        return None
