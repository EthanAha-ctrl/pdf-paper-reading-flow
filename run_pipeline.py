import argparse
import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests
import yaml

DEFAULT_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class Logger:
    def __init__(self, log_path: Path):
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def _write(self, level: str, msg: str):
        ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] [{level}] {msg}"
        print(line)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def info(self, msg: str):
        self._write("INFO", msg)

    def error(self, msg: str):
        self._write("ERROR", msg)


def load_yaml(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def ensure_text(path: Path) -> str:
    with path.open("r", encoding="utf-8") as f:
        return f.read()


def move_with_overwrite_guard(src: Path, dst_dir: Path) -> Path:
    dst_dir.mkdir(parents=True, exist_ok=True)
    target = dst_dir / src.name
    if not target.exists():
        shutil.move(str(src), str(target))
        return target

    stem = src.stem
    suffix = src.suffix
    i = 1
    while True:
        candidate = dst_dir / f"{stem}_({i}){suffix}"
        if not candidate.exists():
            shutil.move(str(src), str(candidate))
            return candidate
        i += 1


def resolve_output_md_path(base_dir: Path, pdf_stem: str) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    target = base_dir / f"{pdf_stem}.md"
    if not target.exists():
        return target

    i = 1
    while True:
        candidate = base_dir / f"{pdf_stem}_({i}).md"
        if not candidate.exists():
            return candidate
        i += 1


def find_markdown_output(output_dir: Path, preferred_stem: str):
    if not output_dir.exists():
        return None

    all_md = list(output_dir.rglob("*.md"))
    if not all_md:
        return None

    exact = [p for p in all_md if p.stem == preferred_stem]
    if exact:
        exact.sort(key=lambda p: len(str(p)))
        return exact[0]

    all_md.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return all_md[0]


def sequence_messages(messages):
    """Chatbox-style message sequencing: merge adjacent same-role messages."""
    if not messages:
        return messages

    seq = []
    for msg in messages:
        if not seq:
            seq.append(dict(msg))
            continue

        prev = seq[-1]
        if prev.get("role") == msg.get("role"):
            prev_content = prev.get("content", "")
            cur_content = msg.get("content", "")
            prev["content"] = f"{prev_content}\n\n{cur_content}".strip()
        else:
            seq.append(dict(msg))
    return seq


def build_attachment_wrapper(
    file_name: str,
    file_key: str,
    content: str,
    attachment_index: int = 1,
):
    total_lines = len(content.splitlines())

    prefix = "\n\n<ATTACHMENT_FILE>\n"
    prefix += f"<FILE_INDEX>{attachment_index}</FILE_INDEX>\n"
    prefix += f"<FILE_NAME>{file_name}</FILE_NAME>\n"
    prefix += f"<FILE_KEY>{file_key}</FILE_KEY>\n"
    prefix += f"<FILE_LINES>{total_lines}</FILE_LINES>\n"
    prefix += f"<FILE_SIZE>{len(content)} bytes</FILE_SIZE>\n"
    prefix += "<FILE_CONTENT>\n"

    suffix = "</FILE_CONTENT>\n"
    suffix += "</ATTACHMENT_FILE>\n"

    return prefix + content + "\n" + suffix

def build_chatbox_style_user_prompt(user_prompt: str, pdf_name: str, paper_md: str, prompt_conf: dict) -> str:
    enabled = bool(prompt_conf.get("chatbox_attachment_wrapper", True))
    if not enabled:
        return f"{user_prompt}\n\n下面是论文markdown内容:\n\n{paper_md}"



    file_key = f"paper://{Path(pdf_name).stem}"
    attachment_block = build_attachment_wrapper(
        file_name=f"{Path(pdf_name).stem}.md",
        file_key=file_key,
        content=paper_md,
        attachment_index=1,
    )

    return f"{user_prompt}{attachment_block}"


def inject_chatbox_metadata(system_prompt: str, model_name: str, prompt_conf: dict) -> str:
    if not bool(prompt_conf.get("inject_default_metadata", True)):
        return system_prompt

    additional_info = str(prompt_conf.get("metadata_additional_info", ""))
    today = dt.datetime.now().strftime("%Y-%m-%d")
    metadata = (
        f"Current model: {model_name}\n"
        f"Current date: {today}\n"
        f"Additional info for this conversation: {additional_info}\n\n"
    )
    return metadata + system_prompt


def run_mineru(config: dict, pdf_path: Path, temp_dir: Path, logger: Logger) -> str:
    mineru = config["mineru"]
    mode = mineru.get("mode", "command")
    timeout_seconds = int(mineru.get("timeout_seconds", 600))

    temp_dir.mkdir(parents=True, exist_ok=True)
    expected_output_md = temp_dir / f"{pdf_path.stem}.md"
    output_dir = temp_dir / pdf_path.stem

    if mode == "command":
        template = mineru.get("command_template", "")
        if not template:
            raise RuntimeError("mineru.command_template is empty")

        cmd = template.format(
            input_pdf=str(pdf_path),
            output_md=str(expected_output_md),
            output_dir=str(output_dir),
        )
        logger.info(f"MinerU command: {cmd}")
        res = subprocess.run(
            cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        if res.returncode != 0:
            err_out = (res.stderr or "").strip() or (res.stdout or "").strip()
            raise RuntimeError(f"MinerU command failed: {err_out}")

        if expected_output_md.exists():
            return ensure_text(expected_output_md)

        discovered = find_markdown_output(output_dir, pdf_path.stem)
        if discovered:
            logger.info(f"MinerU discovered markdown: {discovered}")
            return ensure_text(discovered)

        raise RuntimeError(
            f"MinerU output markdown not found. expected_file={expected_output_md} output_dir={output_dir}"
        )

    if mode == "http":
        endpoint = mineru.get("http_endpoint", "")
        if not endpoint:
            raise RuntimeError("mineru.http_endpoint is empty")

        with pdf_path.open("rb") as f:
            files = {"file": (pdf_path.name, f, "application/pdf")}
            r = requests.post(endpoint, files=files, timeout=timeout_seconds)
        r.raise_for_status()
        data = r.json()
        markdown = data.get("markdown", "")
        if not markdown:
            raise RuntimeError("MinerU HTTP response missing 'markdown'")
        return markdown

    raise RuntimeError(f"Unsupported mineru.mode: {mode}")


def should_retry_status(status: int, retryable_status):
    return status in retryable_status


def call_openrouter(messages, config: dict, logger: Logger = None) -> str:
    or_conf = config["openrouter"]
    key_env = or_conf.get("api_key_env", "OPENROUTER_API_KEY")
    api_key = os.getenv(key_env, "")
    if not api_key:
        raise RuntimeError(f"Missing environment variable: {key_env}")

    payload = {
        "model": or_conf["model"],
        "messages": messages,
    }

    if or_conf.get("temperature") is not None:
        payload["temperature"] = float(or_conf["temperature"])
    if or_conf.get("top_p") is not None:
        payload["top_p"] = float(or_conf["top_p"])
    if or_conf.get("max_tokens") is not None:
        payload["max_tokens"] = int(or_conf["max_tokens"])

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    referer = or_conf.get("http_referer")
    title = or_conf.get("x_title")
    if referer:
        headers["HTTP-Referer"] = str(referer)
    if title:
        headers["X-Title"] = str(title)

    timeout = int(or_conf.get("timeout_seconds", 180))
    endpoint = or_conf.get("endpoint", "https://openrouter.ai/api/v1/chat/completions")

    retry_conf = or_conf.get("retry", {})
    max_attempts = int(retry_conf.get("max_attempts", 5))
    initial_delay = float(retry_conf.get("initial_delay_seconds", 1.0))
    backoff = float(retry_conf.get("backoff_factor", 2.0))
    jitter = float(retry_conf.get("jitter_seconds", 0.25))
    retryable_status = set(retry_conf.get("retryable_status", list(DEFAULT_RETRYABLE_STATUS)))

    last_error = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(endpoint, headers=headers, data=json.dumps(payload), timeout=timeout)
            if resp.status_code >= 400:
                if should_retry_status(resp.status_code, retryable_status) and attempt < max_attempts:
                    delay = initial_delay * (backoff ** (attempt - 1)) + random.uniform(0, jitter)
                    if logger:
                        logger.error(
                            f"OpenRouter attempt {attempt}/{max_attempts} status={resp.status_code}, retry in {delay:.2f}s"
                        )
                    time.sleep(delay)
                    continue
                resp.raise_for_status()

            data = resp.json()
            try:
                return data["choices"][0]["message"]["content"].strip()
            except Exception as e:
                raise RuntimeError(f"Unexpected OpenRouter response: {e}; body={data}")

        except requests.RequestException as e:
            last_error = e
            if attempt >= max_attempts:
                break
            delay = initial_delay * (backoff ** (attempt - 1)) + random.uniform(0, jitter)
            if logger:
                logger.error(f"OpenRouter network error on attempt {attempt}/{max_attempts}: {e}; retry in {delay:.2f}s")
            time.sleep(delay)

    raise RuntimeError(f"OpenRouter request failed after {max_attempts} attempts: {last_error}")


def _parse_folder_choice(raw: str, allowed_paths, fallback: str) -> str:
    choice = re.sub(r"^```[\w-]*\n", "", raw).replace("```", "").strip()

    # 1) Prefer index extraction for robust parsing.
    m = re.search(r"\d+", choice)
    if m:
        idx = int(m.group(0))
        if idx == 0:
            return fallback
        if 1 <= idx <= len(allowed_paths):
            return allowed_paths[idx - 1]

    # 2) Exact / case-insensitive path matching fallback.
    if choice in allowed_paths:
        return choice
    for p in allowed_paths:
        if p.lower() == choice.lower():
            return p

    # 3) Word matching fallback.
    lowered = choice.lower()
    for p in allowed_paths:
        if p.lower() in lowered:
            return p

    return fallback


def classify_path(explanation_md: str, taxonomy: dict, config: dict, logger: Logger) -> str:
    allowed_paths = taxonomy.get("allowed_paths", [])
    fallback = taxonomy.get("unsorted_fallback", "Unsorted")

    if fallback not in allowed_paths and allowed_paths:
        logger.error("unsorted_fallback is not in allowed_paths, forcing first allowed path")
        fallback = allowed_paths[0]

    if not allowed_paths:
        return fallback

    classify_conf = config.get("classification", {})

    folder_lines = ["0. Unsorted"] + [f"{i}. {p}" for i, p in enumerate(allowed_paths, start=1)]
    folder_listing = "\n".join(folder_lines)

    classifier_system = (
        "你是一个目录分类器。"
        "请根据上一轮助手对论文的讲解内容，从候选目录中选择最合适的一个。"
        "只输出一个编号，不要输出其他文字。"
        "如果都不合适，输出 0。"
    )

    classifier_user = (
        "请把上述文章放到最合适的folder序号。\n"
        "候选目录如下：\n"
        + folder_listing
        + "\n\n"
        + "现在只回复一个数字编号。"
    )

    messages = [
        {"role": "assistant", "content": explanation_md},
        {"role": "user", "content": classifier_user},
    ]

    if bool(classify_conf.get("use_classifier_system_message", True)):
        messages = [{"role": "system", "content": classifier_system}] + messages

    try:
        raw_choice = call_openrouter(messages, config, logger)
    except Exception as e:
        logger.error(f"Classification failed: {e}")
        return fallback

    parsed = _parse_folder_choice(raw_choice, allowed_paths, fallback)
    if parsed == fallback and raw_choice.strip() not in {"0", "0."}:
        logger.error(f"Classifier returned unrecognized choice: {raw_choice}; fallback={fallback}")
    return parsed


def process_one_pdf(pdf_path: Path, config: dict, taxonomy: dict, logger: Logger, dry_run: bool = False):
    processed_dir = Path(config["processed_pdf_dir"]).resolve()
    temp_dir = Path(config["temp_dir"]).resolve()
    vault_root = Path(config["vault_output_root"]).resolve()

    logger.info(f"Start processing: {pdf_path.name}")

    status = "FAILED"
    err = ""
    output_file = None
    target_folder = None

    try:
        paper_md = run_mineru(config, pdf_path, temp_dir, logger)

        raw_system_prompt = ensure_text(Path(config["system_prompt_file"]).resolve())
        user_prompt = config.get("user_prompt", "讲讲这篇paper")
        prompt_conf = config.get("prompt", {})
        model_name = config.get("openrouter", {}).get("model", "")

        system_prompt = inject_chatbox_metadata(raw_system_prompt, model_name, prompt_conf)
        composed_user_prompt = build_chatbox_style_user_prompt(user_prompt, pdf_path.name, paper_md, prompt_conf)

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": composed_user_prompt},
        ]
        if bool(prompt_conf.get("sequence_messages", True)):
            messages = sequence_messages(messages)

        explanation = call_openrouter(messages, config, logger)

        target_folder = classify_path(explanation, taxonomy, config, logger)
        target_dir = vault_root / target_folder

        suffix = config.get("summary_filename_suffix", "")
        output_stem = f"{pdf_path.stem}{suffix}"
        output_file = resolve_output_md_path(target_dir, output_stem)

        if not dry_run:
            target_dir.mkdir(parents=True, exist_ok=True)
            output_file.write_text(explanation, encoding="utf-8")

        status = "SUCCESS"
        logger.info(f"Written markdown: {output_file}")
    except Exception as e:
        err = str(e)
        logger.error(f"Processing failed for {pdf_path.name}: {err}")
    finally:
        if config.get("move_pdf_after_attempt", True) and not dry_run and pdf_path.exists():
            moved = move_with_overwrite_guard(pdf_path, processed_dir)
            logger.info(f"Moved PDF to: {moved}")

    return {
        "pdf": pdf_path.name,
        "status": status,
        "error": err,
        "target_folder": target_folder,
        "output_file": str(output_file) if output_file else "",
    }


def list_candidate_pdfs(config: dict, logger: Logger):
    paper_dir = Path(config["paper_dir"]).resolve()
    processed_dir = Path(config["processed_pdf_dir"]).resolve()
    limit = int(config.get("batch_limit_per_run", 3))

    paper_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    processed_names = {p.name for p in processed_dir.glob("*.pdf")}
    candidates = [p for p in paper_dir.glob("*.pdf") if p.name not in processed_names]
    candidates.sort(key=lambda x: x.name.lower())

    if limit > 0:
        candidates = candidates[:limit]

    logger.info(f"Found {len(candidates)} candidate PDFs (limit={limit})")
    return candidates


def run_once(config_path: Path, dry_run: bool = False) -> int:
    config = load_yaml(config_path)

    log_dir = Path(config["log_dir"]).resolve()
    log_file = log_dir / f"run_{dt.datetime.now().strftime('%Y%m%d')}.log"
    logger = Logger(log_file)

    taxonomy_path = Path(config["vault_folders_file"]).resolve()
    taxonomy = load_yaml(taxonomy_path)

    logger.info("Pipeline started")
    candidates = list_candidate_pdfs(config, logger)

    if not candidates:
        logger.info("No PDFs to process")
        return 0

    results = []
    for pdf in candidates:
        results.append(process_one_pdf(pdf, config, taxonomy, logger, dry_run=dry_run))

    success = sum(1 for r in results if r["status"] == "SUCCESS")
    failed = len(results) - success
    logger.info(f"Run finished. success={success} failed={failed} total={len(results)}")
    return 0 if failed == 0 else 1


def main():
    parser = argparse.ArgumentParser(description="PDF paper reading flow pipeline")
    parser.add_argument("--config", default="config.yaml", help="Path to config YAML")
    parser.add_argument("--dry-run", action="store_true", help="Run without writing files or moving PDFs")
    args = parser.parse_args()

    exit_code = run_once(Path(args.config), dry_run=args.dry_run)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()

