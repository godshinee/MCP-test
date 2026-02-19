"""chat client 1회 테스트용 래퍼"""
import os
import sys
import asyncio

# API keys should be set as environment variables before running
# os.environ["ANTHROPIC_API_KEY"] = "your-key-here"
# os.environ["KMA_API_KEY"] = "your-key-here"

from mcp_client_chat import MCPChatClient

async def main():
    client = MCPChatClient()
    try:
        await client.connect("mcp_server.py")
        response = await client.chat("외연도 파고 예측해줘")
        print(f"\n{response}")
    finally:
        await client.cleanup()

if __name__ == "__main__":
    asyncio.run(main())
