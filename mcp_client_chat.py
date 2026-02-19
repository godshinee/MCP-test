"""
MCP 대화형 클라이언트 - Claude API와 MCP 서버를 연동하는 챗봇

사용법:
  set ANTHROPIC_API_KEY=your_key
  python mcp_client_chat.py mcp_server.py
"""
import asyncio
import json
import os
import sys
from contextlib import AsyncExitStack
from typing import Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from anthropic import Anthropic


class MCPChatClient:
    def __init__(self):
        self.session: Optional[ClientSession] = None
        self.exit_stack = AsyncExitStack()
        self.anthropic = Anthropic()

    async def connect(self, server_script: str):
        """MCP 서버에 연결"""
        env = os.environ.copy()
        env["KMA_API_KEY"] = os.environ.get("KMA_API_KEY", "o9_I2fLXS3SfyNny12t0bA")

        server_params = StdioServerParameters(
            command="python",
            args=[server_script],
            env=env,
        )

        stdio_transport = await self.exit_stack.enter_async_context(
            stdio_client(server_params)
        )
        read_stream, write_stream = stdio_transport

        self.session = await self.exit_stack.enter_async_context(
            ClientSession(read_stream, write_stream)
        )
        await self.session.initialize()

        # 도구 목록 출력
        response = await self.session.list_tools()
        tool_names = [t.name for t in response.tools]
        print(f"\n서버 연결 완료! 사용 가능한 도구: {tool_names}")

    async def chat(self, user_message: str) -> str:
        """사용자 메시지를 Claude에 보내고, 필요시 MCP 도구를 호출"""
        messages = [{"role": "user", "content": user_message}]

        # MCP 도구 → Claude tools 형식으로 변환
        tools_response = await self.session.list_tools()
        available_tools = [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.inputSchema,
            }
            for tool in tools_response.tools
        ]

        # Claude API 호출
        response = self.anthropic.messages.create(
            model="claude-sonnet-4-5-20250929",
            max_tokens=4096,
            messages=messages,
            tools=available_tools,
        )

        # 응답 처리 (텍스트 + 도구 호출)
        final_text = []
        for content in response.content:
            if content.type == "text":
                final_text.append(content.text)

            elif content.type == "tool_use":
                tool_name = content.name
                tool_args = content.input
                print(f"  [도구 호출: {tool_name}({json.dumps(tool_args, ensure_ascii=False)})]")

                # MCP 서버에 도구 실행 요청
                result = await self.session.call_tool(tool_name, tool_args)
                tool_result_text = result.content[0].text

                # 도구 결과를 Claude에 다시 전달
                messages.append({"role": "assistant", "content": response.content})
                messages.append({
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": content.id,
                            "content": tool_result_text,
                        }
                    ],
                })

                # Claude의 최종 응답
                follow_up = self.anthropic.messages.create(
                    model="claude-sonnet-4-5-20250929",
                    max_tokens=4096,
                    messages=messages,
                    tools=available_tools,
                )
                final_text.append(follow_up.content[0].text)

        return "\n".join(final_text)

    async def chat_loop(self):
        """대화형 루프"""
        print("\nMCP 챗봇 시작! ('quit' 입력 시 종료)")
        print("예시: '외연도 파고 예측해줘', '관측소 목록 보여줘'\n")

        while True:
            try:
                query = input("질문: ").strip()
                if query.lower() in ("quit", "exit", "q"):
                    break
                if not query:
                    continue

                response = await self.chat(query)
                print(f"\n{response}\n")
            except KeyboardInterrupt:
                break
            except Exception as e:
                print(f"\n오류: {e}\n")

    async def cleanup(self):
        await self.exit_stack.aclose()


async def main():
    if len(sys.argv) < 2:
        print("사용법: python mcp_client_chat.py <서버스크립트.py>")
        print("예시:   python mcp_client_chat.py mcp_server.py")
        sys.exit(1)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("오류: ANTHROPIC_API_KEY 환경변수를 설정하세요.")
        print("  set ANTHROPIC_API_KEY=sk-ant-...")
        sys.exit(1)

    client = MCPChatClient()
    try:
        await client.connect(sys.argv[1])
        await client.chat_loop()
    finally:
        await client.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
