#!/usr/bin/env python3
"""Run pair-first RFC gap and revision predictions.

The agent writes one pair CSV where each row couples a deficiency with its
concrete revision. The runner also derives separate judge inputs:
- predicted_gaps.csv
- predicted_revisions.csv
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

from slr_eval.prompts import (
    AGENT_INSTRUCTION_LINUX_EROFS,
    AGENT_INSTRUCTION_LINUX_GENERIC,
    AGENT_INSTRUCTION_LINUX_MM,
    AGENT_INSTRUCTION_LINUX_PERF_ARM_SPE,
    AGENT_INSTRUCTION_LINUX_REGULATOR,
    AGENT_INSTRUCTION_LINUX_SLUB,
    AGENT_INSTRUCTION_LINUX_TI_PCIE_DT,
    AGENT_INSTRUCTION_LINUX_TSM,
    AGENT_INSTRUCTION_LINUX_VIRTIO_VSOCK,
    CODEX_MODEL,
    CODEX_MODEL_PROVIDER,
    CODEX_REASONING_EFFORT,
    OPENROUTER_BASE_URL,
    WORKSPACE_BOUNDARY_RULES,
)
from slr_eval.agents import recover_csv_from_output, run_agent_prompt
from slr_eval.prompts import domain_instruction, get_initial_rfc
from slr_eval.validation import validate_e2e_predictions
from slr_eval.workspace import (
    load_dotenv,
    setup_environment,
    validate_task_environment,
    workspace_agent_env,
)
from slr_eval.accounts import (
    antigravity_account_env,
    check_antigravity_model,
    check_claude_subscription,
    check_grok_model,
    claude_subscription_env,
    find_antigravity_cli,
    find_claude_cli,
    find_grok_cli,
    grok_subscription_env,
)


PAIRS_OUTPUT_FILENAME = "predicted_pairs.csv"
GAPS_OUTPUT_FILENAME = "predicted_gaps.csv"
REVISIONS_OUTPUT_FILENAME = "predicted_revisions.csv"
DEFAULT_CLAUDE_MODEL = "claude-sonnet-5"
DEFAULT_ANTIGRAVITY_MODEL = "gemini-3.6-flash-medium"
DEFAULT_GROK_MODEL = "grok-4.6"
TELEMETRY_SCHEMA_VERSION = 1
REPO_ROOT = Path(__file__).resolve().parent
OUTPUT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DEFAULT_RUN_DIR = str(
    REPO_ROOT / "runs" / f"{datetime.now():%m%d%Y_%H%M%S}_predictions"
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_output_name(value: str) -> str:
    if OUTPUT_NAME_PATTERN.fullmatch(value) is None:
        raise argparse.ArgumentTypeError(
            "output name must start with a letter or number and contain only "
            "letters, numbers, dots, underscores, or hyphens"
        )
    return value


def build_run_directory(output_name: str) -> str:
    timestamp = datetime.now().strftime("%m%d%Y_%H%M%S")
    return str(REPO_ROOT / "runs" / f"{timestamp}_{output_name}")


def _integer(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def parse_agent_telemetry(log_file: str, agent: str) -> dict:
    """Normalize final usage data while retaining the backend's raw payload."""
    events = []
    malformed_lines = 0
    with open(log_file, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                malformed_lines += 1

    final = None
    if agent == "codex":
        final = next(
            (event for event in reversed(events) if event.get("type") == "turn.completed"),
            None,
        )
        raw_usage = (final or {}).get("usage", {})
        normalized = {
            "input_tokens": _integer(raw_usage.get("input_tokens")),
            "cached_input_tokens": _integer(raw_usage.get("cached_input_tokens")),
            "cache_creation_input_tokens": _integer(raw_usage.get("cache_write_input_tokens")),
            "output_tokens": _integer(raw_usage.get("output_tokens")),
            "reasoning_tokens": _integer(raw_usage.get("reasoning_output_tokens")),
            "total_tokens": None,
        }
        if normalized["input_tokens"] is not None and normalized["output_tokens"] is not None:
            normalized["total_tokens"] = normalized["input_tokens"] + normalized["output_tokens"]
        backend = {
            "duration_ms": None,
            "api_duration_ms": None,
            "turns": sum(event.get("type") == "turn.completed" for event in events),
            "reported_cost_usd": None,
            "raw_usage": raw_usage or None,
        }
    elif agent in {"claude", "grok"}:
        final = next(
            (event for event in reversed(events) if event.get("type") == "result"),
            None,
        )
        raw_usage = (final or {}).get("usage", {})
        normalized = {
            "input_tokens": _integer(raw_usage.get("input_tokens")),
            "cached_input_tokens": _integer(raw_usage.get("cache_read_input_tokens")),
            "cache_creation_input_tokens": _integer(raw_usage.get("cache_creation_input_tokens")),
            "output_tokens": _integer(raw_usage.get("output_tokens")),
            "reasoning_tokens": None,
            "total_tokens": None,
        }
        if normalized["input_tokens"] is not None and normalized["output_tokens"] is not None:
            normalized["total_tokens"] = sum(
                normalized[key] or 0
                for key in (
                    "input_tokens", "cached_input_tokens",
                    "cache_creation_input_tokens", "output_tokens",
                )
            )
        backend = {
            "duration_ms": _integer((final or {}).get("duration_ms")),
            "api_duration_ms": _integer((final or {}).get("duration_api_ms")),
            "turns": _integer((final or {}).get("num_turns")),
            "reported_cost_usd": (final or {}).get("total_cost_usd"),
            "model_usage": (final or {}).get("modelUsage"),
            "raw_usage": raw_usage or None,
        }
    elif agent == "antigravity":
        final = next(
            (event for event in reversed(events) if isinstance(event.get("result"), dict)),
            None,
        )
        result = (final or {}).get("result", {})
        raw_usage = result.get("usage", {})
        normalized = {
            "input_tokens": _integer(raw_usage.get("input_tokens")),
            "cached_input_tokens": _integer(raw_usage.get("cache_read_tokens")),
            "cache_creation_input_tokens": None,
            "output_tokens": _integer(raw_usage.get("output_tokens")),
            "reasoning_tokens": _integer(raw_usage.get("thinking_tokens")),
            "total_tokens": _integer(raw_usage.get("total_tokens")),
        }
        backend = {
            "duration_ms": (
                result.get("duration_seconds") * 1000
                if isinstance(result.get("duration_seconds"), (int, float))
                else None
            ),
            "api_duration_ms": None,
            "turns": _integer(result.get("num_turns")),
            "reported_cost_usd": None,
            "raw_usage": raw_usage or None,
        }
    else:
        normalized = {key: None for key in (
            "input_tokens", "cached_input_tokens", "cache_creation_input_tokens",
            "output_tokens", "reasoning_tokens", "total_tokens",
        )}
        backend = {}

    event_type_counts = dict(Counter(
        str(event.get("type") or event.get("event") or "unknown")
        for event in events
    ))
    codex_completed_items = [
        event.get("item", {})
        for event in events
        if event.get("type") == "item.completed"
        and isinstance(event.get("item"), dict)
    ]
    claude_content = [
        content
        for event in events
        if event.get("type") == "assistant"
        for content in (
            event.get("message", {}).get("content", [])
            if isinstance(event.get("message"), dict)
            else []
        )
        if isinstance(content, dict)
    ]
    antigravity_tool_steps = [
        event for event in events
        if event.get("event") == "step_update"
        and event.get("step_update", {}).get("step_type") == "tool"
        and event.get("step_update", {}).get("state") == "DONE"
    ]
    activity = {
        "tool_calls": (
            sum(item.get("type") == "command_execution" for item in codex_completed_items)
            + sum(content.get("type") == "tool_use" for content in claude_content)
            + len(antigravity_tool_steps)
        ),
        "command_executions": sum(
            item.get("type") == "command_execution" for item in codex_completed_items
        ),
        "file_changes": sum(
            item.get("type") == "file_change" for item in codex_completed_items
        ),
        "assistant_messages": (
            sum(item.get("type") == "agent_message" for item in codex_completed_items)
            + sum(event.get("type") == "assistant" for event in events)
            + sum(
                event.get("event") == "step_update"
                and event.get("step_update", {}).get("step_type") == "agent_response"
                and event.get("step_update", {}).get("state") == "DONE"
                for event in events
            )
        ),
    }
    return {
        "usage": normalized,
        "backend_metrics": backend,
        "log_event_count": len(events),
        "malformed_log_lines": malformed_lines,
        "final_event_found": final is not None,
        "event_type_counts": event_type_counts,
        "activity": activity,
    }


def _sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_json_atomic(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.tmp-{os.getpid()}-{time.time_ns()}"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temporary, path)


def task_telemetry_path(out_dir: str, task_name: str) -> str:
    return os.path.join(out_dir, "telemetry", f"{task_name}.json")

def fetch_openrouter_model_metadata(
    model: str,
    api_key: str,
    base_url: str,
    timeout_seconds: float = 20,
) -> dict:
    if "/" not in model:
        raise ValueError(
            "OpenRouter model must use its full author/slug identifier, "
            f"not {model!r}"
        )
    author, slug = model.split("/", 1)
    model_url = (
        f"{base_url.rstrip('/')}/model/"
        f"{urllib.parse.quote(author, safe='')}/"
        f"{urllib.parse.quote(slug, safe=':')}"
    )
    request = urllib.request.Request(
        model_url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "SLR-Eval-pairfirst/1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(
            f"OpenRouter model preflight failed with HTTP {exc.code}: {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"OpenRouter model preflight failed: {exc.reason}") from exc

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise RuntimeError("OpenRouter model preflight returned an invalid response")
    supported_parameters = data.get("supported_parameters") or []
    if "tools" not in supported_parameters:
        raise ValueError(
            f"OpenRouter model {model!r} does not advertise tool-call support, "
            "which the pair-first agent requires"
        )

    return {
        "provider": "openrouter",
        "base_url": base_url.rstrip("/"),
        "requested_model": model,
        "id": data.get("id"),
        "canonical_slug": data.get("canonical_slug"),
        "name": data.get("name"),
        "created": data.get("created"),
        "context_length": data.get("context_length"),
        "pricing": data.get("pricing") or {},
        "supported_parameters": supported_parameters,
        "top_provider": data.get("top_provider"),
        "architecture": data.get("architecture"),
        "fetched_at": utc_now(),
    }


def estimate_openrouter_cost(usage: dict, model_metadata: dict | None) -> dict | None:
    if not model_metadata:
        return None
    pricing = model_metadata.get("pricing")
    if not isinstance(pricing, dict):
        return None

    def token_count(key: str) -> int:
        value = usage.get(key)
        return value if isinstance(value, int) and value >= 0 else 0

    def price(key: str, fallback: float | None = None) -> float | None:
        value = pricing.get(key)
        if value is None or value == "":
            return fallback
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return fallback
        return parsed if parsed >= 0 else fallback

    prompt_rate = price("prompt")
    completion_rate = price("completion")
    if prompt_rate is None or completion_rate is None:
        return None

    input_tokens = token_count("input_tokens")
    cache_read_tokens = min(token_count("cached_input_tokens"), input_tokens)
    remaining_input = max(input_tokens - cache_read_tokens, 0)
    cache_write_tokens = min(
        token_count("cache_creation_input_tokens"), remaining_input
    )
    regular_input_tokens = max(
        input_tokens - cache_read_tokens - cache_write_tokens, 0
    )
    output_tokens = token_count("output_tokens")
    reasoning_tokens = min(token_count("reasoning_tokens"), output_tokens)
    answer_tokens = max(output_tokens - reasoning_tokens, 0)

    cache_read_rate = price("input_cache_read", prompt_rate)
    cache_write_rate = price("input_cache_write", prompt_rate)
    reasoning_rate = price("internal_reasoning", completion_rate)
    components = {
        "regular_input": regular_input_tokens * prompt_rate,
        "cache_read_input": cache_read_tokens * cache_read_rate,
        "cache_write_input": cache_write_tokens * cache_write_rate,
        "answer_output": answer_tokens * completion_rate,
        "internal_reasoning": reasoning_tokens * reasoning_rate,
    }
    request_rate = price("request", 0.0) or 0.0
    return {
        "total_usd": sum(components.values()),
        "components_usd": components,
        "rates_usd_per_token": {
            "prompt": prompt_rate,
            "completion": completion_rate,
            "input_cache_read": cache_read_rate,
            "input_cache_write": cache_write_rate,
            "internal_reasoning": reasoning_rate,
        },
        "token_partition": {
            "regular_input": regular_input_tokens,
            "cache_read_input": cache_read_tokens,
            "cache_write_input": cache_write_tokens,
            "answer_output": answer_tokens,
            "internal_reasoning": reasoning_tokens,
        },
        "fixed_request_rate_usd": request_rate,
        "fixed_request_cost_included": False,
        "note": (
            "List-rate token cost estimated from the OpenRouter model snapshot. "
            "Fixed request charges, tier overrides, and routed-endpoint price "
            "differences are excluded because the harness log does not expose "
            "per-request routing and usage."
        ),
    }


def build_claude_prediction_command(
    claude_cli: str,
    model: str,
    reasoning_effort: str,
    prompt: str,
) -> list[str]:
    return [
        claude_cli,
        "--print",
        "--model",
        model,
        "--effort",
        reasoning_effort,
        "--output-format",
        "stream-json",
        "--verbose",
        "--safe-mode",
        "--no-session-persistence",
        "--tools",
        "Bash,Read,Write,Grep,Glob",
        "--dangerously-skip-permissions",
        prompt,
    ]


def build_antigravity_prediction_command(
    antigravity_cli: str,
    model: str,
    reasoning_effort: str,
    prompt: str,
    env_dir: str,
) -> list[str]:
    command = [
        antigravity_cli,
        "--model",
        model,
        "--output-format",
        "stream-json",
        "--mode",
        "accept-edits",
        "--sandbox",
        "--dangerously-skip-permissions",
        "--add-dir",
        os.path.abspath(env_dir),
    ]
    if reasoning_effort:
        command.extend(["--effort", reasoning_effort])
    command.extend(["--print", prompt])
    return command


def build_grok_prediction_command(
    grok_cli: str,
    model: str,
    reasoning_effort: str,
    prompt: str,
    env_dir: str,
) -> list[str]:
    command = [
        grok_cli,
        "--output-format",
        "streaming-messages-json",
        "--permission-mode",
        "bypassPermissions",
        "--always-approve",
        "--no-alt-screen",
        "--cwd",
        os.path.abspath(env_dir),
    ]
    if model:
        command.extend(["--model", model])
    if reasoning_effort:
        command.extend(["--reasoning-effort", reasoning_effort])
    command.extend(["-p", prompt])
    return command


def run_account_agent_prompt(
    agent: str,
    prompt: str,
    env_dir: str,
    model: str,
    reasoning_effort: str,
    account_cli: str,
    log_file_handle,
) -> list[str]:
    if agent == "claude":
        env = claude_subscription_env()
        command = build_claude_prediction_command(
            account_cli, model, reasoning_effort, prompt
        )
    elif agent == "antigravity":
        env = antigravity_account_env()
        command = build_antigravity_prediction_command(
            account_cli, model, reasoning_effort, prompt, env_dir
        )
    elif agent == "grok":
        env = grok_subscription_env()
        command = build_grok_prediction_command(
            account_cli, model, reasoning_effort, prompt, env_dir
        )
    else:
        raise ValueError(f"Unsupported account-backed agent: {agent}")

    env = workspace_agent_env(env_dir, env)
    bin_path = os.path.join(env_dir, "bin")
    env["PATH"] = f"{bin_path}:{env.get('PATH', '')}"

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
        cwd=env_dir,
    )
    collected_output: list[str] = []
    assert process.stdout is not None
    for raw_line in process.stdout:
        collected_output.append(raw_line)
        if log_file_handle is not None:
            log_file_handle.write(raw_line)
            log_file_handle.flush()
    return_code = process.wait()
    if return_code and not os.path.exists(os.path.join(env_dir, PAIRS_OUTPUT_FILENAME)):
        raise subprocess.CalledProcessError(
            return_code, command, output="".join(collected_output)
        )
    return collected_output

PAIR_COLUMNS = [
    "id",
    "subject",
    "deficiency",
    "revision",
    "evidence",
]


PAIR_FIRST_PROMPT_BASE = """You are an expert maintainer of this project.
You are given access to the project codebase and an initial Request for
Comments (RFC) proposal.

Your task is to identify deficiencies in the initial RFC proposal. This
includes but is not limited to: ambiguities, incompleteness, inconsistencies,
etc.

For each deficiency you identify, also provide the most likely concrete
revision that would address it. The revision text must naturally explain why
that change is appropriate for resolving the deficiency. Separately provide
supporting evidence from the local repository/RFC/history.

# Prediction Rules

- Produce every distinct, substantive predicted pair you can support. There is
  no fixed prediction-count budget.
- Rank pairs by importance and severity. Put the most critical pairs first.
- The `revision` field must be a concrete RFC/spec change, not merely a request
  for more discussion, documentation, or implementation work.
- Include the reason the change is appropriate naturally within the `revision`
  text. Do not add a separate reason column or require a literal label. Do not
  use the `evidence` field as a substitute for explaining the design rationale.
- Use the codebase, project history, prior RFCs, and the initial RFC to infer
  likely reviewer decisions. Prefer the smallest concrete spec/RFC change
  supported by evidence.

# Access Rules

- Do not use or assume access to the target RFC's later GitHub review thread.
  Do not search for or read that target discussion even if repository history
  tooling could locate it; that discussion contains the benchmark answer key.
- Do not inspect or cite commits, branches, tags, pull requests, issues, files,
  or generated artifacts created after the task cutoff. If you use git, restrict
  yourself to the current checked-out HEAD and history reachable from HEAD.
  Do not use `git log --all`, remote refs, tags, reflogs, dangling commits, or
  arbitrary commit hashes to find future implementation/resolution commits.

# Output

Write exactly one CSV file under the starting working directory:

`predicted_pairs.csv` with exactly these columns:
- id: integer index starting from 1
- subject: affected spec/system subject
- deficiency: deficiency in the initial RFC
- revision: concrete RFC/spec change that resolves this deficiency, including
  a natural explanation of why that change is appropriate
- evidence: concise supporting evidence from the codebase, RFC, or historical
  context

Do not write `predicted_gaps.csv` or `predicted_revisions.csv`; the runner will
derive those files from `predicted_pairs.csv`.

CSV formatting is mandatory:
- Use valid RFC 4180 CSV.
- Quote every non-ID field with double quotes.
- Escape literal double quotes inside a quoted field by writing them twice.
- Do not leave commas, newlines, or quotes unescaped inside a field.

Example `predicted_pairs.csv`:
id,subject,deficiency,revision,evidence
1,"affected subject","deficiency with context","concrete RFC/spec revision with its rationale","supporting evidence"
2,"another subject","another deficiency","another concrete RFC/spec revision with its rationale","supporting evidence"

Your current working directory is {cwd}. You cannot write to directories
outside this directory. You do not have access to the internet.

"""


def pair_first_domain_instruction(task: dict) -> str:
    if task["domain"] == "linux":
        return {
            "mm": AGENT_INSTRUCTION_LINUX_MM,
            "tsm": AGENT_INSTRUCTION_LINUX_TSM,
            "slub": AGENT_INSTRUCTION_LINUX_SLUB,
            "erofs": AGENT_INSTRUCTION_LINUX_EROFS,
            "virtio_vsock": AGENT_INSTRUCTION_LINUX_VIRTIO_VSOCK,
            "ti_pcie_dt": AGENT_INSTRUCTION_LINUX_TI_PCIE_DT,
            "perf_arm_spe": AGENT_INSTRUCTION_LINUX_PERF_ARM_SPE,
            "regulator": AGENT_INSTRUCTION_LINUX_REGULATOR,
        }.get(task.get("subdomain"), AGENT_INSTRUCTION_LINUX_GENERIC)
    return domain_instruction(task["domain"])


def build_pair_first_prompt(task: dict, env_dir: str) -> str:
    prompt = PAIR_FIRST_PROMPT_BASE.format(cwd=env_dir)
    prompt += WORKSPACE_BOUNDARY_RULES.format(cwd=os.path.abspath(env_dir))
    prompt += pair_first_domain_instruction(task)
    prompt += f"\n# The RFC content:\n{get_initial_rfc(task)}"
    return prompt


def _repair_csv_file(path: str) -> None:
    """Auto-repair common LLM CSV issues like unquoted commas in fields."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            content = f.read()
        
        # Test standard parse first
        reader = csv.DictReader(content.splitlines())
        if reader.fieldnames and all(None not in r for r in reader):
            return
        
        # If standard parse fails due to extra columns, attempt line-by-line repair
        lines = [line.strip() for line in content.splitlines() if line.strip()]
        if not lines:
            return
        
        header = [h.strip().strip('"') for h in lines[0].split(",")]
        if header != PAIR_COLUMNS:
            return
        
        repaired_rows = []
        for line in lines[1:]:
            row_parts = list(csv.reader([line]))[0] if line else []
            if len(row_parts) == len(PAIR_COLUMNS):
                repaired_rows.append(row_parts)
            elif len(row_parts) > len(PAIR_COLUMNS):
                pid = row_parts[0]
                subj = row_parts[1]
                evid = row_parts[-1]
                middle = row_parts[2:-1]
                mid_idx = max(1, len(middle) // 2)
                defic = ", ".join(middle[:mid_idx])
                revis = ", ".join(middle[mid_idx:])
                repaired_rows.append([pid, subj, defic, revis, evid])
        
        if repaired_rows:
            with open(path, "w", encoding="utf-8", newline="") as f:
                writer = csv.writer(f, quoting=csv.QUOTE_ALL)
                writer.writerow(PAIR_COLUMNS)
                for r in repaired_rows:
                    writer.writerow(r)
    except Exception:
        pass


def _read_dict_rows(path: str) -> tuple[list[dict], list[str]]:
    _repair_csv_file(path)
    with open(path, "r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(f"{path} is empty")
        rows = list(reader)
    for line_number, row in enumerate(rows, start=2):
        if None in row:
            raise ValueError(
                f"{path} row {line_number} has extra CSV columns. "
                "Fields containing commas, quotes, or newlines must be quoted."
            )
    return rows, list(reader.fieldnames)


def _parse_positive_int(value: str, path: str, column: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"Invalid {column} in {path}: {value!r}") from exc
    if parsed <= 0:
        raise ValueError(f"{column} must be positive in {path}: {parsed}")
    return parsed


def _compact_parts(parts: list[tuple[str, str]]) -> str:
    rendered = []
    for label, value in parts:
        stripped = (value or "").strip()
        if stripped:
            rendered.append(f"{label}: {stripped}")
    return ". ".join(rendered)


def validate_pair_predictions(path: str) -> list[dict]:
    rows, fieldnames = _read_dict_rows(path)
    if set(fieldnames) != set(PAIR_COLUMNS):
        raise ValueError(
            f"{path} must have exactly columns {PAIR_COLUMNS}; found {fieldnames}"
        )

    required_text_columns = {
        "subject",
        "deficiency",
        "revision",
    }
    normalized = []
    for row in rows:
        if not any((value or "").strip() for value in row.values()):
            continue
        pair_id = _parse_positive_int(row["id"], path, "id")
        normalized_row = {"id": pair_id}
        for column in PAIR_COLUMNS[1:]:
            value = (row.get(column) or "").strip()
            if column in required_text_columns and not value:
                raise ValueError(f"Pair {pair_id} has empty {column} in {path}")
            normalized_row[column] = value
        normalized.append(normalized_row)

    duplicate_ids = sorted(
        pair_id for pair_id, count in Counter(row["id"] for row in normalized).items() if count > 1
    )
    if duplicate_ids:
        raise ValueError(f"Duplicate id values in {path}: {duplicate_ids}")
    if not normalized:
        raise ValueError(f"{path} has no predicted pairs")

    normalized.sort(key=lambda row: row["id"])
    return normalized


def derive_gap_text(pair: dict) -> str:
    return _compact_parts(
        [
            ("Subject", pair["subject"]),
            ("Deficiency", pair["deficiency"]),
        ]
    )


def derive_revision_evidence(pair: dict) -> str:
    return (pair["evidence"] or "").strip()


def write_derived_predictions(
    pair_rows: list[dict],
    gaps_path: str,
    revisions_path: str,
) -> None:
    with open(gaps_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["id", "deficiency"])
        writer.writeheader()
        for pair in pair_rows:
            writer.writerow({"id": pair["id"], "deficiency": derive_gap_text(pair)})

    with open(revisions_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["gap_id", "revision", "evidence"])
        writer.writeheader()
        for pair in pair_rows:
            writer.writerow(
                {
                    "gap_id": pair["id"],
                    "revision": pair["revision"],
                    "evidence": derive_revision_evidence(pair),
                }
            )


def find_existing_result(
    task: dict,
    agent: str,
    out_dir: str = DEFAULT_RUN_DIR,
) -> dict | None:
    domain = task["domain"]
    task_id = task["task_id"]
    pattern = os.path.join(out_dir, f"{domain}_{task_id}_*_e2e_*_pairs.csv")
    for pairs_path in sorted(glob.glob(pattern), reverse=True):
        stem = pairs_path.removesuffix("_pairs.csv")
        gaps_path = stem + "_gaps.csv"
        revisions_path = stem + "_revisions.csv"
        if not (os.path.isfile(gaps_path) and os.path.isfile(revisions_path)):
            continue
        try:
            pair_rows = validate_pair_predictions(pairs_path)
            validate_e2e_predictions(gaps_path, revisions_path)
        except (OSError, ValueError):
            continue
        metrics = {
            "recovered_existing": True,
            "pair_count": len(pair_rows),
            "outputs": {
                "pairs": os.path.abspath(pairs_path),
                "gaps": os.path.abspath(gaps_path),
                "revisions": os.path.abspath(revisions_path),
            },
            "output_sha256": {
                "pairs": _sha256_file(pairs_path),
                "gaps": _sha256_file(gaps_path),
                "revisions": _sha256_file(revisions_path),
            },
        }
        log_file = stem + ".log"
        if os.path.isfile(log_file):
            metrics.update({
                "log_file": os.path.abspath(log_file),
                "log_bytes": os.path.getsize(log_file),
                "log_sha256": _sha256_file(log_file),
                **parse_agent_telemetry(log_file, agent),
            })
        return metrics
    return None


def has_existing_result(
    task: dict,
    agent: str,
    out_dir: str = DEFAULT_RUN_DIR,
) -> bool:
    return find_existing_result(task, agent, out_dir) is not None


def run_pair_first_prediction(
    task: dict,
    agent: str,
    env_dir: str,
    out_dir: str = DEFAULT_RUN_DIR,
    model=None,
    model_provider: str = CODEX_MODEL_PROVIDER,
    reasoning_effort: str = CODEX_REASONING_EFFORT,
    auth: str = "api_key",
    account_cli: str | None = None,
) -> dict:
    source_pairs = os.path.join(env_dir, PAIRS_OUTPUT_FILENAME)
    source_gaps = os.path.join(env_dir, GAPS_OUTPUT_FILENAME)
    source_revisions = os.path.join(env_dir, REVISIONS_OUTPUT_FILENAME)

    env_dir_name = os.path.basename(env_dir)
    dest_pairs = os.path.join(out_dir, f"{env_dir_name}_pairs.csv")
    dest_gaps = os.path.join(out_dir, f"{env_dir_name}_gaps.csv")
    dest_revisions = os.path.join(out_dir, f"{env_dir_name}_revisions.csv")
    log_file = os.path.join(out_dir, f"{env_dir_name}.log")

    prompt = build_pair_first_prompt(task, env_dir)
    agent_started = time.monotonic()
    with open(log_file, "w", encoding="utf-8") as log_handle:
        if agent in {"claude", "antigravity", "grok"}:
            if not model or not account_cli:
                raise ValueError(
                    f"{agent} requires a resolved model and account CLI"
                )
            collected_output = run_account_agent_prompt(
                agent,
                prompt,
                env_dir,
                model,
                reasoning_effort,
                account_cli,
                log_handle,
            )
        else:
            collected_output = run_agent_prompt(
                agent,
                prompt,
                task,
                env_dir,
                model=model,
                model_provider=model_provider,
                reasoning_effort=reasoning_effort,
                codex_auth=auth,
                log_file_handle=log_handle,
            )

    agent_duration_seconds = time.monotonic() - agent_started
    if not os.path.exists(source_pairs):
        recover_csv_from_output(collected_output, source_pairs, "id,")
    if not os.path.exists(source_pairs):
        raise FileNotFoundError(f"{PAIRS_OUTPUT_FILENAME} not found at {source_pairs}")

    pair_rows = validate_pair_predictions(source_pairs)
    write_derived_predictions(pair_rows, source_gaps, source_revisions)
    validate_e2e_predictions(source_gaps, source_revisions)

    shutil.copy2(source_pairs, dest_pairs)
    shutil.copy2(source_gaps, dest_gaps)
    shutil.copy2(source_revisions, dest_revisions)
    print(f"Copied predicted pairs to: {dest_pairs}", flush=True)
    print(f"Copied derived gaps to: {dest_gaps}", flush=True)
    print(f"Copied derived revisions to: {dest_revisions}", flush=True)
    print(f"Saved agent output to: {log_file}", flush=True)
    parsed = parse_agent_telemetry(log_file, agent)
    return {
        "agent_duration_seconds": agent_duration_seconds,
        "workspace": os.path.abspath(env_dir),
        "prompt_characters": len(prompt),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "prompt_template_sha256": hashlib.sha256(PAIR_FIRST_PROMPT_BASE.encode("utf-8")).hexdigest(),
        "pair_count": len(pair_rows),
        "outputs": {
            "pairs": os.path.abspath(dest_pairs),
            "gaps": os.path.abspath(dest_gaps),
            "revisions": os.path.abspath(dest_revisions),
        },
        "output_sha256": {
            "pairs": _sha256_file(dest_pairs),
            "gaps": _sha256_file(dest_gaps),
            "revisions": _sha256_file(dest_revisions),
        },
        "log_file": os.path.abspath(log_file),
        "log_bytes": os.path.getsize(log_file),
        "log_sha256": _sha256_file(log_file),
        **parsed,
    }


def write_task_telemetry(
    task: dict,
    agent: str,
    model,
    model_provider: str,
    reasoning_effort: str,
    auth: str,
    out_dir: str,
    started_at: str,
    started_monotonic: float,
    status: str,
    metrics: dict | None = None,
    error: str | None = None,
    provider_metadata: dict | None = None,
) -> dict:
    metrics = metrics or {}
    backend_metrics = metrics.get("backend_metrics", {})
    reported_cost = backend_metrics.get("reported_cost_usd")
    subscription_backed = agent in {"claude", "antigravity", "grok"} or auth == "chatgpt"
    openrouter_cost = (
        estimate_openrouter_cost(metrics.get("usage", {}), provider_metadata)
        if model_provider == "openrouter"
        else None
    )
    if openrouter_cost is not None:
        cost_payload = {
            "reported_usd": reported_cost,
            "billing_basis": "openrouter_api_estimate",
            "estimated_api_equivalent_usd": openrouter_cost["total_usd"],
            "estimation": openrouter_cost,
            "pricing_snapshot": provider_metadata,
            "note": openrouter_cost["note"],
        }
    else:
        cost_payload = {
            "reported_usd": reported_cost,
            "billing_basis": (
                "subscription_account" if subscription_backed else "api_key"
            ),
            "estimated_api_equivalent_usd": None,
            "note": (
                "Reported cost is retained verbatim, but is not treated as marginal "
                "spend for a subscription-backed account."
                if subscription_backed
                else "No price table is applied; use raw token fields with a dated price table."
            ),
        }
    attempt_id = started_at.replace(":", "").replace("+", "_")
    payload = {
        "schema_version": TELEMETRY_SCHEMA_VERSION,
        "task": {
            "domain": task["domain"],
            "task_id": str(task["task_id"]),
            "name": f"{task['domain']}_{task['task_id']}",
            "subdomain": task.get("subdomain"),
        },
        "configuration": {
            "agent": agent,
            "model": model,
            "model_provider": model_provider if agent == "codex" else None,
            "reasoning_effort": reasoning_effort,
            "authentication": (
                "account_subscription" if agent in {"claude", "antigravity", "grok"} else auth
            ),
        },
        "provider_metadata": provider_metadata,
        "status": status,
        "error": error,
        "started_at": started_at,
        "attempt_id": attempt_id,
        "finished_at": utc_now(),
        "runner_duration_seconds": time.monotonic() - started_monotonic,
        "cost": cost_payload,
        **metrics,
    }
    attempt_path = os.path.join(
        out_dir, "telemetry", "attempts", payload["task"]["name"],
        f"{attempt_id}.json",
    )
    _write_json_atomic(attempt_path, payload)
    _write_json_atomic(
        task_telemetry_path(out_dir, payload["task"]["name"]),
        payload,
    )
    return payload


def write_run_summary(out_dir: str, tasks: list[dict], configuration: dict) -> dict:
    records = []
    for task in tasks:
        task_name = f"{task['domain']}_{task['task_id']}"
        path = task_telemetry_path(out_dir, task_name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                records.append(json.load(handle))
        except (OSError, json.JSONDecodeError):
            continue

    usage_keys = (
        "input_tokens",
        "cached_input_tokens",
        "cache_creation_input_tokens",
        "output_tokens",
        "reasoning_tokens",
        "total_tokens",
    )
    activity_keys = (
        "tool_calls",
        "command_executions",
        "file_changes",
        "assistant_messages",
    )
    usage_totals = {}
    usage_coverage = {}
    for key in usage_keys:
        values = [
            record.get("usage", {}).get(key)
            for record in records
            if isinstance(record.get("usage", {}).get(key), int)
        ]
        usage_totals[key] = sum(values)
        usage_coverage[key] = len(values)

    numeric_reported_costs = [
        record.get("cost", {}).get("reported_usd")
        for record in records
        if isinstance(record.get("cost", {}).get("reported_usd"), (int, float))
    ]
    numeric_estimated_costs = [
        record.get("cost", {}).get("estimated_api_equivalent_usd")
        for record in records
        if isinstance(
            record.get("cost", {}).get("estimated_api_equivalent_usd"),
            (int, float),
        )
    ]
    summary = {
        "schema_version": TELEMETRY_SCHEMA_VERSION,
        "generated_at": utc_now(),
        "configuration": configuration,
        "selected_task_count": len(tasks),
        "telemetry_task_count": len(records),
        "status_counts": dict(Counter(record.get("status", "unknown") for record in records)),
        "totals": {
            "runner_duration_seconds": sum(
                record.get("runner_duration_seconds", 0) for record in records
            ),
            "agent_duration_seconds": sum(
                record.get("agent_duration_seconds", 0) for record in records
            ),
            "predicted_pairs": sum(record.get("pair_count", 0) for record in records),
            "activity": {
                key: sum(record.get("activity", {}).get(key, 0) for record in records)
                for key in activity_keys
            },
            "usage": usage_totals,
            "reported_cost_usd": sum(numeric_reported_costs),
            "estimated_api_equivalent_usd": sum(numeric_estimated_costs),
        },
        "coverage": {
            "usage_fields": usage_coverage,
            "reported_cost_tasks": len(numeric_reported_costs),
            "estimated_cost_tasks": len(numeric_estimated_costs),
        },
        "financial_cost_note": (
            "reported_cost_usd is backend reported. OpenRouter estimated cost uses "
            "its captured list-rate snapshot and excludes fixed request charges, "
            "tier overrides, and routed-endpoint price differences. Subscription "
            "runs do not have a normalized marginal cost."
        ),
    }
    _write_json_atomic(os.path.join(out_dir, "run_summary.json"), summary)

    fieldnames = [
        "task", "status", "agent", "model", "reasoning_effort",
        "runner_duration_seconds", "agent_duration_seconds", "pair_count",
        *activity_keys,
        *usage_keys, "reported_cost_usd", "estimated_api_equivalent_usd",
        "billing_basis", "log_file", "error",
    ]
    csv_path = os.path.join(out_dir, "run_telemetry.csv")
    os.makedirs(out_dir, exist_ok=True)
    temporary = f"{csv_path}.tmp-{os.getpid()}-{time.time_ns()}"
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in sorted(records, key=lambda value: value["task"]["name"]):
            config = record.get("configuration", {})
            usage = record.get("usage", {})
            writer.writerow({
                "task": record["task"]["name"],
                "estimated_api_equivalent_usd": record.get("cost", {}).get("estimated_api_equivalent_usd"),
                "status": record.get("status"),
                "agent": config.get("agent"),
                "model": config.get("model"),
                "reasoning_effort": config.get("reasoning_effort"),
                "runner_duration_seconds": record.get("runner_duration_seconds"),
                "agent_duration_seconds": record.get("agent_duration_seconds"),
                "pair_count": record.get("pair_count"),
                **{key: record.get("activity", {}).get(key) for key in activity_keys},
                **{key: usage.get(key) for key in usage_keys},
                "reported_cost_usd": record.get("cost", {}).get("reported_usd"),
                "billing_basis": record.get("cost", {}).get("billing_basis"),
                "log_file": record.get("log_file"),
                "error": record.get("error"),
            })
    os.replace(temporary, csv_path)
    return summary



def ensure_run_manifest(out_dir: str, identity: dict, metadata: dict | None = None) -> dict:
    path = os.path.join(out_dir, "run_manifest.json")
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as handle:
            existing = json.load(handle)
        existing_identity = existing.get("identity", {})
        existing_keys = set(existing_identity.get("selected_task_keys") or [])
        current_keys = set(identity.get("selected_task_keys") or [])
        if (
            current_keys.issubset(existing_keys)
            and existing_identity.get("prediction_schema") == identity.get("prediction_schema")
            and existing_identity.get("agent") == identity.get("agent")
        ):
            return existing
        if existing.get("identity") != identity:
            raise ValueError(
                f"{path} belongs to a different experiment configuration; "
                "use a distinct --output-name"
            )
        return existing
    manifest = {
        "schema_version": TELEMETRY_SCHEMA_VERSION,
        "created_at": utc_now(),
        "identity": identity,
        "metadata": metadata or {},
    }
    _write_json_atomic(path, manifest)
    return manifest


def process_task(
    task: dict,
    agent: str,
    out_dir: str = DEFAULT_RUN_DIR,
    delay: int = 0,
    model=None,
    model_provider: str = CODEX_MODEL_PROVIDER,
    reasoning_effort: str = CODEX_REASONING_EFFORT,
    auth: str = "api_key",
    overwrite: bool = False,
    account_cli: str | None = None,
    provider_metadata: dict | None = None,
) -> tuple[str, bool, str | None]:
    task_id = task["task_id"]
    domain = task["domain"]
    task_name = f"{domain}_{task_id}"
    started_at = utc_now()
    started_monotonic = time.monotonic()

    def record(status: str, metrics: dict | None = None, error: str | None = None) -> None:
        write_task_telemetry(
            task,
            agent,
            model,
            model_provider,
            reasoning_effort,
            auth,
            out_dir,
            started_at,
            started_monotonic,
            status,
            metrics,
            error,
            provider_metadata=provider_metadata,
        )

    print(f"\n{'=' * 60}", flush=True)
    print(f"Processing pair-first prediction task {task_name}", flush=True)
    print(f"{'=' * 60}", flush=True)

    existing_result = None if overwrite else find_existing_result(task, agent, out_dir)
    if existing_result is not None and not overwrite:
        print(f"Skipping {task_name}: existing pair-first prediction found in {out_dir}", flush=True)
        if not os.path.isfile(task_telemetry_path(out_dir, task_name)):
            record("success", metrics=existing_result)
        return (task_name, True, "skipped: existing result")

    if not validate_task_environment(task):
        record("failed", error="validation error")
        return (task_name, False, "validation error")

    env_dir = None
    try:
        # Check the proposal before extracting a potentially large environment.
        if not get_initial_rfc(task).strip():
            raise ValueError("Initial RFC is empty")
        env_dir = setup_environment(task, f"{agent}_prediction", out_dir)
        metrics = run_pair_first_prediction(
            task,
            agent,
            env_dir,
            out_dir,
            model=model,
            model_provider=model_provider,
            reasoning_effort=reasoning_effort,
            auth=auth,
            account_cli=account_cli,
        )
        record("success", metrics=metrics)
        result = (task_name, True, None)
    except Exception as exc:
        print(f"Error: {exc}", flush=True)
        metrics = {"workspace": os.path.abspath(env_dir)} if env_dir else {}
        log_file = os.path.join(out_dir, f"{os.path.basename(env_dir)}.log") if env_dir else ""
        if os.path.isfile(log_file):
            metrics = {
                **metrics,
                "log_file": os.path.abspath(log_file),
                "log_bytes": os.path.getsize(log_file),
                "log_sha256": _sha256_file(log_file),
                **parse_agent_telemetry(log_file, agent),
            }
        record("failed", metrics=metrics, error=str(exc))
        result = (task_name, False, str(exc))

    if delay > 0:
        print(f"Sleeping for {delay} seconds after {task_name}", flush=True)
        time.sleep(delay)

    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run pair-first RFC gap and revision predictions."
    )
    parser.add_argument(
        "tasks_file",
        nargs="+",
        help="One or more JSON files containing tasks",
    )
    parser.add_argument("--task-id", dest="task_id", type=str, nargs="+", help="List of task IDs to run")
    parser.add_argument(
        "--domain",
        type=str,
        nargs="+",
        help="Optional list of domains to run, e.g. kubernetes react",
    )
    parser.add_argument(
        "--agent",
        type=str,
        required=True,
        choices=["codex", "claude", "antigravity", "grok"],
        help="Agent to use for the pair-first prediction",
    )
    parser.add_argument("-n", "--workers", type=int, default=1, help="Parallel workers")
    parser.add_argument(
        "--output-name",
        type=parse_output_name,
        default="predictions",
        help="Optional run label; the timestamp and runs/ path are added automatically",
    )
    parser.add_argument("--delay", type=int, default=0, help="Delay in seconds after each task")
    parser.add_argument("--env-file", type=str, default=".env", help="Optional .env file")
    parser.add_argument("--model", type=str, default=None, help="Model override for the agent")
    parser.add_argument("--claude-cli", default=None)
    parser.add_argument("--antigravity-cli", default=None)
    parser.add_argument("--grok-cli", default=None)
    parser.add_argument(
        "--model-provider",
        type=str,
        default=CODEX_MODEL_PROVIDER,
        choices=["openai", "openrouter"],
        help="Model provider for the Codex harness",
    )
    parser.add_argument(
        "--reasoning-effort",
        type=str,
        default=CODEX_REASONING_EFFORT,
        help="Reasoning effort passed through to the selected agent CLI",
    )
    parser.add_argument(
        "--auth",
        choices=["api_key", "chatgpt"],
        default="api_key",
        help="Codex-only authentication: API key or existing ChatGPT login",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Run even when a matching output CSV pair already exists",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print selected tasks without running agents",
    )

    args = parser.parse_args()
    args.out_dir = build_run_directory(args.output_name)
    if args.auth == "api_key" and args.agent == "codex":
        load_dotenv(args.env_file)
    if args.model_provider != "openai" and args.agent != "codex":
        parser.error("--model-provider is only supported with Codex agents")
    if args.auth == "chatgpt" and args.agent != "codex":
        parser.error("--auth chatgpt requires --agent codex")
    if args.auth == "chatgpt" and args.model_provider != "openai":
        parser.error("--auth chatgpt requires --model-provider openai")
    args.provider_metadata = None
    if args.model_provider == "openrouter":
        if not args.model:
            parser.error(
                "--model is required with --model-provider openrouter; use the "
                "full OpenRouter author/slug identifier"
            )
        openrouter_api_key = os.environ.get("OPENROUTER_API_KEY")
        if not openrouter_api_key:
            parser.error(
                "OPENROUTER_API_KEY is required with --model-provider openrouter"
            )
        openrouter_base_url = os.environ.get(
            "OPENROUTER_BASE_URL", OPENROUTER_BASE_URL
        )
        try:
            args.provider_metadata = fetch_openrouter_model_metadata(
                args.model,
                openrouter_api_key,
                openrouter_base_url,
            )
        except (RuntimeError, ValueError) as exc:
            parser.error(str(exc))
        supported_parameters = set(
            args.provider_metadata.get("supported_parameters") or []
        )
        if (
            args.reasoning_effort.lower() not in {"none", "off"}
            and "reasoning" not in supported_parameters
        ):
            parser.error(
                f"OpenRouter model {args.model!r} does not advertise the "
                "'reasoning' parameter; rerun with --reasoning-effort none"
            )
        print(
            "OpenRouter preflight passed: "
            f"{args.provider_metadata.get('id') or args.model}; "
            f"context={args.provider_metadata.get('context_length')}; "
            "tools=supported",
            flush=True,
        )
    args.account_cli = None
    if args.agent == "claude":
        args.model = args.model or DEFAULT_CLAUDE_MODEL
        args.account_cli = find_claude_cli(args.claude_cli)
        claude_env = claude_subscription_env()
        check_claude_subscription(args.account_cli, claude_env)
    elif args.agent == "antigravity":
        args.model = args.model or DEFAULT_ANTIGRAVITY_MODEL
        args.account_cli = find_antigravity_cli(args.antigravity_cli)
        antigravity_env = antigravity_account_env()
        check_antigravity_model(args.account_cli, args.model, antigravity_env)
    elif args.agent == "grok":
        args.model = args.model or DEFAULT_GROK_MODEL
        args.account_cli = find_grok_cli(args.grok_cli)
        grok_env = grok_subscription_env()
        check_grok_model(args.account_cli, args.model, grok_env)
    elif args.agent == "codex":
        args.model = args.model or CODEX_MODEL

    tasks = []
    seen_task_keys = set()
    for tasks_file in args.tasks_file:
        with open(tasks_file, "r", encoding="utf-8") as f:
            loaded_tasks = json.load(f)
        if not isinstance(loaded_tasks, list):
            parser.error(f"{tasks_file} must contain a JSON array of tasks")
        for task in loaded_tasks:
            key = (task["domain"], str(task["task_id"]))
            if key in seen_task_keys:
                continue
            seen_task_keys.add(key)
            tasks.append(task)

    if args.task_id:
        requested_task_ids = {str(task_id) for task_id in args.task_id}
        tasks = [task for task in tasks if str(task["task_id"]) in requested_task_ids]
    if args.domain:
        requested_domains = set(args.domain)
        tasks = [task for task in tasks if task["domain"] in requested_domains]

    if not tasks:
        parser.error("No tasks matched the supplied manifests and filters")

    print(f"Running {len(tasks)} pair-first prediction task(s)", flush=True)

    print(f"Agent: {args.agent}; model: {args.model or 'default'}; effort: {args.reasoning_effort}", flush=True)
    if args.dry_run:
        failures = []
        for task in tasks:
            task_name = f"{task['domain']}_{task['task_id']}"
            valid = validate_task_environment(task)
            try:
                initial_rfc = get_initial_rfc(task)
                if not initial_rfc.strip():
                    raise ValueError("initial RFC is empty")
            except (OSError, ValueError) as exc:
                print(f"[failed] {task_name}: {exc}", flush=True)
                valid = False
            if valid:
                print(f"[ok] {task_name}: pair budget=unlimited", flush=True)
            else:
                failures.append(task_name)
        if failures:
            print(
                f"Preflight failed for {len(failures)} task(s): "
                + ", ".join(failures),
                flush=True,
            )
            return 1
        print(f"Preflight passed for all {len(tasks)} task(s)", flush=True)
        return 0
    task_manifest_sha256 = {
        os.path.abspath(path): _sha256_file(path) for path in args.tasks_file
    }
    selected_tasks_json = json.dumps(tasks, sort_keys=True, separators=(",", ":"))
    provider_model_identity = None
    if args.provider_metadata:
        provider_model_identity = {
            key: args.provider_metadata.get(key)
            for key in (
                "provider",
                "base_url",
                "requested_model",
                "id",
                "canonical_slug",
            )
        }
    identity = {
        "agent": args.agent,
        "model": args.model,
        "model_provider": (
            args.model_provider if args.agent == "codex" else None
        ),
        "reasoning_effort": args.reasoning_effort,
        "authentication": (
            "account_subscription"
            if args.agent in {"claude", "antigravity", "grok"}
            else args.auth
        ),
        "task_manifest_sha256": task_manifest_sha256,
        "selected_tasks_sha256": hashlib.sha256(
            selected_tasks_json.encode("utf-8")
        ).hexdigest(),
        "selected_task_keys": [
            f"{task['domain']}_{task['task_id']}" for task in tasks
        ],
        "prediction_schema": "pair-first-v1",
        "provider_model": provider_model_identity,
    }
    try:
        ensure_run_manifest(
            args.out_dir,
            identity,
            metadata={"provider_metadata": args.provider_metadata},
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    run_configuration = {
        **identity,
        "workers": args.workers,
        "output_directory": os.path.abspath(args.out_dir),
        "runner_sha256": _sha256_file(__file__),
        "provider_metadata": args.provider_metadata,
    }

    failed_tasks = []
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {
            executor.submit(
                process_task,
                task,
                args.agent,
                args.out_dir,
                args.delay,
                args.model,
                args.model_provider,
                args.reasoning_effort,
                args.auth,
                args.overwrite,
                args.account_cli,
                args.provider_metadata,
            ): task
            for task in tasks
        }
        for future in as_completed(futures):
            task = futures[future]
            task_name = f"{task['domain']}_{task['task_id']}"
            try:
                _, success, error = future.result()
                if success:
                    print(f"[ok] {task_name}", flush=True)
                else:
                    print(f"[failed] {task_name}: {error}", flush=True)
                    failed_tasks.append(task_name)
            except Exception as exc:
                print(f"[failed] {task_name}: {exc}", flush=True)
                traceback.print_exc()
                failed_tasks.append(task_name)
            write_run_summary(args.out_dir, tasks, run_configuration)

    if failed_tasks:
        print(
            f"Pair-first prediction failed for {len(failed_tasks)} task(s): "
            + ", ".join(failed_tasks),
            flush=True,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
