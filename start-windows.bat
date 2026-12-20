@echo off
cd /d "%~dp0"
docker compose up -d --build
if errorlevel 1 (
  echo Docker is not running. Open Docker Desktop, wait until it is ready, and try again.
  pause
  exit /b 1
)
echo Starting the database and the site. The first start takes a minute or two...
set tries=0
:wait
timeout /t 3 /nobreak >nul
set /a tries+=1
if %tries% gtr 60 (
  echo The site did not start. Run: docker compose logs flask
  pause
  exit /b 1
)
curl -sf -o nul http://127.0.0.1:5001/health || goto wait
echo Ready: http://127.0.0.1:5001/
start "" http://127.0.0.1:5001/
