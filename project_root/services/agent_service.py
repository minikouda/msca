import asyncio
import json
from anthropic import AsyncAnthropic
from project_root.core.config import settings
from project_root.core.ws_manager import manager
from project_root.services.docker_service import docker_service
from project_root.agents.computer_tool import ComputerTool
from project_root.db.database import async_session
from project_root.db.models import SessionModel, SessionStatus, MessageModel, MessageRole
from sqlalchemy import update
import logging
from typing import Dict, cast

logger = logging.getLogger(__name__)

class AgentService:
    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        # session_id -> ComputerTool instance for HITL
        self.active_tools: Dict[str, ComputerTool] = {}

    async def _save_message(self, session_id: str, role: MessageRole, content):
        """Persist a chat message to the DB and broadcast it over WebSocket."""
        content_str = content if isinstance(content, str) else json.dumps(content)
        async with async_session() as db:
            msg = MessageModel(session_id=session_id, role=role, content=content_str)
            db.add(msg)
            await db.commit()
            await db.refresh(msg)
        await manager.broadcast_to_session(session_id, {
            "type": "message",
            "id": msg.id,
            "role": role.value,
            "content": content_str,
        })

    async def run_task(self, session_id: str, prompt: str):
        container_id = None
        try:
            # 1. Update status to RUNNING
            await self._update_session_status(session_id, SessionStatus.RUNNING)

            # 2. Spawn Docker worker
            worker_info = await docker_service.spawn_worker(session_id)
            container_id = worker_info["container_id"]
            
            # Get the container's internal Docker IP for the backend VNC proxy
            container_ip = await docker_service.get_container_ip(container_id)

            # Update container_id, vnc_port and container_ip in DB
            async with async_session() as db:
                await db.execute(
                    update(SessionModel)
                    .where(SessionModel.id == session_id)
                    .values(
                        container_id=container_id,
                        vnc_port=str(worker_info["vnc_port"]),
                        container_ip=container_ip,
                    )
                )
                await db.commit()

            # Wait for Xvfb, noVNC, x11vnc, and Firefox to fully start inside the container.
            # noVNC/x11vnc need ~5s; Firefox needs the full 15s.
            # Broadcast vnc_ready AFTER services are up so the browser connects successfully.
            await asyncio.sleep(15.0)
            await manager.broadcast_to_session(session_id, {
                "type": "vnc_ready",
                "vnc_port": worker_info["vnc_port"]
            })

            # 3. Initialize Tool
            computer_tool = ComputerTool(
                container_id=container_id,
                width=settings.DISPLAY_WIDTH,
                height=settings.DISPLAY_HEIGHT,
                display_num=settings.DISPLAY_NUM
            )
            self.active_tools[session_id] = computer_tool

            # 4. Agent Loop
            messages = [{"role": "user", "content": prompt}]
            await self._save_message(session_id, MessageRole.USER, prompt)

            for _ in range(15):  # max 15 agentic turns per session
                response = await self.client.beta.messages.create(
                    model=settings.ANTHROPIC_MODEL,
                    max_tokens=4096,
                    messages=messages,  # type: ignore[arg-type]
                    tools=[computer_tool.to_params()],  # type: ignore[arg-type]
                    betas=["computer-use-2025-01-24"]
                )

                messages.append({"role": "assistant", "content": response.content})  # type: ignore[dict-item]

                thought = "".join([c.text for c in response.content if c.type == "text"])
                if thought:
                    await self._save_message(session_id, MessageRole.ASSISTANT, thought)

                tool_use = [c for c in response.content if c.type == "tool_use"]
                if not tool_use:
                    break

                tool_results = []
                for tool in tool_use:
                    if tool.name == "computer":
                        action = cast(str, tool.input["action"])
                        tool_use_content = {"tool_use_id": tool.id, "action": action, "input": dict(cast(Dict[str, str], tool.input))}
                        await self._save_message(session_id, MessageRole.TOOL_USE, tool_use_content)

                        try:
                            tool_input = cast(Dict[str, str], tool.input)
                            result = await computer_tool(**tool_input)
                            result_content = {
                                "tool_use_id": tool.id,
                                "output": result.output,
                                "has_screenshot": bool(result.base64_image)
                            }
                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": tool.id,
                                "content": [
                                    {"type": "text", "text": result.output},
                                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": result.base64_image}}
                                ] if result.base64_image else result.output
                            })
                            await self._save_message(session_id, MessageRole.TOOL_RESULT, result_content)

                            if result.base64_image:
                                await manager.broadcast_to_session(session_id, {
                                    "type": "screenshot",
                                    "data": result.base64_image
                                })
                        except Exception as e:
                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": tool.id,
                                "content": f"Error: {str(e)}",
                                "is_error": True
                            })
                            await self._save_message(session_id, MessageRole.TOOL_RESULT, {"tool_use_id": tool.id, "error": str(e)})

                messages.append({"role": "user", "content": tool_results})  # type: ignore[dict-item]

            await self._update_session_status(session_id, SessionStatus.COMPLETED)
            await manager.broadcast_to_session(session_id, {"type": "status", "content": "completed"})
            # Keep container alive briefly so the user can review the final desktop state.
            await asyncio.sleep(60.0)

        except Exception as e:
            import traceback
            logger.error(f"Error in agent session {session_id}: {e}\n{traceback.format_exc()}")
            await self._update_session_status(session_id, SessionStatus.FAILED)
            await manager.broadcast_to_session(session_id, {"type": "error", "content": str(e)})
        finally:
            self.active_tools.pop(session_id, None)
            if container_id:
                await docker_service.teardown_worker(container_id)

    async def _update_session_status(self, session_id: str, status: SessionStatus):
        async with async_session() as db:
            await db.execute(
                update(SessionModel)
                .where(SessionModel.id == session_id)
                .values(status=status)
            )
            await db.commit()

agent_service = AgentService()
