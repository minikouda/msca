import asyncio
import shlex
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
        self.xdotool = "xdotool"

    @property
    def client(self):
        return docker_service.client

    async def _exec(self, container, command: str):
        """Run a shell command as the 'computeruse' user who owns the display."""
        result = await asyncio.to_thread(
            container.exec_run,
            ["bash", "-c", command],
            user="computeruse",
            environment={"DISPLAY": f":{self.display_num}", "HOME": "/home/computeruse"},
        )
        return result.exit_code, result.output

    async def shell(self, command: str, take_screenshot: bool = True) -> ToolResult:
        container = await asyncio.to_thread(self.client.containers.get, self.container_id)
        exit_code, output = await self._exec(container, command)

        output_str = output.decode() if output else ""
        error_str = output_str if exit_code != 0 else ""

        base64_image = None
        if take_screenshot:
            await asyncio.sleep(1.0)  # let the UI settle before screenshotting
            screenshot_result = await self.screenshot()
            base64_image = screenshot_result.base64_image

        return ToolResult(output=output_str, error=error_str, base64_image=base64_image)

    async def screenshot(self) -> ToolResult:
        path = f"/tmp/screenshot_{uuid4().hex}.png"
        container = await asyncio.to_thread(self.client.containers.get, self.container_id)

        # Take screenshot then base64-encode it inside the container
        exit_code, output = await self._exec(container, f"scrot {path} && base64 -w 0 {path} && rm {path}")

        if exit_code == 0 and output:
            return ToolResult(base64_image=output.decode().strip())
        else:
            raise ToolError(f"Screenshot failed: {output.decode() if output else 'no output'}")

    async def __call__(self, action: str, **kwargs):
        if action == "screenshot":
            return await self.screenshot()

        if action == "mouse_move":
            coord = kwargs.get("coordinate")
            if not coord: raise ToolError("coordinate required")
            x, y = coord
            return await self.shell(f"{self.xdotool} mousemove --sync {x} {y}")

        if action in ("left_click", "right_click", "double_click", "middle_click"):
            button_map = {
                "left_click":   "1",
                "middle_click": "2",
                "right_click":  "3",
                "double_click": "--repeat 2 --delay 80 1",
            }
            coord = kwargs.get("coordinate")
            if coord:
                x, y = coord
                # Atomic move-then-click in one exec to avoid race conditions
                return await self.shell(
                    f"{self.xdotool} mousemove --sync {x} {y} && {self.xdotool} click {button_map[action]}"
                )
            return await self.shell(f"{self.xdotool} click {button_map[action]}")

        if action == "left_click_drag":
            start = kwargs.get("start_coordinate") or kwargs.get("coordinate")
            end = kwargs.get("end_coordinate")
            if not start or not end: raise ToolError("start_coordinate and end_coordinate required")
            sx, sy = start
            ex, ey = end
            return await self.shell(
                f"{self.xdotool} mousemove --sync {sx} {sy} && "
                f"{self.xdotool} mousedown 1 && "
                f"{self.xdotool} mousemove --sync {ex} {ey} && "
                f"{self.xdotool} mouseup 1"
            )

        if action == "scroll":
            coord = kwargs.get("coordinate")
            direction = kwargs.get("direction", "down")
            amount = int(kwargs.get("amount", 3))
            button = "4" if direction == "up" else "5"  # X11 scroll buttons
            if coord:
                x, y = coord
                move = f"{self.xdotool} mousemove --sync {x} {y} && "
            else:
                move = ""
            clicks = " && ".join([f"{self.xdotool} click {button}"] * amount)
            return await self.shell(f"{move}{clicks}")

        if action == "type":
            text = kwargs.get("text")
            if not text: raise ToolError("text required")
            return await self.shell(f"{self.xdotool} type --clearmodifiers --delay 12 -- {shlex.quote(text)}")

        if action == "key":
            text = kwargs.get("text")
            if not text: raise ToolError("text (key) required")
            return await self.shell(f"{self.xdotool} key --clearmodifiers -- {text}")

        raise ToolError(f"Unsupported action: {action}")

    def to_params(self):
        # Format for Anthropic Tool Use
        return {
            "name": "computer",
            "type": "computer_20250124",
            "display_width_px": self.width,
            "display_height_px": self.height,
            "display_number": self.display_num,
        }
