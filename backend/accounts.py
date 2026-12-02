"""Account lifecycle; tokens are random, hashed, expiring and single-use."""
import json
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urlsplit
from sqlalchemy import delete, select
from .database import AccountToken, AccountAudit, RefreshToken, User
from .security import digest


def allowed(user):
    return user.active and user.approved and user.email_verified


def revoke(db, user):
    user.auth_version += 1
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    db.execute(delete(AccountToken).where(AccountToken.user_id == user.id))


def audit(db, user, actor, action):
    db.add(AccountAudit(user_id=user.id, actor_id=actor.id, action=action,
                        changed_at=datetime.now(timezone.utc).isoformat()))


class AccountService:
    def __init__(self):
        self.require_email = os.getenv('REQUIRE_EMAIL_VERIFICATION') == '1'
        self.require_approval = os.getenv('REQUIRE_STUDENT_APPROVAL') == '1'
        self.key = os.getenv('RESEND_API_KEY', '')
        self.sender = os.getenv('EMAIL_FROM', '')
        self.origin = os.getenv('PUBLIC_BASE_URL', '').rstrip('/')
        parsed = urlsplit(self.origin)
        self.configured = bool(self.key and self.sender and parsed.hostname and not parsed.username and not parsed.query and not parsed.fragment and not parsed.path and (parsed.scheme == 'https' or (parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1'))))
        if self.require_email and not self.configured:
            raise RuntimeError('Email verification requires RESEND_API_KEY, EMAIL_FROM and PUBLIC_BASE_URL')

    def deliver(self, email, purpose, token):
        path = '/verify-email' if purpose == 'verify' else '/reset-password'
        link = self.origin + path + '#' + urlencode({'token': token})
        subject = 'Verify your Presence email' if purpose == 'verify' else 'Reset your Presence password'
        payload = json.dumps({'from':self.sender, 'to':[email], 'subject':subject,
                              'text':subject + '\n\n' + link + '\n\nIgnore this message if you did not request it.'}).encode()
        request = Request('https://api.resend.com/emails', data=payload, headers={'Authorization':'Bearer '+self.key, 'Content-Type':'application/json'}, method='POST')
        with urlopen(request, timeout=8) as response:
            if not 200 <= response.status < 300:
                raise RuntimeError('Email delivery failed')

    def send(self, db, user, purpose):
        if not self.configured: return False
        # Serialize token replacement with account changes.
        user = db.scalar(select(User).where(User.id == user.id).with_for_update().execution_options(populate_existing=True))
        if not user.active or (purpose == 'verify' and user.email_verified): return False
        token = secrets.token_urlsafe(32)
        db.execute(delete(AccountToken).where(AccountToken.user_id == user.id, AccountToken.purpose == purpose))
        db.add(AccountToken(digest=digest(token), user_id=user.id, purpose=purpose,
                            expires=int(time.time()) + (86400 if purpose == 'verify' else 1800)))
        db.commit()
        try:
            self.deliver(user.email, purpose, token)
            return True
        except Exception:
            logging.getLogger('presence').warning('Account email delivery failed')
            return False

    def consume(self, db, token, purpose):
        if not 32 <= len(token) <= 128: return None
        hashed = digest(token)
        row = db.get(AccountToken, hashed)
        if not row or row.purpose != purpose or row.expires <= int(time.time()): return None
        user = db.scalar(select(User).where(User.id == row.user_id).with_for_update().execution_options(populate_existing=True))
        if not user or not user.active: return None
        result = db.execute(delete(AccountToken).where(AccountToken.digest == hashed, AccountToken.purpose == purpose, AccountToken.expires > int(time.time())).returning(AccountToken.user_id)).scalar_one_or_none()
        return user if result is not None else None
