import os
from env_mode import is_production
import secrets
import jwt
import bcrypt
from datetime import datetime, timezone, timedelta
from fastapi import HTTPException, Depends, Request
from typing import Optional

def _secret(name: str) -> str:
    """A signing secret from the environment. There is no built-in default: a default in a public repo would let
    anyone forge sign-in tokens. Without the variable, production refuses to start and any other environment
    gets a random secret for this process only (sessions end when the server restarts)."""
    value = os.environ.get(name, '').strip()
    if value:
        return value
    if is_production():
        raise RuntimeError(f'{name} must be set in production (APP_ENV=production or a Render host)')
    return secrets.token_urlsafe(48)


JWT_SECRET = _secret('JWT_SECRET')
JWT_REFRESH_SECRET = _secret('JWT_REFRESH_SECRET')
JWT_ALGORITHM = 'HS256'
ACCESS_TOKEN_EXPIRE_MINUTES = 60
REFRESH_TOKEN_EXPIRE_DAYS = 30
# A file token goes in photo links, where it can end up in logs, referrers and browser history, so it can only read
# files and it runs out quickly. The app asks for a fresh one before it does.
FILE_TOKEN_EXPIRE_MINUTES = 30

def _bcrypt_bytes(password: str) -> bytes:
    # bcrypt has always read only the first 72 bytes (newer releases raise on more). Cutting here does the same
    # thing explicitly, so every existing hash still checks out and a long password never causes an error.
    return password.encode('utf-8')[:72]

def hash_password(password: str) -> str:
    return bcrypt.hashpw(_bcrypt_bytes(password), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(_bcrypt_bytes(password), hashed.encode('utf-8'))

def create_access_token(user_id: str, email: str, token_version: int = 0) -> str:
    # 'tv' is the account's token_version, checked on every request, so ending a session ends its access tokens too.
    payload = {
        'user_id': user_id,
        'email': email,
        'exp': datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
        'type': 'access',
        'tv': int(token_version or 0),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def create_refresh_token(user_id: str, token_version: int = 0) -> str:
    # 'tv' is the account's token_version; a password reset raises it, which ends every earlier session.
    payload = {
        'user_id': user_id,
        'exp': datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        'type': 'refresh',
        'tv': int(token_version or 0),
    }
    return jwt.encode(payload, JWT_REFRESH_SECRET, algorithm=JWT_ALGORITHM)

def create_file_token(user_id: str) -> str:
    payload = {
        'user_id': user_id,
        'exp': datetime.now(timezone.utc) + timedelta(minutes=FILE_TOKEN_EXPIRE_MINUTES),
        'type': 'file',
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def decode_file_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail='Invalid file token')
    if payload.get('type') != 'file':
        raise HTTPException(status_code=401, detail='Invalid file token')
    return payload

def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get('type') != 'access':
            raise HTTPException(status_code=401, detail='Invalid token type')
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail='Token expired')
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail='Invalid token')

def decode_refresh_token(token: str) -> dict:
    try:
        payload = jwt.decode(token, JWT_REFRESH_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get('type') != 'refresh':
            raise HTTPException(status_code=401, detail='Invalid token type')
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail='Refresh token expired')
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail='Invalid refresh token')

async def get_current_user(request: Request) -> dict:
    # The sign-in token is accepted only in the Authorization header, never in a URL.
    auth_header = request.headers.get('Authorization')
    token = auth_header[7:] if auth_header and auth_header.startswith('Bearer ') else None
    if not token:
        raise HTTPException(status_code=401, detail='Not authenticated')
    payload = decode_access_token(token)
    return payload

async def get_optional_user(request: Request) -> Optional[dict]:
    try:
        return await get_current_user(request)
    except HTTPException:
        return None
