import asyncio
import httpx
import websockets
import json
import sys

async def monitor_session(name, prompt):
    base_url = "http://localhost:8000/api/v1"
    ws_url = "ws://localhost:8000/api/v1/ws"

    print(f"[{name}] Starting session with prompt: {prompt}")
    
    # 1. Create a session
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{base_url}/sessions",
            json={"prompt": prompt}
        )
        session_id = response.json()["id"]
        print(f"[{name}] Session Created! ID: {session_id}")

    # 2. Connect to WebSocket
    uri = f"{ws_url}/{session_id}"
    try:
        async with websockets.connect(uri) as websocket:
            print(f"[{name}] WebSocket Connected.")
            while True:
                message = await websocket.recv()
                data = json.loads(message)
                
                msg_type = data.get("type")
                if msg_type == "thought":
                    print(f"[{name}] THOUGHT: {data['content'][:50]}...")
                elif msg_type == "tool_use":
                    print(f"[{name}] ACTION: {data['action']}")
                elif msg_type == "status":
                    print(f"[{name}] STATUS: {data['content']}")
                    if data["content"] == "completed":
                        break
                elif msg_type == "error":
                    print(f"[{name}] ERROR: {data['content']}")
                    break
    except Exception as e:
        print(f"[{name}] WebSocket error: {e}")

async def main():
    # LAUNCH BOTH AT THE EXACT SAME TIME
    task1 = monitor_session("USER A - DUBAI", "Search the weather in Dubai and tell me the temperature.")
    task2 = monitor_session("USER B - TOKYO", "Search the weather in Tokyo and tell me the temperature.")
    
    print("--- LAUNCHING PARALLEL SESSIONS ---")
    await asyncio.gather(task1, task2)
    print("--- BOTH SESSIONS FINISHED ---")

if __name__ == "__main__":
    asyncio.run(main())
