"""Agent execution used by the prediction entry point."""

from __future__ import annotations

import os
import subprocess

from .prompts import CODEX_CLI, CODEX_MODEL, CODEX_MODEL_PROVIDER, CODEX_REASONING_EFFORT, OPENROUTER_BASE_URL
from .workspace import workspace_agent_env

def _recover_fenced_csv_blocks(output: str) -> list[str]:
    blocks = []
    search_from = 0
    marker = "```csv"
    while True:
        start = output.find(marker, search_from)
        if start == -1:
            break
        start = output.find("\n", start)
        if start == -1:
            break
        end = output.find("```", start + 1)
        if end == -1:
            break
        blocks.append(output[start + 1 : end].strip())
        search_from = end + 3
    return blocks


def _recover_csv_from_output(collected_output: list[str], csv_path: str, header_prefix: str) -> bool:
    output = "".join(collected_output)
    for csv_text in _recover_fenced_csv_blocks(output):
        header = csv_text.splitlines()[0].strip().lower() if csv_text else ""
        if header.startswith(header_prefix):
            with open(csv_path, "w", encoding="utf-8") as f:
                f.write(csv_text)
                f.write("\n")
            print(f"Recovered CSV from agent output: {csv_path}", flush=True)
            return True
    return False

def _run_codex_prompt(
    prompt: str,
    env_dir: str,
    model: str = CODEX_MODEL,
    model_provider: str = CODEX_MODEL_PROVIDER,
    reasoning_effort: str = CODEX_REASONING_EFFORT,
    auth: str = "api_key",
    log_file_handle=None,
) -> list[str]:
    env = workspace_agent_env(env_dir)
    if model_provider == "openai":
        if auth == "api_key":
            env["CODEX_API_KEY"] = os.environ["OPENAI_API_KEY"]
        elif auth == "chatgpt":
            env.pop("OPENAI_API_KEY", None)
            env.pop("CODEX_API_KEY", None)
        else:
            raise ValueError(f"Invalid Codex auth mode: {auth}")
    elif model_provider == "openrouter":
        if auth != "api_key":
            raise ValueError("ChatGPT auth only supports the OpenAI model provider")
        if "OPENROUTER_API_KEY" not in env:
            raise RuntimeError("OPENROUTER_API_KEY is required when --model-provider openrouter")
    else:
        raise ValueError(f"Invalid Codex model provider: {model_provider}")

    command = [
        CODEX_CLI,
        "exec",
        "--cd",
        env_dir,
        "--dangerously-bypass-approvals-and-sandbox",
        "--model",
        model,
        "--config",
        f"model_reasoning_effort='{reasoning_effort}'",
        "--config",
        "model_verbosity='medium'",
        "--json",
        prompt,
    ]

    if model_provider == "openrouter":
        openrouter_base_url = os.environ.get("OPENROUTER_BASE_URL", OPENROUTER_BASE_URL)
        command[2:2] = [
            "--config",
            "model_provider='openrouter'",
            "--config",
            "model_providers.openrouter.name='OpenRouter'",
            "--config",
            f"model_providers.openrouter.base_url='{openrouter_base_url}'",
            "--config",
            "model_providers.openrouter.env_key='OPENROUTER_API_KEY'",
            "--config",
            "model_providers.openrouter.wire_api='responses'",
            "--config",
            "model_providers.openrouter.requires_openai_auth=false",
        ]

    bin_path = os.path.join(env_dir, "bin")
    env["PATH"] = f"{bin_path}:{env.get('PATH', '')}"

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )

    collected_output = []
    assert process.stdout is not None
    for raw_line in process.stdout:
        collected_output.append(raw_line)
        if log_file_handle is not None:
            log_file_handle.write(raw_line)
            log_file_handle.flush()

    return_code = process.wait()
    if return_code:
        raise subprocess.CalledProcessError(return_code, command, output="".join(collected_output))

    return collected_output


def run_agent_prompt(
    agent: str,
    prompt: str,
    task: dict,
    env_dir: str,
    model=None,
    model_provider: str = CODEX_MODEL_PROVIDER,
    reasoning_effort: str = CODEX_REASONING_EFFORT,
    codex_auth: str = "api_key",
    log_file_handle=None,
) -> list[str]:
    if agent == "codex":
        return _run_codex_prompt(
            prompt,
            env_dir,
            model=model or CODEX_MODEL,
            model_provider=model_provider,
            reasoning_effort=reasoning_effort,
            auth=codex_auth,
            log_file_handle=log_file_handle,
        )
    raise ValueError(f"Unsupported direct agent: {agent}")


recover_csv_from_output = _recover_csv_from_output
