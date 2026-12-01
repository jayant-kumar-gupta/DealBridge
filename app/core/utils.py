import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import settings
from app.core.database import SessionDep
from app.models.database import User
from app.schemas.users import Token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/login/")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRATION = settings.ACCESS_TOKEN_EXPIRE_MINUTES
_password_hash = PasswordHash.recommended()


def _get_secret_key() -> str:
    secret_key = os.getenv("SECRET_KEY") or settings.SECRET_KEY
    if not secret_key:
        raise RuntimeError(
            "SECRET_KEY is not configured. Set SECRET_KEY in your environment or .env file."
        )
    return secret_key


def hash(password: str) -> str:
    return _password_hash.hash(password)


def verify(password1: str, password2: str) -> bool:
    return _password_hash.verify(password1, password2)


def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, _get_secret_key(), algorithm=ALGORITHM)


def verify_access_token(token: str, credential_exception: HTTPException) -> Token:
    try:
        payload = jwt.decode(token, _get_secret_key(), algorithms=[ALGORITHM])
        user_id = payload.get("user_id")
        role = payload.get("role")

        if user_id is None:
            raise credential_exception

        return Token(user_id=user_id, role=role)
    except InvalidTokenError:
        raise credential_exception


def get_current_user(session: SessionDep, token: str = Depends(oauth2_scheme)) -> User:
    credential_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credential not validated.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    token_data = verify_access_token(token, credential_exception)
    user = session.get(User, token_data.user_id)
    if user is None:
        raise credential_exception

    return user


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not allowed to access this page.",
        )
    return current_user
