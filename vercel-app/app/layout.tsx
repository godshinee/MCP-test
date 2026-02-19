import type { Metadata } from "next";
import "./globals.css";
import ChatPanel from "@/components/ChatPanel";

export const metadata: Metadata = {
  title: "해양 관측 대시보드",
  description: "실시간 파고 및 조위 관측 데이터 시각화",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body className="min-h-screen bg-gray-50 text-gray-900 antialiased">
        {children}
        <ChatPanel />
      </body>
    </html>
  );
}
