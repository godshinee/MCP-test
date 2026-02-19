import { ChatOllama } from "@langchain/ollama";
import { HumanMessage, AIMessage, SystemMessage } from "@langchain/core/messages";
import type { BaseMessage } from "@langchain/core/messages";

const OLLAMA_URL = process.env.OLLAMA_BASE_URL ?? "http://127.0.0.1:11434";
const OLLAMA_MODEL = process.env.OLLAMA_MODEL ?? "badabot";

export const llm = new ChatOllama({
  baseUrl: OLLAMA_URL,
  model: OLLAMA_MODEL,
  temperature: 0.3,
  numPredict: 512,
});

export type ChatMessage = { role: string; content: string };

export function toLangChainMessages(messages: ChatMessage[]): BaseMessage[] {
  return messages.map(m => {
    if (m.role === "system") return new SystemMessage(m.content);
    if (m.role === "assistant") return new AIMessage(m.content);
    return new HumanMessage(m.content);
  });
}

export async function callLLM(messages: ChatMessage[]): Promise<string> {
  const lcMessages = toLangChainMessages(messages);
  const response = await llm.invoke(lcMessages);
  return typeof response.content === "string" ? response.content : "";
}

export function isKoreanQuality(text: string): boolean {
  if (!text || text.length < 15) return false;
  const kr = (text.match(/[\uAC00-\uD7AF]/g) || []).length;
  const cn = (text.match(/[\u4E00-\u9FFF]/g) || []).length;
  return kr > cn && kr > 5;
}

export function cleanResponse(text: string): string {
  return text
    .replace(/<\|im_start\|>[\s\S]*/g, "")
    .replace(/<\|im_end\|>/g, "")
    .replace(/<\/?[a-z_]+>/gi, "")
    .trim();
}
