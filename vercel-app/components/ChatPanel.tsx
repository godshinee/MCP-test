"use client";

import { useChat } from "@ai-sdk/react";
import { useState, useRef, useEffect, useCallback, FormEvent } from "react";

const EXAMPLE_QUESTIONS = [
  "외연도 현재 파고가 어떻게 되나요?",
  "인천 조위 24시간 예측해줘",
  "관측소 목록을 보여줘",
  "외연도 파고 통계 알려줘",
  "시스템 상태 확인",
];

const STORAGE_KEY = "badabot-chat-messages";
const MAX_STORED = 100;

// ─── 모바일 감지 훅 ────────────────────────────────────────
function useIsMobile(breakpoint = 768): boolean {
  const [isMobile, setIsMobile] = useState(false);
  useEffect(() => {
    const check = () => setIsMobile(window.innerWidth < breakpoint);
    check();
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, [breakpoint]);
  return isMobile;
}

export default function ChatPanel() {
  const [isOpen, setIsOpen] = useState(false);
  const [input, setInput] = useState("");
  const [restored, setRestored] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const isMobile = useIsMobile();

  // ─── 드래그 상태 ──────────────────────────────────────────
  const [position, setPosition] = useState<{ x: number; y: number } | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const dragOffset = useRef({ x: 0, y: 0 });

  const { messages, sendMessage, status, setMessages } = useChat();
  const isLoading = status === "streaming" || status === "submitted";

  // ─── localStorage 복원 (마운트 시 1회) ────────────────────
  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) {
          setMessages(parsed);
        }
      }
    } catch { /* ignore */ }
    setRestored(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ─── localStorage 저장 (debounce 300ms) ──────────────────
  useEffect(() => {
    if (!restored) return;
    const timer = setTimeout(() => {
      try {
        if (messages.length === 0) {
          localStorage.removeItem(STORAGE_KEY);
          return;
        }
        const serializable = messages.slice(-MAX_STORED).map(msg => ({
          id: msg.id,
          role: msg.role,
          parts: msg.parts.filter(p => p.type === "text"),
        }));
        localStorage.setItem(STORAGE_KEY, JSON.stringify(serializable));
      } catch { /* storage full */ }
    }, 300);
    return () => clearTimeout(timer);
  }, [messages, restored]);

  // ─── 스크롤 & 포커스 ─────────────────────────────────────
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (isOpen) inputRef.current?.focus();
  }, [isOpen]);

  // ─── 응답 완료 후 입력창 자동 포커스 ────────────────────────
  useEffect(() => {
    if (isOpen && !isLoading && messages.length > 0) {
      inputRef.current?.focus();
    }
  }, [isOpen, isLoading, messages.length]);

  // ─── 드래그 핸들러 (데스크톱 전용) ────────────────────────
  const handleDragStart = useCallback((clientX: number, clientY: number) => {
    if (isMobile || !panelRef.current) return;
    const rect = panelRef.current.getBoundingClientRect();
    dragOffset.current = { x: clientX - rect.left, y: clientY - rect.top };
    setIsDragging(true);
  }, [isMobile]);

  useEffect(() => {
    if (!isDragging) return;

    const handleMove = (clientX: number, clientY: number) => {
      const pw = panelRef.current?.offsetWidth ?? 400;
      const ph = panelRef.current?.offsetHeight ?? 600;
      const x = Math.max(0, Math.min(clientX - dragOffset.current.x, window.innerWidth - pw));
      const y = Math.max(0, Math.min(clientY - dragOffset.current.y, window.innerHeight - ph));
      setPosition({ x, y });
    };

    const onMouseMove = (e: MouseEvent) => handleMove(e.clientX, e.clientY);
    const onTouchMove = (e: TouchEvent) => {
      e.preventDefault();
      handleMove(e.touches[0].clientX, e.touches[0].clientY);
    };
    const onEnd = () => setIsDragging(false);

    document.addEventListener("mousemove", onMouseMove);
    document.addEventListener("touchmove", onTouchMove, { passive: false });
    document.addEventListener("mouseup", onEnd);
    document.addEventListener("touchend", onEnd);

    return () => {
      document.removeEventListener("mousemove", onMouseMove);
      document.removeEventListener("touchmove", onTouchMove);
      document.removeEventListener("mouseup", onEnd);
      document.removeEventListener("touchend", onEnd);
    };
  }, [isDragging]);

  // ─── 핸들러 ───────────────────────────────────────────────
  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const text = input.trim();
    if (!text || isLoading) return;
    setInput("");
    sendMessage({ text });
    // 전송 후 입력창에 즉시 포커스 유지
    setTimeout(() => inputRef.current?.focus(), 0);
  };

  const handleExample = (q: string) => {
    setInput("");
    sendMessage({ text: q });
    // 예제 질문 클릭 후에도 입력창 포커스
    setTimeout(() => inputRef.current?.focus(), 0);
  };

  const handleReset = () => {
    setMessages([]);
    localStorage.removeItem(STORAGE_KEY);
  };

  // ─── 패널 스타일 ──────────────────────────────────────────
  const panelStyle = isMobile
    ? undefined // 모바일은 className으로 전체화면
    : position
    ? { left: `${position.x}px`, top: `${position.y}px`, width: "min(400px, calc(100vw - 2rem))", height: "min(600px, calc(100vh - 3rem))" }
    : { bottom: "1.5rem", right: "1.5rem", width: "min(400px, calc(100vw - 2rem))", height: "min(600px, calc(100vh - 3rem))" };

  const panelClassName = isMobile
    ? "fixed inset-0 z-50 flex flex-col bg-white"
    : `fixed z-50 flex flex-col ${position ? "" : ""} rounded-2xl border border-gray-200 bg-white shadow-2xl`;

  return (
    <>
      {/* Floating button */}
      {!isOpen && (
        <button
          onClick={() => setIsOpen(true)}
          className="fixed bottom-4 right-4 z-50 flex h-14 w-14 items-center justify-center rounded-full bg-blue-600 text-white shadow-lg transition-transform hover:scale-105 hover:bg-blue-700 active:scale-95 md:bottom-6 md:right-6"
          aria-label="채팅 열기"
        >
          <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
          </svg>
        </button>
      )}

      {/* Chat panel */}
      {isOpen && (
        <div
          ref={panelRef}
          className={panelClassName}
          style={panelStyle}
        >
          {/* Header (드래그 핸들) */}
          <div
            className={`flex items-center justify-between bg-blue-600 px-4 py-3 select-none ${isMobile ? "" : "rounded-t-2xl"}`}
            style={{ cursor: isMobile ? "default" : isDragging ? "grabbing" : "grab" }}
            onMouseDown={(e) => handleDragStart(e.clientX, e.clientY)}
            onTouchStart={(e) => handleDragStart(e.touches[0].clientX, e.touches[0].clientY)}
          >
            <div className="flex items-center gap-2">
              {/* 모바일: 뒤로가기, 데스크톱: 채팅 아이콘 */}
              {isMobile ? (
                <button onClick={() => setIsOpen(false)} className="p-1 text-white/90 hover:text-white" aria-label="닫기">
                  <svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="15 18 9 12 15 6" />
                  </svg>
                </button>
              ) : (
                <svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
                </svg>
              )}
              <span className="font-semibold text-white text-sm md:text-base">바다봇</span>
            </div>
            <div className="flex items-center gap-1">
              {messages.length > 0 && (
                <button
                  onClick={handleReset}
                  className="rounded-lg p-1.5 text-white/80 hover:bg-white/20 hover:text-white"
                  aria-label="채팅 초기화"
                  title="대화 초기화"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="1 4 1 10 7 10" />
                    <path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10" />
                  </svg>
                </button>
              )}
              {!isMobile && (
                <button
                  onClick={() => setIsOpen(false)}
                  className="rounded-lg p-1.5 text-white/80 hover:bg-white/20 hover:text-white"
                  aria-label="채팅 닫기"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <line x1="18" y1="6" x2="6" y2="18" />
                    <line x1="6" y1="6" x2="18" y2="18" />
                  </svg>
                </button>
              )}
            </div>
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto p-3 md:p-4 space-y-3">
            {messages.length === 0 && (
              <div className="flex flex-col gap-2.5 pt-4 md:gap-3">
                <p className="text-center text-sm text-gray-500">
                  해양 관측 데이터에 대해 질문해보세요
                </p>
                {EXAMPLE_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    onClick={() => handleExample(q)}
                    className="rounded-xl border border-gray-200 bg-gray-50 px-4 py-3 text-left text-sm text-gray-700 transition-colors hover:border-blue-300 hover:bg-blue-50 active:bg-blue-100 md:py-2.5"
                  >
                    {q}
                  </button>
                ))}
              </div>
            )}

            {messages.map((msg) => {
              const textParts = msg.parts.filter((p) => p.type === "text");
              const hasToolPart = msg.parts.some((p) => p.type === "tool-invocation");
              const textContent = textParts.map((p) => p.text).join("");

              return (
                <div key={msg.id}>
                  {hasToolPart && msg.role === "assistant" && (
                    <div className="mb-1 flex items-center gap-1.5 text-xs text-gray-400">
                      <svg className="h-3 w-3 animate-spin" viewBox="0 0 24 24" fill="none">
                        <circle cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="3" className="opacity-25" />
                        <path d="M4 12a8 8 0 018-8" stroke="currentColor" strokeWidth="3" strokeLinecap="round" className="opacity-75" />
                      </svg>
                      데이터 조회 중...
                    </div>
                  )}

                  {textContent && (
                    <div
                      className={`max-w-[85%] rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed whitespace-pre-wrap md:px-4 ${
                        msg.role === "user"
                          ? "ml-auto bg-blue-600 text-white"
                          : "bg-gray-100 text-gray-800"
                      }`}
                    >
                      {textContent}
                    </div>
                  )}
                </div>
              );
            })}

            {isLoading && messages.length > 0 && messages[messages.length - 1]?.role !== "assistant" && (
              <div className="flex items-center gap-2 text-sm text-gray-400">
                <div className="flex gap-1">
                  <span className="h-2 w-2 animate-bounce rounded-full bg-gray-300" style={{ animationDelay: "0ms" }} />
                  <span className="h-2 w-2 animate-bounce rounded-full bg-gray-300" style={{ animationDelay: "150ms" }} />
                  <span className="h-2 w-2 animate-bounce rounded-full bg-gray-300" style={{ animationDelay: "300ms" }} />
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Input */}
          <form
            onSubmit={handleSubmit}
            className="flex items-center gap-2 border-t border-gray-100 px-3 py-2.5 md:px-4 md:py-3"
            style={{ paddingBottom: isMobile ? "max(0.625rem, env(safe-area-inset-bottom))" : undefined }}
          >
            <input
              ref={inputRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="질문을 입력하세요..."
              disabled={isLoading}
              className="flex-1 rounded-xl border border-gray-200 bg-gray-50 px-3.5 py-2.5 text-sm outline-none transition-colors focus:border-blue-400 focus:bg-white disabled:opacity-50 md:px-4"
              style={{ fontSize: "16px" }}
            />
            <button
              type="submit"
              disabled={isLoading || !input.trim()}
              className="flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white transition-colors hover:bg-blue-700 disabled:opacity-40"
              aria-label="전송"
            >
              <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="22" y1="2" x2="11" y2="13" />
                <polygon points="22 2 15 22 11 13 2 9 22 2" />
              </svg>
            </button>
          </form>
        </div>
      )}
    </>
  );
}
