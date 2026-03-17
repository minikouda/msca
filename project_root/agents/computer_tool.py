"""
ComputerTool that mirrors the legacy ComputerTool20250124 but executes commands
inside a Docker worker container via docker exec instead of running locally.
"""
import asyncio
import base64
import shlex
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from project_root.services.docker_service import docker_service

# ── Types ─────────────────────────────────────────────────────────────────────

ScrollDirection = Literal["up", "down", "left", "right"]

CLICK_BUTTONS = {
    "left_click":   "1",
    "right_click":  "3",
    "middle_click": "2",
    "double_click": "--repeat 2 --delay 80 1",
    "triple_click": "--repeat 3 --delay 80 1",
}

TYPING_DELAY_MS  = 12
TYPING_GROUP_SIZE = 50

# ── Result / Error types (mirror legacy base.py) ──────────────────────────────

class ToolResult:
    def __init__(self, output: str = "", error: str = "", base64_image: str | None = None):
        self.output = output
        self.error  = error
        self.base64_image = base64_image

    def replace(self, **kwargs) -> "ToolResult":
        for k, v in kwargs.items():
            setattr(self, k, v)
        return self


class ToolError(Exception):
    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


# ── ComputerTool ──────────────────────────────────────────────────────────────

class ComputerTool:
    """
    Mirrors ComputerTool20250124 from the legacy demo.
    Commands are forwarded to the worker container via docker exec.
    """

    name = "computer"
    api_type = "computer_20250124"

    # Screenshot delay lets the UI settle (same as legacy _screenshot_delay = 2.0)
    _screenshot_delay = 2.0
    _scaling_enabled  = True

    # Maximum resolution targets (same as legacy MAX_SCALING_TARGETS)
    _MAX_SCALING_TARGETS = {
        "XGA":   {"width": 1024, "height": 768},
        "WXGA":  {"width": 1280, "height": 800},
        "FWXGA": {"width": 1366, "height": 768},
    }

    def __init__(self, container_id: str, width: int, height: int, display_num: int):
        self.container_id = container_id
        self.width        = width
        self.height       = height
        self.display_num  = display_num

    # ── Low-level exec ────────────────────────────────────────────────────────

    @property
    def _client(self):
        return docker_service.client

    @property
    def _xdotool(self) -> str:
        return "xdotool"

    async def _exec(self, command: str) -> tuple[int, str, str]:
        """Run a shell command inside the worker container as the 'computeruse' user."""
        container = await asyncio.to_thread(self._client.containers.get, self.container_id)
        result = await asyncio.to_thread(
            container.exec_run,
            ["bash", "-c", command],
            user="computeruse",
            environment={
                "DISPLAY": f":{self.display_num}",
                "HOME":    "/home/computeruse",
            },
        )
        output = result.output.decode() if result.output else ""
        exit_code = result.exit_code or 0
        # docker exec_run merges stdout/stderr; treat non-zero as stderr
        stdout = output if exit_code == 0 else ""
        stderr = output if exit_code != 0 else ""
        return exit_code, stdout, stderr

    # ── shell() mirrors legacy shell() ───────────────────────────────────────

    async def shell(self, command: str, take_screenshot: bool = True) -> ToolResult:
        _, stdout, stderr = await self._exec(command)
        base64_image = None
        if take_screenshot:
            await asyncio.sleep(self._screenshot_delay)
            base64_image = (await self.screenshot()).base64_image
        return ToolResult(output=stdout, error=stderr, base64_image=base64_image)

    # ── screenshot() mirrors legacy screenshot() ──────────────────────────────

    async def screenshot(self) -> ToolResult:
        path = f"/tmp/screenshot_{uuid4().hex}.png"
        # Try gnome-screenshot first (matches legacy preference), fall back to scrot
        cmd = (
            f"gnome-screenshot -f {path} -p 2>/dev/null || scrot -p {path}"
        )
        exit_code, _, stderr = await self._exec(cmd)

        if exit_code != 0:
            raise ToolError(f"Screenshot failed: {stderr}")

        # Scale down if scaling is enabled (mirrors legacy convert step)
        if self._scaling_enabled:
            sx, sy = self._scale_coordinates("computer", self.width, self.height)
            await self._exec(f"convert {path} -resize {sx}x{sy}! {path}")

        # Read the file and base64-encode it inside the container
        _, b64_output, _ = await self._exec(f"base64 -w 0 {path} && rm {path}")
        if not b64_output.strip():
            raise ToolError("Screenshot produced empty output")

        return ToolResult(base64_image=b64_output.strip())

    # ── Coordinate scaling (mirrors legacy scale_coordinates) ─────────────────

    def _scale_coordinates(self, source: str, x: int, y: int) -> tuple[int, int]:
        if not self._scaling_enabled:
            return x, y
        ratio = self.width / self.height
        target = None
        for dim in self._MAX_SCALING_TARGETS.values():
            if abs(dim["width"] / dim["height"] - ratio) < 0.02:
                if dim["width"] < self.width:
                    target = dim
                break
        if target is None:
            return x, y
        x_factor = target["width"]  / self.width
        y_factor = target["height"] / self.height
        if source == "api":
            return round(x / x_factor), round(y / y_factor)
        return round(x * x_factor), round(y * y_factor)

    def _validate_coords(self, coordinate) -> tuple[int, int]:
        if not isinstance(coordinate, (list, tuple)) or len(coordinate) != 2:
            raise ToolError(f"{coordinate} must be a list of length 2")
        if not all(isinstance(i, int) and i >= 0 for i in coordinate):
            raise ToolError(f"{coordinate} must contain non-negative ints")
        return self._scale_coordinates("api", int(coordinate[0]), int(coordinate[1]))

    # ── __call__ mirrors ComputerTool20250124.__call__ ────────────────────────

    async def __call__(self, *, action: str, **kwargs) -> ToolResult:
        text             = kwargs.get("text")
        coordinate       = kwargs.get("coordinate")
        start_coordinate = kwargs.get("start_coordinate")
        scroll_direction = kwargs.get("scroll_direction")
        scroll_amount    = kwargs.get("scroll_amount")
        duration         = kwargs.get("duration")
        key              = kwargs.get("key")

        # ── screenshot ──────────────────────────────────────────────────────
        if action == "screenshot":
            return await self.screenshot()

        # ── cursor_position ─────────────────────────────────────────────────
        if action == "cursor_position":
            result = await self.shell(f"{self._xdotool} getmouselocation --shell", take_screenshot=False)
            out = result.output or ""
            x = int(out.split("X=")[1].split("\n")[0])
            y = int(out.split("Y=")[1].split("\n")[0])
            sx, sy = self._scale_coordinates("computer", x, y)
            return result.replace(output=f"X={sx},Y={sy}")

        # ── mouse_move ──────────────────────────────────────────────────────
        if action == "mouse_move":
            if coordinate is None:
                raise ToolError("coordinate is required for mouse_move")
            x, y = self._validate_coords(coordinate)
            return await self.shell(f"{self._xdotool} mousemove --sync {x} {y}")

        # ── left_click_drag ─────────────────────────────────────────────────
        if action == "left_click_drag":
            if start_coordinate is None:
                raise ToolError("start_coordinate is required for left_click_drag")
            if coordinate is None:
                raise ToolError("coordinate is required for left_click_drag")
            sx, sy = self._validate_coords(start_coordinate)
            ex, ey = self._validate_coords(coordinate)
            return await self.shell(
                f"{self._xdotool} mousemove --sync {sx} {sy} mousedown 1 "
                f"mousemove --sync {ex} {ey} mouseup 1"
            )

        # ── left_mouse_down / left_mouse_up ─────────────────────────────────
        if action in ("left_mouse_down", "left_mouse_up"):
            op = "mousedown" if action == "left_mouse_down" else "mouseup"
            return await self.shell(f"{self._xdotool} {op} 1")

        # ── clicks (move first if coordinate given, single xdotool invocation) ─
        if action in ("left_click", "right_click", "double_click", "triple_click", "middle_click"):
            move_part = ""
            if coordinate is not None:
                x, y = self._validate_coords(coordinate)
                move_part = f"mousemove --sync {x} {y} "
            key_part_down = f"keydown {key} " if key else ""
            key_part_up   = f" keyup {key}"   if key else ""
            return await self.shell(
                f"{self._xdotool} {move_part}{key_part_down}click {CLICK_BUTTONS[action]}{key_part_up}"
            )

        # ── scroll ──────────────────────────────────────────────────────────
        if action == "scroll":
            if scroll_direction not in ("up", "down", "left", "right"):
                raise ToolError(f"scroll_direction must be up/down/left/right, got {scroll_direction!r}")
            if not isinstance(scroll_amount, int) or scroll_amount < 0:
                raise ToolError("scroll_amount must be a non-negative int")
            button = {"up": 4, "down": 5, "left": 6, "right": 7}[scroll_direction]
            move_part = ""
            if coordinate is not None:
                x, y = self._validate_coords(coordinate)
                move_part = f"mousemove --sync {x} {y} "
            key_down = f"keydown {text} " if text else ""
            key_up   = f" keyup {text}"   if text else ""
            return await self.shell(
                f"{self._xdotool} {move_part}{key_down}click --repeat {scroll_amount} {button}{key_up}"
            )

        # ── key ─────────────────────────────────────────────────────────────
        if action == "key":
            if text is None:
                raise ToolError("text is required for key")
            return await self.shell(f"{self._xdotool} key --clearmodifiers -- {text}")

        # ── type (chunked, mirrors legacy) ───────────────────────────────────
        if action == "type":
            if text is None:
                raise ToolError("text is required for type")
            chunks = [text[i:i+TYPING_GROUP_SIZE] for i in range(0, len(text), TYPING_GROUP_SIZE)]
            results = []
            for chunk in chunks:
                r = await self.shell(
                    f"{self._xdotool} type --clearmodifiers --delay {TYPING_DELAY_MS} -- {shlex.quote(chunk)}",
                    take_screenshot=False,
                )
                results.append(r)
            screenshot = (await self.screenshot()).base64_image
            return ToolResult(
                output="".join(r.output for r in results),
                error="".join(r.error for r in results),
                base64_image=screenshot,
            )

        # ── hold_key ─────────────────────────────────────────────────────────
        if action == "hold_key":
            if text is None or duration is None:
                raise ToolError("text and duration are required for hold_key")
            esc = shlex.quote(text)
            return await self.shell(
                f"{self._xdotool} keydown {esc} sleep {duration} keyup {esc}"
            )

        # ── wait ─────────────────────────────────────────────────────────────
        if action == "wait":
            if duration is None:
                raise ToolError("duration is required for wait")
            await asyncio.sleep(float(duration))
            return await self.screenshot()

        raise ToolError(f"Unsupported action: {action}")

    # ── to_params (for Anthropic API) ────────────────────────────────────────

    def to_params(self) -> dict:
        # Report scaled dimensions to the API (same as legacy options property)
        w, h = self._scale_coordinates("computer", self.width, self.height)
        return {
            "name":               self.name,
            "type":               self.api_type,
            "display_width_px":   w,
            "display_height_px":  h,
            "display_number":     self.display_num,
        }
