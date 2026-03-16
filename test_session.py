import asyncio
import httpx
import websockets
import json
import sys

async def run_test():
    base_url = "http://localhost:8000/api/v1"
    ws_url = "ws://localhost:8000/api/v1/ws"

    # 1. Create a session
    print("--- Step 1: Creating Session ---")
    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(
                f"{base_url}/sessions",
                json={"prompt": "Open the terminal and type 'hello world'"}
            )
            response.raise_for_status()
            session_data = response.json()
            session_id = session_data["id"]
            print(f"Session Created! ID: {session_id}")
        except Exception as e:
            print(f"Failed to create session: {e}")
            return

    # 2. Connect to WebSocket
    print(f"\n--- Step 2: Connecting to WebSocket for {session_id} ---")
    uri = f"{ws_url}/{session_id}"
    try:
        async with websockets.connect(uri) as websocket:
            print("Connected! Waiting for agent events...\n")
            while True:
                message = await websocket.recv()
                data = json.loads(message)
                
                msg_type = data.get("type")
                if msg_type == "thought":
                    print(f"[THOUGHT]: {data['content']}")
                elif msg_type == "tool_use":
                    print(f"[ACTION]: Executing {data['action']}")
                elif msg_type == "screenshot":
                    print(f"[SCREENSHOT]: Received base64 image (length: {len(data['data'])})")
                elif msg_type == "status":
                    print(f"[STATUS]: {data['content']}")
                    if data["content"] == "completed":
                        break
                elif msg_type == "error":
                    print(f"[ERROR]: {data['content']}")
                    break
    except Exception as e:
        print(f"WebSocket error: {e}")

if __name__ == "__main__":
    try:
        asyncio.run(run_test())
    except KeyboardInterrupt:
        print("\nTest stopped by user.")
