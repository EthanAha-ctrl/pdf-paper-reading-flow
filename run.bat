@echo off
setlocal

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Please set up env first.
  echo Expected: .venv\Scripts\python.exe
  exit /b 1
)

if "%OPENROUTER_API_KEY%"=="" (
  echo [ERROR] OPENROUTER_API_KEY is not set.
  echo In PowerShell, run:
  echo   $env:OPENROUTER_API_KEY="your_key"
  exit /b 1
)

echo [INFO] Running pipeline...
".venv\Scripts\python.exe" "run_pipeline.py" --config "config.yaml"
set EXIT_CODE=%ERRORLEVEL%

if %EXIT_CODE% neq 0 (
  echo [ERROR] Pipeline finished with code %EXIT_CODE%.
) else (
  echo [INFO] Pipeline finished successfully.
)

exit /b %EXIT_CODE%
