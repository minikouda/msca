import asyncio
from anthropic import AsyncAnthropic
from project_root.core.config import settings
from project_root.core.ws_manager import manager
from project_root.services.docker_service import docker_service
from project_root.agents.computer_tool import ComputerTool
from project_root.db.database import async_session
from project_root.db.models import SessionModel, SessionStatus
from sqlalchemy import update
import logging

logger = logging.getLogger(__name__)

class AgentService:
    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)

    async def run_task(self, session_id: str, prompt: str):
        container_id = None
        try:
            # 1. Update status to RUNNING
            await self._update_session_status(session_id, SessionStatus.RUNNING)

            # 2. Spawn Docker worker
            worker_info = await docker_service.spawn_worker(session_id)
            container_id = worker_info["container_id"]
            
            # Update container_id in DB
            async with async_session() as db:
                await db.execute(
                    update(SessionModel)
                    .where(SessionModel.id == session_id)
                    .values(container_id=container_id)
                )
                await db.commit()

            # 3. Initialize Tool
            computer_tool = ComputerTool(
                container_id=container_id,
                width=settings.DISPLAY_WIDTH,
                height=settings.DISPLAY_HEIGHT,
                display_num=settings.DISPLAY_NUM
            )

            # 4. Agent Loop
            messages = [{"role": "user", "content": prompt}]
            
            # We'll run a max of 15 iterations for safety in this demo
            for i in range(15):
                response = await self.client.beta.messages.create(
                    model=settings.ANTHROPIC_MODEL,
                    max_tokens=4096,
                    messages=messages,
                    tools=[computer_tool.to_params()],
                    betas=["computer-use-2024-10-22", "computer-use-2025-01-24"]
                )

                # Process response
                messages.append({"role": "assistant", "content": response.content})
                
                # Stream thought to client
                thought = "".join([c.text for c in response.content if c.type == "text"])
                if thought:
                    await manager.broadcast_to_session(session_id, {"type": "thought", "content": thought})

                tool_use = [c for c in response.content if c.type == "tool_use"]
                if not tool_use:
                    break # Task finished
                
                tool_results = []
                for tool in tool_use:
                    if tool.name == "computer":
                        await manager.broadcast_to_session(session_id, {"type": "tool_use", "action": tool.input["action"]})
                        
                        try:
                            result = await computer_tool(**tool.input)
                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": tool.id,
                                "content": [
                                    {"type": "text", "text": result.output},
                                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": result.base64_image}}
                                ] if result.base64_image else result.output
                            })
                            
                            # Stream screenshot back to client if present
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

                messages.append({"role": "user", "content": tool_results})

            await self._update_session_status(session_id, SessionStatus.COMPLETED)
            await manager.broadcast_to_session(session_id, {"type": "status", "content": "completed"})

        except Exception as e:
            logger.error(f"Error in agent session {session_id}: {e}")
            await self._update_session_status(session_id, SessionStatus.FAILED)
            await manager.broadcast_to_session(session_id, {"type": "error", "content": str(e)})
        finally:
            if container_id:
                # 5. Cleanup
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
