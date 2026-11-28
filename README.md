# SLR-Eval

SLR-Eval evaluates whether a coding agent can review an initial RFC or design
proposal like an experienced maintainer: identify its deficiencies and propose
concrete revisions, using only the project code, Git history, and discussions
available before the proposal was reviewed.

The benchmark has 58 tasks from seven projects: Kubernetes, React, Rust, Apache
TVM, vLLM, CPython (PEPs), and Linux. Each task provides an initial proposal, a
prebuilt workspace archive with the project frozen at the task cutoff, and a
weighted rubric derived from the real review discussion. That discussion is not
given to the agent.

## Requirements

- Linux, Python 3.10+ (standard library only; nothing to `pip install`), Git.
- To **re-score saved results**: nothing else.
- To **run new predictions**: the task archives (below) and the CLI of the agent
  under test.
- To **judge new predictions**: the judge CLIs (Codex, Claude Code, Antigravity).

| Agent | Executable | Authentication used by the scripts |
|---|---|---|
| Codex | `codex` (or `CODEX_CLI`) | API key, or `--auth chatgpt` for a stored ChatGPT login. Judging uses the stored ChatGPT login. |
| Claude Code | `claude` | Stored Claude.ai subscription login. |
| Gemini through Antigravity | `agy` | Stored Google login. |
| Grok | `grok` | Stored subscription login. |

Codex predictions can also use OpenRouter (`--model-provider openrouter`,
an explicit `--model`, and `OPENROUTER_API_KEY`).

## Quick start: reproduce the reported scores

Saved predictions and all judge trials for 23 model configurations are in
`runs/canonical_runs/`. Re-score one from its saved judgments without any model
calls:

```bash
python run_evaluation.py --predictions-dir runs/canonical_runs/gpt-6-astra-high --score-only
cat runs/canonical_runs/gpt-6-astra-high/evaluation/standard/scores/summary.json
```

## Task archives

Each task runs in a workspace extracted from a prebuilt archive (about 69 GB in
total; the Linux tasks are 2.5–9 GB each). The archives are hosted on Hugging
Face at [kevinsong981/SLR-Eval-envs](https://huggingface.co/datasets/kevinsong981/SLR-Eval-envs)
in the layout the scripts expect, `envs/<domain>/<domain>_<task_id>.tar.gz`.
Download with the Hugging Face CLI (`pip install huggingface_hub`):

```bash
# All tasks
hf download kevinsong981/SLR-Eval-envs --type dataset --local-dir envs
# One domain, or one task
hf download kevinsong981/SLR-Eval-envs --type dataset --local-dir envs --include "react/*"
hf download kevinsong981/SLR-Eval-envs --type dataset --local-dir envs --include "vllm/vllm_2614.tar.gz"
```

To try the pipeline on one small task with Claude Code:

```bash
python run_predictions.py dataset/tasks.json --domain vllm --task-id 2614 \
  --agent claude --model claude-haiku-5-5 --reasoning-effort low --output-name smoke
python run_evaluation.py --predictions-dir runs/<timestamp>_smoke \
  --task vllm_2614 --judges claude --trials 1
```

Each archive contains one `<domain>_<task_id>/` folder holding the project
repository at the task's base commit (Git history pruned to that commit's
ancestry) and, for domains with GitHub discussions, cutoff-filtered issue/PR
exports plus an offline query tool (`get_gh_history.py`). Linux tasks contain
code and Git history only.

Before every run, `run_predictions.py` extracts a private copy of the archive,
verifies the selected commits are not later than the cutoff, prunes all other
Git history, and re-filters the discussion exports. Archives are never modified.

## Run predictions

```bash
python run_predictions.py dataset/tasks.json \
  --agent codex --auth chatgpt \
  --model <model> --reasoning-effort medium \
  --output-name my_experiment -n 8
```

Useful options: `--domain`, `--task-id` to select tasks, `--dry-run` to check
inputs and archives without launching agents, and `--help` for the full list.

Each task is one agent session. The prompt contains the initial proposal and
instructions for exploring the local code and history; it never contains the
rubric or the review discussion. The agent writes `predicted_pairs.csv` with
columns `id,subject,deficiency,revision,evidence`, where every row pairs one
deficiency with the revision that addresses it. There is no cap on the number
of rows. Separate `_gaps.csv` and `_revisions.csv` views are derived from it.

Output goes to `runs/MMDDYYYY_HHMMSS_<output-name>/`.

> **Isolation.** The prompt forbids internet access and leaving the workspace,
> but the scripts do not enforce this (in particular, the Codex path bypasses
> the Codex CLI sandbox). Run agents inside a container or VM without network
> access and without access to this repository, or the rubrics could leak to
> the agent.

## Evaluate predictions

```bash
# Three trials each of GPT, Claude, and Gemini judges, then scoring.
python run_evaluation.py --predictions-dir runs/<run>

# A subset of tasks / judges.
python run_evaluation.py --predictions-dir runs/<run> --task react_6 --judges gpt --trials 3

# Re-score saved judgments; no model calls.
python run_evaluation.py --predictions-dir runs/<run> --score-only
```

The default judges are GPT-6.1 Sol (Codex), Claude Opus 5.5 (Claude Code), and
Gemini 3.8 Flash (Antigravity), each at medium reasoning effort, three trials
each. Each judge sees only the flat rubric (`rubric.json`) and the complete
`*_pairs.csv`, and returns a verdict per rubric item without using tools.
Deficiency items are judged on `subject` and `deficiency`; revision items on
`revision`. Evidence cannot substitute for missing prediction content.

Without `--task`, every task needs exactly one `*_pairs.csv` in the run folder.
The saved `config.json` fixes tasks, judges, and trials; re-running resumes
missing trials and checks input hashes before reusing results. Use a new
`--output-dir` for a different judge configuration.

### Scoring

- Each rubric item scores 1 if satisfied, otherwise 0. The item's consensus
  score is the median over all nine trials (5 of 9 votes needed for credit).
- `rubric_tree.json` arranges items in a tree with sibling-relative weights;
  each parent is the weighted mean of its children, and the root is the task
  score.
- The overall score is the unweighted mean over tasks.
- `--mode contradiction_penalty --score-only` re-scores the same judgments with
  `CONTRADICTED` verdicts counted as −1.

Outputs:

```text
<run>/evaluation/standard/
  config.json
  judgments/<task>/<judge>/trial_NN/{judgment.json, usage.json, events.jsonl}
  scores/{criterion_scores.csv, task_scores.csv, summary.json}
```

## Repository layout

```text
run_predictions.py          prediction CLI
run_evaluation.py           judging and scoring CLI
slr_eval/                   agent launchers, prompts, workspace preparation
dataset/
  tasks.json                task metadata (repositories, commits, cutoff dates)
  tasks/<domain>/<task>/
    initial_rfc.md          the proposal given to the agent
    rubric.json             flat rubric items sent to the judges
    rubric_tree.json        weighted rubric tree used for scoring
  github_history/<domain>/  unfiltered GitHub exports (fallback if an archive
                            lacks its embedded export; never given to agents directly)
envs/                       task archives (download separately)
runs/canonical_runs/<model>/
  *_pairs.csv               predictions (+ derived *_gaps.csv, *_revisions.csv)
  run_manifest.json         model ID, harness, reasoning effort, task selection
  run_telemetry.csv         per-task tokens, cost, and duration where available
  evaluation/standard/      nine judge trials per task and scores
```

Paths in saved run metadata are relative to the original execution location.
