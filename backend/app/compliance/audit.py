from sqlalchemy.orm import Session

from app.core import context
from app.models import AuditLog, User


def audit(db: Session, actor: User | None, action: str, target_type: str | None = None,
          target_id: str | None = None, org_id: str | None = None, **details) -> None:
    """Record who did what. The request's IP and id are attached so entries can be matched to logs."""
    db.add(AuditLog(org_id=org_id or (actor.org_id if actor else None), actor_id=actor.id if actor else None,
                    action=action, target_type=target_type, target_id=target_id, details=details,
                    ip=context.client_ip.get(), request_id=context.request_id.get()))
