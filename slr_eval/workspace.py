"""Cutoff-safe prediction workspace preparation."""

from __future__ import annotations

import os
import json
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

from .environment import (
    DOMAINS, git, prune_git_history, repositories, step_04_install_history, timestamp,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

def load_dotenv(dotenv_path: str = ".env") -> None:
    """Load simple KEY=VALUE pairs from a .env file into os.environ."""
    path = Path(dotenv_path)
    if not path.exists():
        return

    print(f"Loading environment variables from {path}", flush=True)
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if not key:
                continue
            if (value.startswith('"') and value.endswith('"')) or (
                value.startswith("'") and value.endswith("'")
            ):
                value = value[1:-1]
            # Preserve existing environment variables, but allow .env to fill missing ones.
            os.environ.setdefault(key, value)

def workspace_agent_env(env_dir: str, base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return an agent environment that prevents Git discovery above env_dir."""
    env = dict(os.environ if base_env is None else base_env)
    # Git still examines parents when the starting directory itself is listed
    # as a ceiling. Listing the workspace's parent makes the workspace the
    # highest directory Git is allowed to inspect.
    workspace = os.path.abspath(env_dir)
    env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(workspace)
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    return env


def validate_task_environment(task, base_dir=None):
    """Check the archive required by setup_environment, without extracting it."""
    root = Path(base_dir) if base_dir is not None else REPO_ROOT
    archive = root / "envs" / task["domain"] / f"{task['domain']}_{task['task_id']}.tar.gz"
    if archive.is_file():
        return True
    print(f"Error: Environment archive not found: {archive}", flush=True)
    return False


def sanitize_workspace_git_repos(workspace_dir: str, task: dict) -> None:
    """Verify selected HEADs, then prune only the extracted repositories."""
    root = Path(workspace_dir).resolve()
    selected = []
    for name, _, commit in repositories(task):
        repo = root / name
        git_dir = repo / ".git"
        if repo.is_symlink() or not git_dir.is_dir() or git_dir.is_symlink():
            raise ValueError(f"Expected an independent Git repository at {repo}")
        if (git_dir / "objects/info/alternates").exists():
            raise ValueError(f"{name}: shared Git object storage is not supported")
        if (git_dir / "shallow").exists() or any((git_dir / "objects/pack").glob("*.promisor")):
            raise ValueError(f"{name}: incomplete Git history; rebuild the archive with full history")
        head = git(repo, "rev-parse", "HEAD")
        if head != git(repo, "rev-parse", f"{commit}^{{commit}}"):
            raise ValueError(f"{name}: archive HEAD does not match task commit {commit}")
        if timestamp(git(repo, "show", "-s", "--format=%cI", "HEAD")) > timestamp(task["cutoff_date"]):
            raise ValueError(f"{name}: selected commit is after the cutoff")
        selected.append(repo)
    for repo in selected:
        print(f"Preparing Git history: {repo.name}", flush=True)
        prune_git_history(repo)


def ensure_workspace_tooling(workspace_dir: str, task: dict) -> None:
    """Filter embedded history, or fill missing exports from the master cache."""
    root = Path(workspace_dir)
    profile = DOMAINS[task["domain"]]
    history = {}
    destination = root / profile["folder"] if profile["folder"] else None
    if destination is not None:
        if not destination.is_dir():
            raise FileNotFoundError(f"Missing history repository: {destination}")
        for kind in profile["kinds"]:
            embedded = destination / ".github" / f"github_{kind}.json"
            master = (REPO_ROOT / "dataset" / "github_history"
                      / task["domain"] / f"{kind}.json")
            source = embedded if embedded.is_file() else master
            history[kind] = json.loads(source.read_text(encoding="utf-8"))
        # Same label selection, target exclusion, and cutoff rules as the builder.
        step_04_install_history(task, root, history)

    # Remove redundant history copies from outside the documented access folder.
    # Source code repositories can contain unrelated .github workflow files.
    for folder in [root, *[p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")]]:
        for kind in ("issues", "prs"):
            if folder != destination or kind not in profile["kinds"]:
                (folder / ".github" / f"github_{kind}.json").unlink(missing_ok=True)
        if folder != destination:
            (folder / "get_gh_history.py").unlink(missing_ok=True)

    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    python_link = bin_dir / "python"
    if not python_link.exists():
        python_link.unlink(missing_ok=True)
        python_link.symlink_to(shutil.which("python3") or "/usr/bin/python3")

    if destination is not None:
        for kind in profile["kinds"]:
            result = subprocess.run([
                str(python_link), str(destination / "get_gh_history.py"),
                "issue" if kind == "issues" else "pr", "--keyword", "",
            ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            records = json.loads((destination / ".github" / f"github_{kind}.json").read_text())
            # The helper reports no matches with exit 1 for a valid empty export.
            expected = 0 if records else 1
            if result.returncode != expected or (not records and "No " not in result.stderr):
                raise RuntimeError(f"Offline {kind} query failed: {result.stderr.strip()}")


def setup_environment(task, agent, out_dir="runs"):
    """Extract and prepare a private run copy; never modify the source archive."""
    domain = task["domain"]
    task_id = task["task_id"]
    archive = REPO_ROOT / "envs" / domain / f"{domain}_{task_id}.tar.gz"
    if not archive.is_file():
        raise FileNotFoundError(f"Environment archive not found: {archive}")
    output = Path(out_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    destination = output / f"{domain}_{task_id}_{agent}_{stamp}"
    print(f"Extracting {archive} to {destination}", flush=True)
    with tempfile.TemporaryDirectory(prefix=f".extract_{domain}_{task_id}_", dir=output) as tmp:
        root = Path(tmp)
        with tarfile.open(archive, "r:gz") as tar:
            tar.extractall(path=root, filter="data")
        extracted = root / f"{domain}_{task_id}"
        if not extracted.is_dir():
            # Some existing archives place the repositories directly at root.
            if not all((root / name / ".git").is_dir() for name, _, _ in repositories(task)):
                raise FileNotFoundError(f"Expected task repositories not found in {archive}")
            extracted = root
        sanitize_workspace_git_repos(str(extracted), task)
        ensure_workspace_tooling(str(extracted), task)
        os.rename(extracted, destination)
    return str(destination)
