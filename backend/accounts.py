"""Account status, credential revocation and audit records."""
from datetime import datetime, timezone
from sqlalchemy import delete
from .database import AccountAudit, RefreshToken


def allowed(user):
    return user.active


def revoke(db, user):
    user.auth_version += 1
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))


def audit(db, user, actor, action):
    db.add(AccountAudit(user_id=user.id, actor_id=actor.id, action=action,
                        changed_at=datetime.now(timezone.utc).isoformat()))
