import asyncio
import json
import platform
from datetime import datetime
from typing import Any, cast

from anthropic import AsyncAnthropic
from anthropic.types.beta import (
    BetaContentBlockParam,
    BetaImageBlockParam,
    BetaTextBlock,
    BetaTextBlockParam,
    BetaToolResultBlockParam,
    BetaToolUseBlockParam,
)

from project_root.core.config import settings
from project_root.core.ws_manager import manager
from project_root.services.docker_service import docker_service
from project_root.agents.computer_tool import ComputerTool, ToolError
from project_root.db.database import async_session
from project_root.db.models import SessionModel, SessionStatus, MessageModel, MessageRole
from sqlalchemy import update
import logging

logger = logging.getLogger(__name__)

# ── System prompt (from legacy loop.py) ──────────────────────────────────────
SYSTEM_PROMPT = f"""<SYSTEM_CAPABILITY>
* You are utilising an Ubuntu virtual machine using {platform.machine()} architecture with internet access.
* You can feel free to install Ubuntu applications with your bash tool. Use curl instead of wget.
* To open firefox, please just click on the firefox icon. Note, firefox-esr is what is installed on your system.
* Using bash tool you can start GUI applications, but you need to set export DISPLAY=:1 and use a subshell. For example "(DISPLAY=:1 xterm &)". GUI apps run with bash tool will appear within your desktop environment, but they may take some time to appear. Take a screenshot to confirm it did.
* When using your computer function calls, they take a while to run and send back to you. Where possible/feasible, try to chain multiple of these calls all into one function calls request.
* The current date is {datetime.today().strftime("%A, %B %-d, %Y")}.
</SYSTEM_CAPABILITY>

<IMPORTANT>
* When using Firefox, if a startup wizard appears, IGNORE IT. Do not even click "skip this step". Instead, click on the address bar where it says "Search or enter address", and enter the appropriate search term or URL there.
* If the item you are looking at is a pdf, if after taking a single screenshot of the pdf it seems that you want to read the entire document instead of trying to continue to read the pdf from your screenshots + navigation, determine the URL, use curl to download the pdf, install and use pdftotext to convert it to a text file, and then read that text file directly.
</IMPORTANT>"""

# Only keep this many recent screenshots in context (mirrors legacy only_n_most_recent_images)
ONLY_N_MOST_RECENT_IMAGES = 3


# ── Helpers (ported from legacy loop.py) ─────────────────────────────────────

def _response_to_params(response) -> list[BetaContentBlockParam]:
    """Convert API response content blocks to params for the next message."""
    res: list[BetaContentBlockParam] = []
    for block in response.content:
        if isinstance(block, BetaTextBlock):
            if block.text:
                res.append(BetaTextBlockParam(type="text", text=block.text))
        else:
            res.append(cast(BetaToolUseBlockParam, block.model_dump()))
    return res


def _make_tool_result(result, tool_use_id: str) -> BetaToolResultBlockParam:
    """Convert a ToolResult to an API tool result block (mirrors legacy _make_api_tool_result)."""
    content: list[BetaTextBlockParam | BetaImageBlockParam] | str = []
    is_error = False

    if result.error:
        is_error = True
        content = result.error
    else:
        if result.output:
            content.append({"type": "text", "text": result.output})  # type: ignore[arg-type]
        if result.base64_image:
            content.append({  # type: ignore[arg-type]
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": result.base64_image,
                },
            })

    return {
        "type": "tool_result",
        "content": content,
        "tool_use_id": tool_use_id,
        "is_error": is_error,
    }


def _filter_recent_images(messages: list, images_to_keep: int):
    """Drop old screenshots from tool results to stay within context limits."""
    if not images_to_keep:
        return

    tool_results = [
        item
        for msg in messages
        for item in (msg["content"] if isinstance(msg.get("content"), list) else [])
        if isinstance(item, dict) and item.get("type") == "tool_result"
    ]

    total = sum(
        1
        for tr in tool_results
        for c in (tr.get("content") or [])
        if isinstance(c, dict) and c.get("type") == "image"
    )

    to_remove = total - images_to_keep
    for tr in tool_results:
        if not isinstance(tr.get("content"), list):
            continue
        new_content = []
        for c in tr["content"]:
            if isinstance(c, dict) and c.get("type") == "image" and to_remove > 0:
                to_remove -= 1
                continue
            new_content.append(c)
        tr["content"] = new_content


# ── AgentService ──────────────────────────────────────────────────────────────

class AgentService:
    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        self.active_tools: dict[str, ComputerTool] = {}

    async def _save_message(self, session_id: str, role: MessageRole, content: Any):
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
            await self._update_session_status(session_id, SessionStatus.RUNNING)

            # Spawn worker container
            worker_info = await docker_service.spawn_worker(session_id)
            container_id = worker_info["container_id"]

            # Store container_id immediately (needed for cleanup)
            async with async_session() as db:
                await db.execute(
                    update(SessionModel)
                    .where(SessionModel.id == session_id)
                    .values(container_id=container_id)
                )
                await db.commit()

            # Wait for Xvfb, x11vnc, noVNC and Firefox to be ready
            await asyncio.sleep(15.0)

            # Write vnc_port + container_ip — frontend poller connects once it sees these
            container_ip = await docker_service.get_container_ip(container_id)
            async with async_session() as db:
                await db.execute(
                    update(SessionModel)
                    .where(SessionModel.id == session_id)
                    .values(
                        vnc_port=str(worker_info["vnc_port"]),
                        container_ip=container_ip,
                    )
                )
                await db.commit()

            computer_tool = ComputerTool(
                container_id=container_id,
                width=settings.DISPLAY_WIDTH,
                height=settings.DISPLAY_HEIGHT,
                display_num=settings.DISPLAY_NUM,
            )
            self.active_tools[session_id] = computer_tool

            # Agent loop — mirrors legacy sampling_loop
            messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
            await self._save_message(session_id, MessageRole.USER, prompt)

            for _ in range(20):  # max turns
                _filter_recent_images(messages, ONLY_N_MOST_RECENT_IMAGES)

                response = await self.client.beta.messages.create(
                    model=settings.ANTHROPIC_MODEL,
                    max_tokens=4096,
                    system=SYSTEM_PROMPT,
                    messages=messages,  # type: ignore[arg-type]
                    tools=[computer_tool.to_params()],  # type: ignore[arg-type]
                    betas=["computer-use-2025-01-24"],
                )

                # Convert response to params (mirrors _response_to_params)
                response_params = _response_to_params(response)
                messages.append({"role": "assistant", "content": response_params})

                # Broadcast text thoughts
                for block in response_params:
                    if isinstance(block, dict) and block.get("type") == "text":
                        thought = block.get("text", "")
                        if thought:
                            await self._save_message(session_id, MessageRole.ASSISTANT, thought)

                # Execute tool calls
                tool_result_content: list[BetaToolResultBlockParam] = []
                for block in response_params:
                    if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                        continue

                    tool_block = cast(BetaToolUseBlockParam, block)
                    tool_input = cast(dict[str, Any], tool_block.get("input", {}))
                    tool_id    = tool_block["id"]
                    action     = tool_input.get("action", "")

                    await self._save_message(session_id, MessageRole.TOOL_USE, {
                        "tool_use_id": tool_id,
                        "action": action,
                        "input": tool_input,
                    })
                    await manager.broadcast_to_session(session_id, {
                        "type": "tool_use",
                        "action": action,
                    })

                    try:
                        result = await computer_tool(**tool_input)
                    except ToolError as e:
                        from project_root.agents.computer_tool import ToolResult
                        result = ToolResult(error=e.message)
                    except Exception as e:
                        from project_root.agents.computer_tool import ToolResult
                        result = ToolResult(error=str(e))

                    api_result = _make_tool_result(result, tool_id)
                    tool_result_content.append(api_result)

                    await self._save_message(session_id, MessageRole.TOOL_RESULT, {
                        "tool_use_id": tool_id,
                        "output": result.output,
                        "error": result.error,
                        "has_screenshot": bool(result.base64_image),
                    })

                    if result.base64_image:
                        await manager.broadcast_to_session(session_id, {
                            "type": "screenshot",
                            "data": result.base64_image,
                        })

                if not tool_result_content:
                    break  # No tool calls → agent is done

                messages.append({"role": "user", "content": tool_result_content})

            await self._update_session_status(session_id, SessionStatus.COMPLETED)
            await manager.broadcast_to_session(session_id, {"type": "status", "content": "completed"})
            # Keep container alive for post-task review
            await asyncio.sleep(300.0)

        except Exception as e:
            import traceback
            logger.error(f"[{session_id[:8]}] Agent error: {e}\n{traceback.format_exc()}")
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
