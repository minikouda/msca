from pydantic import BaseModel
from typing import Optional
from datetime import datetime
from project_root.db.models import SessionStatus

class TaskRequest(BaseModel):
    prompt: str

class SessionResponse(BaseModel):
    id: str
    prompt: str
    status: SessionStatus
    created_at: datetime

    class Config:
        from_attributes = True
