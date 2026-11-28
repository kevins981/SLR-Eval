"""Runtime helpers for preparing a task workspace from its prebuilt archive.

Extracted from the environment builder: Git history pruning and the cutoff
filtering applied to the GitHub discussion exports shipped to the agent.
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import urlparse

HELPER = Path(__file__).with_name('get_gh_history.py')


# Domain-specific layout and historical discussion selection. Git preparation
# and packaging are shared; Python's former repair pass is now common pruning.
DOMAINS = {
    'kubernetes': dict(code='kubernetes/kubernetes', context='kubernetes/enhancements',
                       folder='rfcs', kinds=('issues', 'prs')),
    'react': dict(code='facebook/react', context='reactjs/rfcs',
                  folder='rfcs', kinds=('issues', 'prs')),
    'rust': dict(code='rust-lang/rust', context='rust-lang/rfcs',
                 folder='rfcs', kinds=('issues', 'prs')),
    'tvm': dict(code='apache/tvm', context='apache/tvm-rfcs',
                folder='rfcs', kinds=('prs',)),
    'vllm': dict(code='vllm-project/vllm', context=None,
                 folder='vllm', kinds=('issues',), label='RFC'),
    'python_peps': dict(code='python/cpython', context='python/peps',
                        folder='peps', kinds=('issues', 'prs')),
    'linux': dict(code='torvalds/linux', context=None, folder=None, kinds=()),
}


def excluded_discussion(task: dict) -> int | None:
    """PEP numbers and Linux task names are not GitHub discussion numbers."""
    profile = DOMAINS[task['domain']]
    url = urlparse(task.get('spec_discussion_thread', ''))
    parts = url.path.strip('/').split('/')
    repo = profile['context'] or profile['code']
    if url.netloc == 'github.com' and len(parts) == 4 and '/'.join(parts[:2]) == repo and parts[2] in ('issues', 'pull'):
        return int(parts[3])
    return None


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(['git', '-C', str(repo), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode:
        raise RuntimeError(f'Git {args[0]} failed in {repo}: {result.stderr.strip()}\n{result.stdout.strip()}')
    return result.stdout.strip()


def timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError(f'Timestamp needs a timezone: {value}')
    return parsed


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write('\n')
    os.replace(temporary, path)


def repositories(task: dict):
    yield task['domain'], task['codebase_git'], task['base_commit']
    for context in task.get('additional_context', []):
        yield context['name'], context['github_link'], context['base_commit']


def prune_git_history(repo: Path) -> str:
    """Keep HEAD ancestry only; operate on an independent repository copy."""
    selected = git(repo, 'rev-parse', 'HEAD')
    for remote in git(repo, 'remote').splitlines():
        git(repo, 'remote', 'remove', remote)
    for ref in git(repo, 'for-each-ref', '--format=%(refname)').splitlines():
        git(repo, 'update-ref', '-d', ref)
    git(repo, 'checkout', '-b', 'main', selected)
    git(repo, 'reflog', 'expire', '--expire=now', '--all')
    # Drop unreachable objects from old packs as well as loose objects.
    git(repo, 'repack', '-ad')
    git(repo, 'prune', '--expire=now')
    # Local clones may copy a commit-graph indexing now-removed commits.
    (repo / '.git/objects/info/commit-graph').unlink(missing_ok=True)
    shutil.rmtree(repo / '.git/objects/info/commit-graphs', ignore_errors=True)
    for name_to_remove in ('logs', 'hooks'):
        shutil.rmtree(repo / '.git' / name_to_remove, ignore_errors=True)
    for filename in ('ORIG_HEAD', 'FETCH_HEAD'):
        (repo / '.git' / filename).unlink(missing_ok=True)
    return selected


def filter_history(records: list, cutoff: datetime, target_id: int | None) -> list:
    """Exclude later snapshots and target discussion, keeping only historical comments.

    Unknown comment edit times in legacy exports remain a documented limitation.
    Missing creation dates are excluded; known later comment edits are excluded.
    """
    result = []
    for original in records:
        if original['number'] == target_id:
            continue
        if not original.get('created_at') or not original.get('updated_at'):
            continue
        if any(original.get(key) and timestamp(original[key]) > cutoff
               for key in ('created_at', 'updated_at', 'closed_at', 'merged_at')):
            continue
        row = dict(original)
        row.pop('review_comments', None)
        row['comments'] = [c for c in row.get('comments', [])
                           if c.get('created_at') and timestamp(c['created_at']) <= cutoff
                           and (not c.get('updated_at') or timestamp(c['updated_at']) <= cutoff)]
        result.append(row)
    return result


def step_04_install_history(task: dict, root: Path, history: dict):
    """Install only each domain's historical discussion types at its expected location."""
    profile = DOMAINS[task['domain']]
    if not profile['kinds']:
        print('  Linux: code and Git history only; no discussion export', flush=True)
        return
    destination = root / profile['folder']
    cutoff = timestamp(task['cutoff_date'])
    for kind in profile['kinds']:
        records = history[kind]
        selected = [r for r in records if not profile.get('label') or profile['label'] in r.get('labels', [])]
        filtered = filter_history(selected, cutoff, excluded_discussion(task))
        write_json(destination / '.github' / f'github_{kind}.json', filtered)
        unknown = sum(not c.get('updated_at') for r in filtered for c in r['comments'])
        print(f'  {kind}: {len(records)} -> {len(filtered)}; '
              f'{unknown} comments lack edit timestamps', flush=True)
    # Keep the runtime filename expected by existing agent instructions.
    shutil.copyfile(HELPER, destination / 'get_gh_history.py')
