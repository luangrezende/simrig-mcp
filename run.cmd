@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>nul || (echo uv not found: https://docs.astral.sh/uv/ & pause & exit /b 1)
uv sync || (pause & exit /b 1)
uv run pytest -q || (pause & exit /b 1)
echo.
echo Servers ready:
echo   %~dp0.venv\Scripts\ac-config-mcp.exe
echo   %~dp0.venv\Scripts\pimax-mcp.exe
echo Register them in your MCP client (see README.md).
pause
