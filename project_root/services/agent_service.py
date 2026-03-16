import asyncio
import logging
import traceback
from typing import Optional

from services.docker_service import docker_service
from core.ws_manager import ws_manager

logger = logging.getLogger(__name__)

async def run_task(session_id: str, prompt: str):
    """
    The core async background loop for a specific session.
    It guarantees isolation by spawning a dedicated Docker container and 
    guarantees teardown using try...finally.
    """
    container_info: Optional[dict] = None
    
    try:
        # Notify UI that we are provisioning the environment
        await ws_manager.broadcast_to_session(session_id, {
            "type": "status",
            "content": "Provisioning isolated environment..."
        })

        # 1. Spawn the isolated worker environment
        container_info = await docker_service.spawn_worker(session_id)
        
        await ws_manager.broadcast_to_session(session_id, {
            "type": "status",
            "content": "Environment provisioned. Starting agent loop..."
        })

        # 2. Simulate the Anthropic message loop / Computer Use Agent
        # In a complete implementation, this is where we instantiate the AsyncAnthropic
        # client and pass the target container's IP/ports to the computer tool.
        
        # --- MOCK AGENT LOOP FOR DEMONSTRATION ---
        logger.info(f"Starting agent loop for session {session_id}")
        
        # Step 1: Agent Thinking
        await asyncio.sleep(1) # Simulate API latency
        await ws_manager.broadcast_to_session(session_id, {
            "type": "thought",
            "content": f"I understand you want me to: '{prompt}'. Let me open the browser."
        })

        # Step 2: Tool Use Execution (Targeting the spawned container)
        await asyncio.sleep(1.5)
        await ws_manager.broadcast_to_session(session_id, {
            "type": "tool_use",
            "tool_name": "bash",
            "input": {"command": "DISPLAY=:1 firefox &"}
        })

        # Step 3: Screenshot Result
        await asyncio.sleep(2)
        # We would use the computer_tool to capture the specific container's Xvfb screen
        mock_base64_screenshot = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=" 
        await ws_manager.broadcast_to_session(session_id, {
            "type": "tool_result",
            "tool_name": "computer",
            "output": "Action executed.",
            "screenshot": mock_base64_screenshot
        })

        # Step 4: Final Output
        await asyncio.sleep(1)
        await ws_manager.broadcast_to_session(session_id, {
            "type": "final_answer",
            "content": "I have successfully completed the task in the isolated environment."
        })
        # --- END MOCK LOOP ---

    except Exception as e:
        logger.error(f"Error in agent loop for session {session_id}: {str(e)}")
        logger.error(traceback.format_exc())
        await ws_manager.broadcast_to_session(session_id, {
            "type": "error",
            "content": f"An error occurred during execution: {str(e)}"
        })

    finally:
        # 3. Teardown Worker: Guaranteed cleanup
        if container_info and "container_id" in container_info:
            await ws_manager.broadcast_to_session(session_id, {
                "type": "status",
                "content": "Tearing down isolated environment..."
            })
            await docker_service.teardown_worker(container_info["container_id"])
            await ws_manager.broadcast_to_session(session_id, {
                "type": "status",
                "content": "Session closed."
            })
        logger.info(f"Task for session {session_id} completely finished and cleaned up.")
