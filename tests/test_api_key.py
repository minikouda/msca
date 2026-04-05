import asyncio
from anthropic import AsyncAnthropic
import os
from dotenv import load_dotenv

async def test_key():
    load_dotenv()
    api_key = os.getenv("ANTHROPIC_API_KEY")
    print(f"Testing key length: {len(api_key)}")
    print(f"Masked key: {api_key[:10]}...{api_key[-5:]}")
    
    client = AsyncAnthropic(api_key=api_key)
    try:
        # Simple non-computer call to verify key
        message = await client.messages.create(
            model="claude-3-5-sonnet-20241022",
            max_tokens=10,
            messages=[{"role": "user", "content": "hi"}]
        )
        print("Success! Key is valid.")
    except Exception as e:
        print(f"API Call Failed: {e}")

if __name__ == "__main__":
    asyncio.run(test_key())
