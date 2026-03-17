from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime
from project_root.db.models import SessionStatus, MessageRole

class TaskRequest(BaseModel):
    prompt: str

class SessionResponse(BaseModel):
    id: str
    prompt: str
    status: SessionStatus
    created_at: datetime
    vnc_port: Optional[str] = None

    class Config:
        from_attributes = True

class MessageResponse(BaseModel):
    id: int
    session_id: str
    role: MessageRole
    content: str
    created_at: datetime

    class Config:
        from_attributes = True
