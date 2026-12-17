import os
import secrets
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


@dataclass(frozen=True)
class Identity:
    identity: str
    company_id: str
    role: str


IDENTITY_ENV = {
    "ALDER_FEED_TOKEN": Identity("alder_feed", "alder", "feed"),
    "BIRCH_FEED_TOKEN": Identity("birch_feed", "birch", "feed"),
    "ALDER_OPS_TOKEN": Identity("alder_ops", "alder", "operations"),
    "ALDER_FIN_TOKEN": Identity("alder_fin", "alder", "finance"),
    "BIRCH_OPS_TOKEN": Identity("birch_ops", "birch", "operations"),
    "BIRCH_FIN_TOKEN": Identity("birch_fin", "birch", "finance"),
}
bearer_scheme = HTTPBearer(auto_error=False)


def load_identities(require_all: bool = False) -> dict[str, Identity]:
    identities: dict[str, Identity] = {}
    missing: list[str] = []
    for env_name, identity in IDENTITY_ENV.items():
        token = os.getenv(env_name, "").strip()
        if not token:
            missing.append(env_name)
            continue
        if token in identities:
            raise RuntimeError(f"Bearer tokens must be unique; duplicate value configured for {env_name}")
        identities[token] = identity

    if require_all and missing:
        raise RuntimeError(f"Missing required demo token environment variables: {', '.join(missing)}")
    return identities


def get_identity(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Identity:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    identities: dict[str, Identity] = request.app.state.identities
    for token, identity in identities.items():
        if secrets.compare_digest(credentials.credentials, token):
            return identity
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid bearer token",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_role(identity: Identity, *roles: str) -> Identity:
    if identity.role not in roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role")
    return identity
