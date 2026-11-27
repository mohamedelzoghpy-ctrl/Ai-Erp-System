"""Platform schemas: audit log, user activity, attachments."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from .common import ORMModel

class AuditLogOut(ORMModel):
    id: int
    created_at: datetime
    username: Optional[str] = None
    action: str
    entity: str
    entity_id: Optional[int] = None
    summary: Optional[str] = None


class UserActivity(BaseModel):
    """مراقبة المستخدم: سجل نشاطه كاملاً من أول تسجيل دخول حتى الآن."""

    username: str
    full_name: Optional[str] = None
    first_login: Optional[datetime] = None
    last_login: Optional[datetime] = None
    login_count: int = 0
    total: int
    logs: List[AuditLogOut]


class AttachmentOut(ORMModel):
    id: int
    entity_type: str
    entity_id: int
    filename: str
    content_type: str
    size: int
    uploaded_by: Optional[int] = None
    created_at: datetime
