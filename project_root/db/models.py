from sqlalchemy import Column, String, DateTime, Text, Enum
from sqlalchemy.sql import func
from project_root.db.database import Base
import enum

class SessionStatus(enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"

class SessionModel(Base):
    __tablename__ = "sessions"
    
    id = Column(String, primary_key=True, index=True)
    prompt = Column(Text, nullable=False)
    status = Column(Enum(SessionStatus), default=SessionStatus.PENDING)
    container_id = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
