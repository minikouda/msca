from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from project_root.schemas.task_schema import TaskRequest, SessionResponse
from project_root.db.database import get_db
from project_root.db.models import SessionModel, SessionStatus
from project_root.core.ws_manager import manager
from project_root.services.agent_service import agent_service
from sqlalchemy.ext.asyncio import AsyncSession
import uuid
import asyncio

router = APIRouter()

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
    # This is non-blocking
    asyncio.create_task(agent_service.run_task(session_id, request.prompt))
    
    return new_session

@router.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await manager.connect(session_id, websocket)
    try:
        while True:
            # We can receive heartbeat or stop commands from client here
            data = await websocket.receive_text()
            # For now just keep connection open
    except WebSocketDisconnect:
        manager.disconnect(session_id, websocket)
