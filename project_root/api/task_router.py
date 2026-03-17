from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException, Request
from fastapi.responses import Response
from project_root.schemas.task_schema import TaskRequest, SessionResponse, MessageResponse
from project_root.db.database import get_db, async_session as make_session
from project_root.db.models import SessionModel, SessionStatus, MessageModel
from project_root.core.ws_manager import manager
from project_root.services.agent_service import agent_service
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
import uuid
import asyncio
import json
import httpx
import websockets
import logging

logger = logging.getLogger(__name__)
router = APIRouter()

# Shared httpx client — reuses TCP connections across all proxy requests
_http_client = httpx.AsyncClient(timeout=10.0)

# ── REST endpoints ────────────────────────────────────────────────────────────

@router.get("/sessions", response_model=List[SessionResponse])
async def list_sessions(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(SessionModel).order_by(SessionModel.created_at.desc()))
    return result.scalars().all()

@router.post("/sessions", response_model=SessionResponse)
async def create_session(request: TaskRequest, db: AsyncSession = Depends(get_db)):
    session_id = str(uuid.uuid4())
    new_session = SessionModel(id=session_id, prompt=request.prompt, status=SessionStatus.PENDING)
    db.add(new_session)
    await db.commit()
    await db.refresh(new_session)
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

# ── VNC Proxy ─────────────────────────────────────────────────────────────────

async def _get_container_ip_with_retry(session_id: str) -> str:
    """Open a fresh DB session each retry so we always see the latest committed value."""
    for attempt in range(10):
        async with make_session() as db:
            result = await db.execute(select(SessionModel).where(SessionModel.id == session_id))
            session = result.scalar_one_or_none()
            if session and session.container_ip:
                return str(session.container_ip)
        if attempt < 9:
            await asyncio.sleep(1.0)
    raise HTTPException(status_code=503, detail="VNC not ready — container IP unavailable")

@router.get("/sessions/{session_id}/vnc/{path:path}")
async def vnc_http_proxy(session_id: str, path: str, request: Request):
    """Proxy noVNC static files through the backend."""
    ip = await _get_container_ip_with_retry(session_id)
    url = f"http://{ip}:6080/{path}"
    try:
        resp = await _http_client.get(url, params=dict(request.query_params))
    except Exception as e:
        logger.warning(f"VNC HTTP proxy error for {url}: {e}")
        raise HTTPException(status_code=502, detail=str(e))
    headers = {k: v for k, v in resp.headers.items()
               if k.lower() not in ("transfer-encoding", "connection", "content-encoding")}
    return Response(content=resp.content, status_code=resp.status_code, headers=headers)

@router.websocket("/sessions/{session_id}/vnc-ws")
async def vnc_ws_proxy(websocket: WebSocket, session_id: str):
    """Relay the noVNC WebSocket (VNC stream) between browser and worker container."""
    ip = await _get_container_ip_with_retry(session_id)

    # Pass through the subprotocol the browser requests (binary or base64)
    requested_protocols = websocket.headers.get("sec-websocket-protocol", "")
    subprotocols = [s.strip() for s in requested_protocols.split(",") if s.strip()]
    chosen = subprotocols[0] if subprotocols else None

    await websocket.accept(subprotocol=chosen)

    target_url = f"ws://{ip}:6080/websockify"
    logger.info(f"[{session_id[:8]}] VNC WS proxy → {target_url} subprotocol={chosen}")

    try:
        async with websockets.connect(  # type: ignore[call-arg]
            target_url,
            subprotocols=subprotocols or None,  # type: ignore[arg-type]
        ) as upstream:

            async def browser_to_upstream():
                try:
                    while True:
                        msg = await websocket.receive()
                        if "bytes" in msg and msg["bytes"] is not None:
                            await upstream.send(msg["bytes"])
                        elif "text" in msg and msg["text"] is not None:
                            await upstream.send(msg["text"])
                        else:
                            break  # disconnect message
                except (WebSocketDisconnect, Exception):
                    pass

            async def upstream_to_browser():
                try:
                    async for data in upstream:
                        if isinstance(data, bytes):
                            await websocket.send_bytes(data)
                        else:
                            await websocket.send_text(data)
                except Exception:
                    pass

            # Run both directions; cancel the peer when either exits
            t1 = asyncio.create_task(browser_to_upstream())
            t2 = asyncio.create_task(upstream_to_browser())
            done, pending = await asyncio.wait([t1, t2], return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    except Exception as e:
        logger.warning(f"[{session_id[:8]}] VNC WS proxy error: {e}")
    finally:
        try:
            await websocket.close()
        except Exception:
            pass

# ── Agent WebSocket ───────────────────────────────────────────────────────────

@router.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await manager.connect(session_id, websocket)
    try:
        while True:
            data = await websocket.receive_text()
            try:
                payload = json.loads(data)
                if payload.get("type") == "user_input":
                    tool = agent_service.active_tools.get(session_id)
                    if tool:
                        action = payload.get("action")
                        asyncio.create_task(tool(action=action, **payload))
            except Exception:
                pass
    except WebSocketDisconnect:
        manager.disconnect(session_id, websocket)
