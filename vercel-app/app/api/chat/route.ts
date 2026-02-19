import { parseIntent } from "@/lib/chat/intent";
import { executeTool } from "@/lib/chat/prediction-api";
import { formatToolResult, notFoundMessage } from "@/lib/chat/format";
import { callLLM, isKoreanQuality, cleanResponse, type ChatMessage } from "@/lib/chat/llm";
import { oceanAgent } from "@/lib/chat/agent";
import { HumanMessage, AIMessage, type BaseMessage } from "@langchain/core/messages";

export const maxDuration = 120;

// SSE 헬퍼: 텍스트를 UI message stream 형식으로 전송
function createSSEResponse(text: string, isError = false): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      const id = isError ? `msg_err_${Date.now()}` : `msg_${Date.now()}`;
      controller.enqueue(encoder.encode(`data: {"type":"start"}\n\n`));
      controller.enqueue(encoder.encode(`data: {"type":"start-step"}\n\n`));
      controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-start", id })}\n\n`));
      for (let i = 0; i < text.length; i += 5) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-delta", id, delta: text.slice(i, i + 5) })}\n\n`));
      }
      controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-end", id })}\n\n`));
      controller.enqueue(encoder.encode(`data: {"type":"finish-step"}\n\n`));
      controller.enqueue(encoder.encode(`data: {"type":"finish"}\n\n`));
      controller.enqueue(encoder.encode(`data: [DONE]\n\n`));
      controller.close();
    },
  });
  return new Response(stream, {
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", Connection: "keep-alive" },
  });
}

// LangGraph Agent 스트리밍 SSE 응답
function createAgentSSEResponse(history: ChatMessage[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    async start(controller) {
      const id = `msg_${Date.now()}`;
      controller.enqueue(encoder.encode(`data: {"type":"start"}\n\n`));
      controller.enqueue(encoder.encode(`data: {"type":"start-step"}\n\n`));
      controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-start", id })}\n\n`));

      try {
        const inputMessages: BaseMessage[] = history.map(m => {
          if (m.role === "assistant") return new AIMessage(m.content);
          return new HumanMessage(m.content);
        });

        const agentStream = await oceanAgent.stream(
          { messages: inputMessages },
          { recursionLimit: 8 },
        );

        let lastContent = "";
        for await (const chunk of agentStream) {
          // agent 노드의 최종 메시지만 추출
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          const agentMessages = (chunk as any).agent?.messages;
          if (agentMessages && Array.isArray(agentMessages)) {
            for (const msg of agentMessages) {
              const content = typeof msg.content === "string" ? msg.content : "";
              if (content && content !== lastContent) {
                const cleaned = cleanResponse(content);
                if (cleaned) {
                  for (let i = 0; i < cleaned.length; i += 5) {
                    controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-delta", id, delta: cleaned.slice(i, i + 5) })}\n\n`));
                  }
                  lastContent = content;
                }
              }
            }
          }
        }

        // Agent가 아무 내용도 생성하지 못한 경우 기본 메시지
        if (!lastContent) {
          const fallback = "안녕하세요, 바다봇입니다! 해양 관측 데이터에 대해 질문해 주세요.\n\n예를 들어 이렇게 물어보실 수 있어요:\n• \"외연도 파고 알려줘\"\n• \"인천 조위 예측해줘\"\n• \"부산 현재 파도 어때?\"\n• \"관측소 목록 보여줘\"";
          for (let i = 0; i < fallback.length; i += 5) {
            controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-delta", id, delta: fallback.slice(i, i + 5) })}\n\n`));
          }
        }
      } catch (err) {
        const errMsg = `죄송합니다, AI 에이전트 처리 중 문제가 발생했습니다: ${err instanceof Error ? err.message : "알 수 없는 오류"}`;
        controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-delta", id, delta: errMsg })}\n\n`));
      }

      controller.enqueue(encoder.encode(`data: ${JSON.stringify({ type: "text-end", id })}\n\n`));
      controller.enqueue(encoder.encode(`data: {"type":"finish-step"}\n\n`));
      controller.enqueue(encoder.encode(`data: {"type":"finish"}\n\n`));
      controller.enqueue(encoder.encode(`data: [DONE]\n\n`));
      controller.close();
    },
  });

  return new Response(stream, {
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", Connection: "keep-alive" },
  });
}

export async function POST(req: Request) {
  const body = await req.json();
  const history: ChatMessage[] = (body.messages ?? []).map(
    (msg: { role: string; content?: string; parts?: { type: string; text?: string }[] }) => {
      if (msg.content) return { role: msg.role, content: msg.content };
      const text = msg.parts?.filter((p: { type: string }) => p.type === "text").map((p: { text?: string }) => p.text ?? "").join("") ?? "";
      return { role: msg.role, content: text };
    }
  );

  const userQuestion = history[history.length - 1]?.content ?? "";

  try {
    const intent = parseIntent(userQuestion);

    // ── not_found: 미등록 관측소 ──
    if (intent.action === "not_found") {
      return createSSEResponse(notFoundMessage(intent.userQuery ?? ""));
    }

    // ── Fast Path: 의도 파악 성공 → 도구 호출 + LLM 다듬기 ──
    if (intent.action !== "unknown") {
      const toolMap: Record<string, { tool: string; args: Record<string, unknown> }> = {
        wave_data: { tool: "getWaveData", args: { station: intent.stationId, hours: intent.hours ?? 24 } },
        tide_data: { tool: "getTideData", args: { station: intent.stationId, days: 1 } },
        wave_predict: { tool: "predictWave", args: { station: intent.stationId } },
        tide_predict: { tool: "predictTide", args: { station: intent.stationId } },
        stations: { tool: "getStations", args: {} },
        wave_statistics: { tool: "getWaveStatistics", args: { station: intent.stationId } },
        system_health: { tool: "getSystemHealth", args: {} },
        wave_data_range: { tool: "getWaveDataRange", args: { station: intent.stationId, start: intent.startDate ?? "", end: intent.endDate ?? "" } },
        tide_data_range: { tool: "getTideDataRange", args: { station: intent.stationId, start: intent.startDate ?? "", end: intent.endDate ?? "" } },
        tide_compare: { tool: "compareTidePredictions", args: { station: intent.stationId, start_date: (intent.startDate ?? "").replace(/-/g, ""), days: intent.days ?? 5 } },
        tide_retro: { tool: "getTideRetroPrediction", args: { station: intent.stationId, start: intent.startDate ?? "", end: intent.endDate ?? "" } },
      };

      const { tool, args } = toolMap[intent.action];
      const rawData = await executeTool(tool, args);
      const formatted = formatToolResult(tool, args, rawData);

      // LangChain ChatOllama로 자연어 다듬기
      let finalText = formatted;
      try {
        const result = await callLLM([
          { role: "system", content: `당신은 바다봇입니다. 한국어로만 답변하세요.
아래 해양 데이터를 자연스러운 대화체로 다시 말해주세요.
수치(파고, 조위, 시각 등)를 반드시 포함하되, 친근한 어투로 자연스럽게 전달하세요.
원래 내용의 수치와 조언을 빠뜨리지 마세요. 4~6문장 정도가 적당합니다.` },
          { role: "user", content: `사용자 질문: "${userQuestion}"\n\n데이터:\n${formatted.length > 1500 ? formatted.slice(0, 1500) + "\n...(이하 생략)" : formatted}\n\n위 내용을 자연스러운 한국어 대화체로 다시 말해주세요.` },
        ]);
        const cleaned = cleanResponse(result);
        if (isKoreanQuality(cleaned) && cleaned.length >= 30) finalText = cleaned;
      } catch {
        // LLM 실패 시 포맷된 텍스트 그대로 사용
      }

      return createSSEResponse(finalText);
    }

    // ── Agent Path: 의도 불분명 → LangGraph ReAct Agent ──
    return createAgentSSEResponse(history);
  } catch (err) {
    const message = err instanceof Error ? err.message : "알 수 없는 오류가 발생했습니다";
    return createSSEResponse(`죄송합니다, 처리 중 문제가 발생했습니다: ${message}`, true);
  }
}
