import hashlib
import secrets
import time
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from sqlalchemy import delete
from .database import RefreshToken

hasher = PasswordHasher()

def password_hash(password):
    return hasher.hash(password)

def valid_password(encoded, password):
    if not 12 <= len(password) <= 128:
        return False
    try:
        return hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def issue_tokens(db, user, secret):
    now = int(time.time())
    access = jwt.encode({'sub': str(user.id), 'iat': now, 'exp': now + 900,
                         'iss': 'face-attendance', 'typ': 'access', 'ver': user.auth_version}, secret, algorithm='HS256')
    refresh = secrets.token_urlsafe(48)
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id, RefreshToken.expires <= now))
    db.add(RefreshToken(digest=digest(refresh), user_id=user.id, expires=now + 604800))
    db.commit()
    return access, refresh

def consume_refresh(db, token, *, commit=True):
    # DELETE RETURNING makes refresh rotation single-use even under concurrent requests.
    result = db.execute(delete(RefreshToken).where(RefreshToken.digest == digest(token),
        RefreshToken.expires > int(time.time())).returning(RefreshToken.user_id)).scalar_one_or_none()
    if commit: db.commit()
    return result
