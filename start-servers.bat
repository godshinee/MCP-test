@echo off
REM ============================================
REM  바다봇 서버 자동 시작 스크립트
REM  - prediction_server (FastAPI, 포트 8000)
REM  - Next.js dev server (포트 3000)
REM ============================================

title BadaBot Servers

REM Ollama는 시작프로그램에서 자동 실행됨 (확인만)
echo [1/3] Ollama 확인 중...
tasklist | findstr ollama.exe >nul 2>&1
if %errorlevel%==0 (
    echo       Ollama 이미 실행 중
) else (
    echo       Ollama 시작 중...
    start "" "C:\Users\ketis\AppData\Local\Programs\Ollama\ollama.exe" serve
    timeout /t 3 /nobreak >nul
)

REM prediction_server 시작 (최소화 창)
echo [2/3] prediction_server 시작 중 (포트 8000)...
start "PredictionServer" /min cmd /c "cd /d C:\Users\ketis\PycharmProjects\pythonProject3\MCP_test && C:\Users\ketis\anaconda3\python.exe prediction_server.py"
timeout /t 5 /nobreak >nul

REM Next.js dev 서버 시작 (최소화 창)
echo [3/3] Next.js dev 서버 시작 중 (포트 3000)...
start "NextJSDev" /min cmd /c "cd /d C:\Users\ketis\PycharmProjects\pythonProject3\MCP_test\vercel-app && npm run dev"
timeout /t 5 /nobreak >nul

echo.
echo ============================================
echo   모든 서버가 시작되었습니다!
echo   - Ollama:           http://localhost:11434
echo   - Prediction Server: http://localhost:8000
echo   - Next.js App:       http://localhost:3000
echo ============================================
echo.
echo 이 창을 닫아도 서버는 계속 실행됩니다.
timeout /t 5 /nobreak >nul
