from __future__ import annotations

import json
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.db.models import AuditLog, User


def record_audit_event(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    user: Optional[User] = None,
    user_email: Optional[str] = None,
    ip_address: Optional[str] = None,
    status: str = "SUCCESS",
    details: Optional[Dict[str, Any]] = None,
    commit: bool = True,
) -> AuditLog:
    """Persist an immutable audit log entry without storing raw patient PII."""
    entry = AuditLog(
        user_id=user.id if user else None,
        user_email=user.email if user else user_email,
        user_role=user.role if user else None,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address=ip_address,
        status=status,
        details_json=json.dumps(details, ensure_ascii=False, default=str) if details else None,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    return entry
