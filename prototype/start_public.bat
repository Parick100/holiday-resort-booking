@echo off
rem ============================================================
rem  Holiday Resort Booking -- public demo launcher (Windows)
rem  1. starts the site on http://127.0.0.1:8765
rem  2. opens a public HTTPS URL through a Cloudflare quick tunnel
rem  The quick-tunnel hostname is random and changes on every start.
rem  Requirements: python on PATH, and cloudflared.exe in %TEMP%
rem  (download: https://github.com/cloudflare/cloudflared/releases/
rem              latest/download/cloudflared-windows-amd64.exe)
rem ============================================================
setlocal
cd /d %~dp0

set "CF=%TEMP%\cloudflared.exe"
if not exist "%CF%" (
  echo [!] cloudflared.exe not found at "%CF%"
  echo     Download cloudflared-windows-amd64.exe from Cloudflare and put it there,
  echo     or run only the local site:  python app.py
  pause
  exit /b 1
)

start "resort-site" /min python app.py
timeout /t 3 /nobreak >nul
echo Local site:  http://127.0.0.1:8765
echo Opening public tunnel, look for the https://...trycloudflare.com line below:
echo.
"%CF%" tunnel --url http://127.0.0.1:8765 --no-autoupdate
endlocal
