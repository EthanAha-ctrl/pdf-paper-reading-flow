# PDF Paper Reading Flow (Phase 1-4, no Git)

This project automates:
1. Read PDFs from `paper/`
2. Parse PDF with local MinerU
3. Send to OpenRouter with your system prompt + user prompt
4. Classify output into Obsidian folders via LLM
5. Save markdown file with same filename as PDF
6. Move processed PDF into `processed_pdf/` (always after attempt)

## Files
- `run_pipeline.py`: main pipeline script
- `config.yaml`: runtime config
- `scripts/run_mineru_local.ps1`: local MinerU launcher (with local cache dirs)
- `vault_folders.yaml`: Obsidian folder taxonomy (edit later)
- `prompts/system_prompt.md`: your long system prompt file
- `logs/`: text logs

## Chatbox-style Prompt Compatibility
This pipeline now supports Chatbox-like file payload wrapping:
- Wrap paper markdown with `<ATTACHMENT_FILE> ... </ATTACHMENT_FILE>` metadata tags
- Control truncation behavior with `prompt.*` in `config.yaml` (default now uses truncation mode for large files)
- OpenRouter generation params (`temperature`, `top_p`, `max_tokens`) are only sent when non-null; system prompt can inject Chatbox-like metadata (model/date/additional info)

## Quick Start (uv)
1. Create app venv
```powershell
$env:UV_CACHE_DIR="D:\Workspace\pdf-paper-reading-flow\.uv-cache"
uv venv .venv --python C:\Python314\python.exe
```

2. Install app deps
```powershell
$env:UV_CACHE_DIR="D:\Workspace\pdf-paper-reading-flow\.uv-cache"
uv pip install -r requirements.txt --python .venv\Scripts\python.exe
```

3. Create MinerU venv (Python 3.12)
```powershell
$env:UV_CACHE_DIR="D:\Workspace\pdf-paper-reading-flow\.uv-cache"
$env:UV_PYTHON_INSTALL_DIR="D:\Workspace\pdf-paper-reading-flow\.uv-python"
uv python install 3.12 --managed-python
uv venv .venv-mineru --python D:\Workspace\pdf-paper-reading-flow\.uv-python\cpython-3.12.12-windows-x86_64-none\python.exe
uv pip install -U "mineru[all]" --python .venv-mineru\Scripts\python.exe
```

4. Set OpenRouter API key
```powershell
$env:OPENROUTER_API_KEY="your_key_here"
```

5. Edit `config.yaml`
- `vault_output_root`: set to your Obsidian vault root path

6. Run once
```powershell
.\.venv\Scripts\python.exe run_pipeline.py --config config.yaml
```

## Important Notes for MinerU
- First real run may download large model files and can take a long time.
- Runtime caches are redirected to `.mineru-runtime/` under project root.
- This setup uses CPU by default (`-d cpu`) for stability. You can change device in `scripts/run_mineru_local.ps1`.

## Windows Torch DLL Fix (WinError 1114 / c10.dll)
If `import torch` fails with `Error loading ... c10.dll`:

1. Recreate `.venv-mineru` from scratch.
2. Install MSVC runtime and CPU torch cleanly.

```powershell
# from project root
rmdir /s /q .venv-mineru
py -3.11 -m venv .venv-mineru
.\.venv-mineru\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -U msvc-runtime intel-openmp
python -m pip install --no-cache-dir torch==2.11.0+cpu torchvision torchaudio --index-url https://download.pytorch.org/whl/cpu
python -c "import torch; print(torch.__version__)"
```

If it still fails, install/reinstall Microsoft VC++ 2015-2022 x64 redistributable:
- https://aka.ms/vs/17/release/vc_redist.x64.exe

## Current Behavior
- Batch size per run: `batch_limit_per_run` (currently 3)
- De-dup: compare `paper/*.pdf` with filenames in `processed_pdf/*.pdf`
- Naming conflict for markdown: append `_(1)`, `_(2)`
- Classification fallback: `unsorted_fallback` in `vault_folders.yaml`
- Logs: plain text in `logs/run_YYYYMMDD.log`

## Daily Schedule (Windows Task Scheduler)
Run this once per day:
```powershell
D:\Workspace\pdf-paper-reading-flow\.venv\Scripts\python.exe D:\Workspace\pdf-paper-reading-flow\run_pipeline.py --config D:\Workspace\pdf-paper-reading-flow\config.yaml
```

## Notes
- Phase 1-4 intentionally do not run git operations.
- For full production (Phase 5), git batch commit/push will be added later.


Classification now runs as a follow-up turn: assistant explanation -> user asks for folder index, then parser maps index to folder.

