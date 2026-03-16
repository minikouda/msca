import asyncio
import base64
import docker
import shlex
from typing import Literal, TypedDict, cast, Optional
from uuid import uuid4

# Reuse some concepts but rewrite to target Docker
class ToolResult:
    def __init__(self, output: str = "", error: str = "", base64_image: str | None = None):
        self.output = output
        self.error = error
        self.base64_image = base64_image

    def replace(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)
        return self

class ToolError(Exception):
    pass

from project_root.services.docker_service import docker_service

class ComputerTool:
    def __init__(self, container_id: str, width: int, height: int, display_num: int):
        self.container_id = container_id
        self.width = width
        self.height = height
        self.display_num = display_num
        self._display_prefix = f"DISPLAY=:{self.display_num} "
        self.xdotool = f"{self._display_prefix}xdotool"

    @property
    def client(self):
        return docker_service.client

    async def shell(self, command: str, take_screenshot: bool = True) -> ToolResult:
        container = await asyncio.to_thread(self.client.containers.get, self.container_id)
        
        # Execute command in the container
        # We use 'bash -c' to handle environment variables like DISPLAY
        exec_command = f"bash -c {shlex.quote(command)}"
        exit_code, output = await asyncio.to_thread(container.exec_run, exec_command)
        
        output_str = output.decode()
        error_str = ""
        if exit_code != 0:
            error_str = output_str # simplified

        base64_image = None
        if take_screenshot:
            await asyncio.sleep(1.0) # Settle time
            screenshot_result = await self.screenshot()
            base64_image = screenshot_result.base64_image

        return ToolResult(output=output_str, error=error_str, base64_image=base64_image)

    async def screenshot(self) -> ToolResult:
        # We'll take a screenshot inside the container and get it back
        # Using scrot for simplicity if available, or gnome-screenshot
        path = f"/tmp/screenshot_{uuid4().hex}.png"
        screenshot_cmd = f"{self._display_prefix}scrot {path}"
        
        container = await asyncio.to_thread(self.client.containers.get, self.container_id)
        await asyncio.to_thread(container.exec_run, f"bash -c {shlex.quote(screenshot_cmd)}")
        
        # Now we need to get the file content. 
        # A simple way is to 'cat' it and capture stdout, but binary might be tricky.
        # Better: use container.get_archive or just 'base64' it inside.
        cat_cmd = f"base64 -w 0 {path}"
        exit_code, output = await asyncio.to_thread(container.exec_run, f"bash -c {shlex.quote(cat_cmd)}")
        
        if exit_code == 0:
            b64_data = output.decode().strip()
            # Cleanup
            await asyncio.to_thread(container.exec_run, f"rm {path}")
            return ToolResult(base64_image=b64_data)
        else:
            raise ToolError(f"Failed to take screenshot: {output.decode()}")

    async def __call__(self, action: str, **kwargs):
        # Implementation of action -> xdotool commands
        # This is a simplified version of the demo's computer tool
        if action == "screenshot":
            return await self.screenshot()
        
        if action == "mouse_move":
            coord = kwargs.get("coordinate")
            if not coord: raise ToolError("coordinate required")
            x, y = coord
            return await self.shell(f"{self.xdotool} mousemove --sync {x} {y}")
            
        if action in ("left_click", "right_click", "double_click"):
            click_map = {"left_click": "1", "right_click": "3", "double_click": "--repeat 2 --delay 10 1"}
            return await self.shell(f"{self.xdotool} click {click_map[action]}")

        if action == "type":
            text = kwargs.get("text")
            if not text: raise ToolError("text required")
            return await self.shell(f"{self.xdotool} type --delay 12 -- {shlex.quote(text)}")

        if action == "key":
            text = kwargs.get("text")
            if not text: raise ToolError("text (key) required")
            return await self.shell(f"{self.xdotool} key -- {text}")

        raise ToolError(f"Unsupported action: {action}")

    def to_params(self):
        # Format for Anthropic Tool Use
        return {
            "name": "computer",
            "type": "computer_20241022",
            "display_width_px": self.width,
            "display_height_px": self.height,
            "display_number": self.display_num,
        }
