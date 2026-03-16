from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException, BackgroundTasks
import uuid
import logging
import asyncio

# Assuming basic schemas exist for typing
from schemas.task_schema import TaskRequest, TaskResponse
from core.ws_manager import ws_manager
from services.agent_service import run_task

logger = logging.getLogger(__name__)

router = APIRouter()

@router.post("/sessions", response_model=TaskResponse)
async def create_session(request: TaskRequest):
    """
    STRICTLY NON-BLOCKING:
    Creates a new session and immediately spawns a background task for the agent.
    Returns the session_id so the client can connect via WebSocket.
    """
    session_id = str(uuid.uuid4())
    
    # In a real app, we would insert a DB record here via aiosqlite/SQLAlchemy (Async)
    # db_record = await db.create_task_record(session_id, request.prompt)
    logger.info(f"Created new session {session_id} for prompt: '{request.prompt}'")

    # Start the agent loop in the background. 
    # Using asyncio.create_task to ensure it runs concurrently and non-blocking.
    asyncio.create_task(run_task(session_id, request.prompt))

    return TaskResponse(
        session_id=session_id,
        status="processing",
        message="Agent spawned and task started."
    )


@router.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    """
    WebSocket endpoint for real-time streaming of agent progress.
    """
    await ws_manager.connect(session_id, websocket)
    try:
        while True:
            # We keep the connection alive and can accept incoming commands if needed
            data = await websocket.receive_text()
            logger.debug(f"Received data from client in session {session_id}: {data}")
    except WebSocketDisconnect:
        ws_manager.disconnect(session_id, websocket)
    except Exception as e:
        logger.error(f"WebSocket error for session {session_id}: {e}")
        ws_manager.disconnect(session_id, websocket)
