from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from project_root.schemas.task_schema import TaskRequest, SessionResponse, MessageResponse
from project_root.db.database import get_db
from project_root.db.models import SessionModel, SessionStatus, MessageModel
from project_root.core.ws_manager import manager
from project_root.services.agent_service import agent_service
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
import uuid
import asyncio
import json

router = APIRouter()

@router.get("/sessions", response_model=List[SessionResponse])
async def list_sessions(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SessionModel).order_by(SessionModel.created_at.desc()))
    return result.scalars().all()

@router.post("/sessions", response_model=SessionResponse)
async def create_session(request: TaskRequest, db: AsyncSession = Depends(get_db)):
    session_id = str(uuid.uuid4())

    new_session = SessionModel(
        id=session_id,
        prompt=request.prompt,
        status=SessionStatus.PENDING
    )

    db.add(new_session)
    await db.commit()
    await db.refresh(new_session)

    # Start the agent task in the background
    asyncio.create_task(agent_service.run_task(session_id, request.prompt))

    return new_session

@router.get("/sessions/{session_id}", response_model=SessionResponse)
async def get_session(session_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SessionModel).where(SessionModel.id == session_id))
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session

@router.get("/sessions/{session_id}/messages", response_model=List[MessageResponse])
async def get_session_messages(session_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(MessageModel)
        .where(MessageModel.session_id == session_id)
        .order_by(MessageModel.created_at.asc())
    )
    return result.scalars().all()

@router.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await manager.connect(session_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                payload = json.loads(data)
                if payload.get("type") == "user_input":
                    # Human-in-the-loop: relay input to the tool
                    tool = agent_service.active_tools.get(session_id)
                    if tool:
                        action = payload.get("action")
                        # Run the tool call in the background to not block the WS loop
                        asyncio.create_task(tool(action=action, **payload))
            except Exception as e:
                # Log error or send back to client
                pass
    except WebSocketDisconnect:
        manager.disconnect(session_id, websocket)
