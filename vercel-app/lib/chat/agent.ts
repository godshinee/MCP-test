import { createReactAgent } from "@langchain/langgraph/prebuilt";
import { llm } from "./llm";
import { oceanTools } from "./langchain-tools";
import { SYSTEM_PROMPT } from "./prompts";

export const oceanAgent = createReactAgent({
  llm,
  tools: oceanTools,
  prompt: SYSTEM_PROMPT,
});
