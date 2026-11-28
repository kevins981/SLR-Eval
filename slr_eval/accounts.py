"""Shared account-backed agent CLI discovery and preflight checks."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent


def find_claude_cli(override: str | None) -> str:
    if override:
        return override
    local_cli = REPO_ROOT / "node_modules/.bin/claude"
    if local_cli.exists():
        return str(local_cli)
    installed = shutil.which("claude")
    return installed or "claude"


def find_antigravity_cli(override: str | None) -> str:
    if override:
        return override
    installed = shutil.which("agy")
    return installed or "agy"


def find_grok_cli(override: str | None) -> str:
    if override:
        return override
    installed = shutil.which("grok")
    return installed or str(Path.home() / ".grok/bin/grok")


def codex_chatgpt_env() -> dict[str, str]:
    """Use the stored ChatGPT login without API-key overrides."""
    env = dict(os.environ)
    for name in ("CODEX_API_KEY", "OPENAI_API_KEY"):
        env.pop(name, None)
    return env


def grok_subscription_env() -> dict[str, str]:
    """Use the stored Grok login without API-key overrides."""
    env = dict(os.environ)
    for name in ("XAI_API_KEY", "GROK_DEPLOYMENT_KEY"):
        env.pop(name, None)
    return env


def claude_subscription_env() -> dict[str, str]:
    """Use the stored Claude.ai login without API/cloud-provider overrides."""
    env = dict(os.environ)
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_BEDROCK_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_VERTEX",
    ):
        env.pop(name, None)
    return env


def antigravity_account_env() -> dict[str, str]:
    """Use the stored Google login without API-key or Vertex overrides."""
    env = dict(os.environ)
    for name in (
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
        "VERTEX_AI_PROJECT",
        "VERTEX_AI_LOCATION",
    ):
        env.pop(name, None)
    return env


def check_claude_subscription(claude_cli: str, env: dict[str, str]) -> None:
    result = subprocess.run(
        [claude_cli, "auth", "status", "--json"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    status = (result.stdout or result.stderr).strip()
    if result.returncode:
        raise RuntimeError(
            "Unable to verify Claude authentication. Run Claude Code and use "
            f"`/login` to select the Claude.ai subscription. Status: "
            f"{status or 'unknown'}"
        )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Claude auth status was not valid JSON: {status}") from exc
    if (
        payload.get("loggedIn") is not True
        or payload.get("authMethod") != "claude.ai"
        or not payload.get("subscriptionType")
    ):
        raise RuntimeError(
            "Claude CLI is not using a Claude.ai subscription. Run Claude Code, "
            "use `/login`, and select the Pro/Max subscription account. "
            f"authMethod={payload.get('authMethod')!r}, "
            f"subscriptionType={payload.get('subscriptionType')!r}"
        )


def check_antigravity_model(
    antigravity_cli: str,
    model: str,
    env: dict[str, str],
) -> None:
    result = subprocess.run(
        [antigravity_cli, "models"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    output = (result.stdout or result.stderr).strip()
    if result.returncode:
        raise RuntimeError(
            "Unable to query Antigravity models. Run `agy` and complete Google "
            f"sign-in. Output: {output or 'unknown'}"
        )
    offered_models = {
        line.split(maxsplit=1)[0]
        for line in result.stdout.splitlines()
        if line.strip()
    }
    if model not in offered_models:
        raise RuntimeError(
            f"Antigravity model {model!r} is not available. Available models: "
            f"{', '.join(sorted(offered_models)) or 'none'}"
        )


def check_grok_model(
    grok_cli: str,
    model: str,
    env: dict[str, str],
) -> None:
    result = subprocess.run(
        [grok_cli, "models"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    output = (result.stdout or result.stderr).strip()
    if result.returncode:
        raise RuntimeError(
            "Unable to query Grok models. Run `grok login --device-auth` to "
            f"authenticate. Output: {output or 'unknown'}"
        )
    offered_models = set()
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.startswith(("*", "-")):
            offered_models.add(line.lstrip("*- ").split()[0])
    if offered_models and model not in offered_models:
        print(
            f"Warning: Grok model {model!r} was not in listed models: "
            f"{', '.join(sorted(offered_models))}",
            flush=True,
        )

