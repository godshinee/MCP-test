"""
MCP 클라이언트 (간단 버전) - LLM 없이 도구를 직접 호출하는 테스트용 클라이언트
"""
import asyncio
import json
import os
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    # 1) MCP 서버에 연결 (stdio 방식) - 환경변수를 서버 프로세스에 전달
    env = os.environ.copy()
    env["KMA_API_KEY"] = os.environ.get("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")

    server_params = StdioServerParameters(
        command="python",
        args=["mcp_server.py"],
        env=env,
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # 2) 사용 가능한 도구 목록 조회
            tools_response = await session.list_tools()
            print("=== 사용 가능한 도구 ===")
            for tool in tools_response.tools:
                print(f"  - {tool.name}: {tool.description[:60]}...")
            print()

            # 3) 도구 호출 예시: list_statiㅋons
            print("=== list_stations 호출 ===")
            result = await session.call_tool("list_stations", {})
            print(result.content[0].text[:500])
            print()

            # 4) 도구 호출 예시: predict_wave_realtime (LSTM-Transformer 멀티태스크)
            print("=== predict_wave_realtime 호출 (LSTM-Transformer 6h/12h/24h) ===")
            result = await session.call_tool("predict_wave_realtime", {
                "station_id": "22108"
            })
            data = json.loads(result.content[0].text)
            print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
