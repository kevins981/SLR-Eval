#!/usr/bin/env python3
"""Judge paired predictions and score finalized rubric trees.

Default: three trials each of GPT, Claude, and Gemini. --score-only makes no
model calls. --mode contradiction_penalty rescores standard verdicts.
See README.md for inputs, outputs, and aggregation.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
import statistics
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from slr_eval.accounts import (codex_chatgpt_env, claude_subscription_env,
    antigravity_account_env, find_claude_cli, find_antigravity_cli,
    check_claude_subscription, check_antigravity_model)
from slr_eval.prompts import CODEX_CLI

ROOT = Path(__file__).resolve().parent
JUDGMENT_VERSION = "pairfirst_rubric_judgment_v1"
JUDGES = {
    "gpt": {"name": "gpt-6.1-sol", "model": "gpt-6.1-sol", "agent": "codex", "effort": "medium"},
    "claude": {"name": "claude-opus-5.5", "model": "claude-opus-5-5", "agent": "claude", "effort": "medium"},
    "gemini": {"name": "gemini-3.8-flash", "model": "gemini-3.8-flash-medium", "agent": "antigravity", "effort": "medium"},
}
RELATIONSHIPS = {"SATISFIED": "SUPPORTS", "PARTIAL_OR_INCOMPLETE": "PARTIAL",
    "CONTRADICTED": "CONTRADICTS", "RELATED_BUT_NOT_SATISFIED": "RELATED"}


def read_json(path):
    return json.loads(path.read_text())


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(path)


def extract_json_payload(text):
    text = text.strip()
    if text.startswith("```"):
        text = "\n".join(text.splitlines()[1:-1])
    return json.loads(text)

COMPACT_JUDGE_INSTRUCTIONS = """You are the independent binary rubric judge for SLR-Eval.

Evaluate every rubric item exactly once against the supplied pair-first
predictions. The rubric item is the authoritative credit target.

Rules:
- For gap_identification, the prediction's subject/deficiency must identify the
  required original gap. A correct revision cannot compensate for a missing gap.
- For revision, the prediction's revision must state the required concrete
  resolution for the same issue. A correct gap cannot compensate for a vague or
  incompatible revision.
- Semantic equivalence is sufficient, but never infer content the prediction
  does not state. Evidence and plausible intent do not replace prediction text.
- One prediction may support multiple items, and multiple predictions may
  collectively satisfy one item.
- Scoring is binary. Partial or adjacent coverage scores 0.

Verdicts:
- SATISFIED: score 1 and at least one SUPPORTS reference.
- NO_RELEVANT_PREDICTION: score 0 and no references.
- PARTIAL_OR_INCOMPLETE: score 0 and at least one PARTIAL reference.
- CONTRADICTED: score 0 and at least one CONTRADICTS reference.
- RELATED_BUT_NOT_SATISFIED: score 0 and at least one RELATED reference.

Reference only prediction IDs supplied below. For each rubric item, return its
verdict category, zero to three relevant prediction IDs, and one
criterion-specific justification of at most 40 words. Do not repeat the same
reason separately for every prediction. The runner derives the binary score,
reference relationship, summary, and empty discussion locations.

Do not call tools, inspect files, browse, or use the network. All required
inputs are contained in this message. Return only the schema-conforming JSON.
"""

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def judgment_schema(rubric_ids: list[str], prediction_ids: set[int]) -> dict[str, Any]:
    """Return the compact model-facing schema."""
    criterion = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "rubric_id",
            "verdict_category",
            "prediction_ids",
            "justification",
        ],
        "properties": {
            "rubric_id": {"type": "string", "enum": rubric_ids},
            "verdict_category": {
                "type": "string",
                "enum": [
                    "SATISFIED",
                    "NO_RELEVANT_PREDICTION",
                    "PARTIAL_OR_INCOMPLETE",
                    "CONTRADICTED",
                    "RELATED_BUT_NOT_SATISFIED",
                ],
            },
            "prediction_ids": {
                "type": "array",
                "items": {
                    "type": "integer",
                    "enum": sorted(prediction_ids),
                },
                "maxItems": 3,
            },
            "justification": {"type": "string", "minLength": 1, "maxLength": 280},
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["criterion_judgments"],
        "properties": {
            "criterion_judgments": {
                "type": "array",
                "items": criterion,
                "minItems": len(rubric_ids),
                "maxItems": len(rubric_ids),
            },
        },
    }

def expand_compact_judgment(
    payload: dict[str, Any], rubric_ids: list[str], prediction_ids: set[int]
) -> dict[str, Any]:
    """Expand compact model output into the established judgment schema."""
    judgments = payload.get("criterion_judgments")
    if not isinstance(judgments, list):
        raise ValueError("Compact judgment criterion_judgments must be an array")

    relationship_by_category = {
        "SATISFIED": "SUPPORTS",
        "PARTIAL_OR_INCOMPLETE": "PARTIAL",
        "CONTRADICTED": "CONTRADICTS",
        "RELATED_BUT_NOT_SATISFIED": "RELATED",
    }
    expected_ids = set(rubric_ids)
    seen: set[str] = set()
    expanded_by_id: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(judgments, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Compact judgment item {index} must be an object")
        rubric_id = item.get("rubric_id")
        if rubric_id not in expected_ids or rubric_id in seen:
            raise ValueError(f"Compact judgment has invalid/repeated rubric ID {rubric_id!r}")
        seen.add(rubric_id)

        category = item.get("verdict_category")
        if category not in {
            "SATISFIED",
            "NO_RELEVANT_PREDICTION",
            "PARTIAL_OR_INCOMPLETE",
            "CONTRADICTED",
            "RELATED_BUT_NOT_SATISFIED",
        }:
            raise ValueError(f"Compact judgment {rubric_id} has invalid verdict {category!r}")
        ids = item.get("prediction_ids")
        if not isinstance(ids, list) or any(
            isinstance(value, bool)
            or not isinstance(value, int)
            or value not in prediction_ids
            for value in ids
        ):
            raise ValueError(f"Compact judgment {rubric_id} has invalid prediction IDs")
        if len(ids) != len(set(ids)) or len(ids) > 3:
            raise ValueError(
                f"Compact judgment {rubric_id} has duplicate/too many prediction IDs"
            )
        if category == "NO_RELEVANT_PREDICTION" and ids:
            raise ValueError(
                f"Compact judgment {rubric_id} NO_RELEVANT_PREDICTION needs no IDs"
            )
        if category != "NO_RELEVANT_PREDICTION" and not ids:
            raise ValueError(
                f"Compact judgment {rubric_id} {category} needs a prediction ID"
            )
        justification = item.get("justification")
        if not isinstance(justification, str) or not justification.strip():
            raise ValueError(f"Compact judgment {rubric_id} needs a justification")
        justification = justification.strip()
        relationship = relationship_by_category.get(category)
        references = [
            {
                "prediction_id": prediction_id,
                "relationship": relationship,
                "explanation": justification,
            }
            for prediction_id in ids
        ]
        expanded_by_id[rubric_id] = {
            "rubric_id": rubric_id,
            "score": int(category == "SATISFIED"),
            "verdict_category": category,
            "prediction_references": references,
            "context_locations": [],
            "justification": justification,
        }

    if seen != expected_ids:
        raise ValueError(
            "Compact judgment rubric coverage mismatch; "
            f"missing={sorted(expected_ids - seen)}, extra={sorted(seen - expected_ids)}"
        )
    ordered = [expanded_by_id[rubric_id] for rubric_id in rubric_ids]
    satisfied = sum(item["score"] for item in ordered)
    return {
        "judgment_version": JUDGMENT_VERSION,
        "criterion_judgments": ordered,
        "overall_summary": f"Satisfied {satisfied} of {len(ordered)} rubric criteria.",
        "notes": "",
    }

def build_prompt(rubric: Path, predictions: Path) -> str:
    return "\n".join(
        [
            COMPACT_JUDGE_INSTRUCTIONS,
            "=== RUBRIC JSON ===",
            rubric.read_text(encoding="utf-8"),
            "=== PREDICTED PAIRS CSV ===",
            predictions.read_text(encoding="utf-8"),
        ]
    )

def parse_usage_and_tools(jsonl: str) -> tuple[dict[str, int], list[dict[str, Any]]]:
    usage: dict[str, int] = {}
    tool_calls: list[dict[str, Any]] = []
    for raw_line in jsonl.splitlines():
        try:
            event = json.loads(raw_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "turn.completed" and isinstance(event.get("usage"), dict):
            usage = {
                str(key): int(value)
                for key, value in event["usage"].items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
        item = event.get("item")
        if (
            event.get("type") == "item.started"
            and isinstance(item, dict)
            and item.get("type") in {"command_execution", "tool_call", "file_operation"}
        ):
            tool_calls.append(
                {
                    "type": item.get("type"),
                    "command": item.get("command"),
                    "name": item.get("name"),
                }
            )
    return usage, tool_calls

def parse_antigravity_response(
    stdout: str,
) -> tuple[dict[str, Any], dict[str, int], list[dict[str, Any]]]:
    # Extract structured output, usage, and tool calls from Antigravity JSON.
    try:
        envelope: Any = json.loads(stdout)
    except json.JSONDecodeError:
        envelope = extract_json_payload(stdout)

    usage: dict[str, int] = {}
    tool_calls: list[dict[str, Any]] = []

    def walk(value: Any) -> None:
        nonlocal usage
        if isinstance(value, dict):
            raw_usage = value.get("usage")
            if isinstance(raw_usage, dict):
                parsed_usage = {
                    str(key): int(item)
                    for key, item in raw_usage.items()
                    if isinstance(item, (int, float)) and not isinstance(item, bool)
                }
                if parsed_usage:
                    usage = parsed_usage
            step = value.get("step_update")
            if isinstance(step, dict) and step.get("step_type") == "tool":
                tool_info = step.get("tool_info") or {}
                tool_calls.append({
                    "type": "tool",
                    "name": step.get("tool_name") or tool_info.get("name"),
                    "arguments": tool_info.get("parameters"),
                })
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    def find_payload(value: Any) -> dict[str, Any] | None:
        if isinstance(value, dict):
            if isinstance(value.get("criterion_judgments"), list):
                return value
            for key in (
                "structured_output", "result", "response", "output", "text", "message",
            ):
                found = find_payload(value.get(key))
                if found is not None:
                    return found
        elif isinstance(value, list):
            for item in reversed(value):
                found = find_payload(item)
                if found is not None:
                    return found
        elif isinstance(value, str):
            try:
                candidate = json.loads(value)
            except json.JSONDecodeError:
                try:
                    candidate = extract_json_payload(value)
                except (TypeError, ValueError):
                    return None
            return find_payload(candidate)
        return None

    walk(envelope)
    payload = find_payload(envelope)
    if payload is None:
        raise RuntimeError("Antigravity response did not contain structured output")

    unique_calls: list[dict[str, Any]] = []
    seen_calls: set[str] = set()
    for call in tool_calls:
        key = json.dumps(call, sort_keys=True)
        if key not in seen_calls:
            seen_calls.add(key)
            unique_calls.append(call)
    return payload, usage, unique_calls

def load_inputs(task, predictions):
    matches = list((ROOT / "dataset/tasks").glob(f"*/{task}/rubric.json"))
    if len(matches) != 1:
        raise ValueError(f"Unknown or ambiguous task: {task}")
    rubric = matches[0]
    items = read_json(rubric)["rubric_items"]
    ids = [item["rubric_id"] for item in items]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError(f"Invalid rubric IDs: {rubric}")
    with predictions.open(newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"id", "subject", "deficiency", "revision", "evidence"} <= set(reader.fieldnames or []):
            raise ValueError(f"Invalid paired prediction columns: {predictions}")
        rows = list(reader)
    prediction_ids = [int(row["id"]) for row in rows]
    if not rows or len(prediction_ids) != len(set(prediction_ids)):
        raise ValueError(f"Empty or duplicate prediction IDs: {predictions}")
    return rubric, ids, set(prediction_ids)


def validate_judgment(payload, rubric_ids, prediction_ids):
    entries = payload["criterion_judgments"]
    seen = set()
    for entry in entries:
        rid = entry["rubric_id"]
        if rid not in rubric_ids or rid in seen:
            raise ValueError(f"Unknown/repeated rubric ID: {rid}")
        seen.add(rid)
        category = entry["verdict_category"]
        if category not in {*RELATIONSHIPS, "NO_RELEVANT_PREDICTION"}:
            raise ValueError(f"Unknown verdict: {category}")
        expected = 1 if category == "SATISFIED" else 0
        if type(entry["score"]) is not int or entry["score"] != expected:
            raise ValueError(f"Score/verdict mismatch: {rid}")
        refs = entry["prediction_references"]
        if bool(refs) != (category != "NO_RELEVANT_PREDICTION"):
            raise ValueError(f"Invalid references for {rid}: {category}")
        for ref in refs:
            if type(ref["prediction_id"]) is not int or ref["prediction_id"] not in prediction_ids:
                raise ValueError(f"Unknown prediction reference: {rid}")
            if ref["relationship"] not in RELATIONSHIPS.values():
                raise ValueError(f"Reference/verdict mismatch: {rid}")
        if refs and RELATIONSHIPS[category] not in {ref["relationship"] for ref in refs}:
            raise ValueError(f"Missing required reference relationship: {rid}")
        if expected != 1 and any(ref["relationship"] == "SUPPORTS" for ref in refs):
            raise ValueError(f"Non-satisfied verdict contains SUPPORTS: {rid}")
        if not entry["justification"].strip():
            raise ValueError(f"Missing justification: {rid}")
    if seen != set(rubric_ids):
        raise ValueError(f"Missing rubric judgments: {set(rubric_ids) - seen}")
    return {entry["rubric_id"]: entry for entry in entries}


def input_hashes(rubric, predictions):
    return {"rubric_sha256": sha256_file(rubric), "predictions_sha256": sha256_file(predictions)}


def verify_saved(trial, rubric_ids, prediction_ids, hashes, judge=None):
    usage = read_json(trial / "usage.json")
    if judge and any(usage.get(key) != judge[value] for key, value in
            (("model", "model"), ("agent", "agent"), ("reasoning_effort", "effort"))):
        raise ValueError(f"{trial}: judge settings differ from configuration")
    if usage.get("error"):
        raise ValueError(f"Unsuccessful judge: {trial}")
    for key, value in hashes.items():
        if usage.get("inputs", {}).get(key) != value:
            raise ValueError(f"{trial}: {key} differs from current input; use a new evaluation directory")
    if not (trial / "events.jsonl").is_file():
        raise ValueError(f"Missing events: {trial}")
    recovered = usage.get("completed_response_before_shutdown", False)
    if recovered:
        events = (trial / "events.jsonl").read_text()
        envelope = json.loads(events)
        if usage.get("agent") != "antigravity" or envelope.get("status") != "SUCCESS":
            raise ValueError(f"Invalid recovered response: {trial}")
        payload, _, tools = parse_antigravity_response(events)
        expanded = expand_compact_judgment(payload, rubric_ids, prediction_ids)
        if tools or expanded != read_json(trial / "judgment.json"):
            raise ValueError(f"Recovered response differs from judgment: {trial}")
    if (usage.get("return_code", 0) != 0 and not recovered) or usage.get("unexpected_tool_call_count", 0):
        raise ValueError(f"Unsuccessful judge: {trial}")
    return validate_judgment(read_json(trial / "judgment.json"), rubric_ids, prediction_ids)


def run_antigravity(command, workspace, env):
    """Wait for inference without a timeout; release a CLI stuck after its final JSON."""
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, cwd=workspace, env=env) as process:
        recovered = False
        while True:
            try:
                stdout, stderr = process.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired as exc:
                output = exc.output or b""
                if isinstance(output, bytes):
                    output = output.decode(errors="replace")
                try:
                    envelope = json.loads(output)
                except ValueError:
                    continue
                if not isinstance(envelope, dict) or envelope.get("status") not in {"SUCCESS", "ERROR"}:
                    continue
                # A final envelope has arrived. Only shutdown gets a grace period;
                # a still-generating model is never interrupted by this check.
                try:
                    stdout, stderr = process.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        stdout, stderr = process.communicate(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        stdout, stderr = process.communicate()
                    recovered = envelope["status"] == "SUCCESS"
                break
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr), recovered


def run_trial(trial, judge, rubric, predictions, rubric_ids, prediction_ids):
    trial.mkdir(parents=True, exist_ok=True)
    prompt = build_prompt(rubric, predictions)
    schema = judgment_schema(rubric_ids, prediction_ids)
    agent, model, effort = judge["agent"], judge["model"], judge["effort"]
    usage, tool_calls = {}, []
    telemetry = {"runner_version": "slr_eval_evaluation_v1", "agent": agent,
        "model": model, "reasoning_effort": effort,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "prompt_bytes": len(prompt.encode()), "inputs": input_hashes(rubric, predictions)}
    # Schemas and raw envelopes are disposable CLI transport files.
    with tempfile.TemporaryDirectory(prefix="slr_eval-judge-") as temporary:
        workspace = Path(temporary)
        schema_path, raw_path = workspace / "schema.json", workspace / "response.json"
        write_json(schema_path, schema)
        if agent == "codex":
            env = codex_chatgpt_env()
            command = [CODEX_CLI, "exec", "--cd", temporary, "--sandbox", "read-only",
                "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--model", model,
                "--config", f"model_reasoning_effort='{effort}'", "--config", "model_verbosity='low'",
                "--output-schema", str(schema_path), "--output-last-message", str(raw_path), "--json", "-"]
        elif agent == "claude":
            cli, env = find_claude_cli(None), claude_subscription_env()
            env["DISABLE_PROMPT_CACHING"] = "1"
            check_claude_subscription(cli, env)
            command = [cli, "--print", "--model", model, "--effort", effort,
                "--output-format", "json", "--json-schema", json.dumps({k:v for k,v in schema.items() if k != "$schema"}),
                "--system-prompt", "You are a deterministic SLR-Eval rubric judge. Follow the supplied scoring rules and return only schema-conforming JSON.",
                "--safe-mode", "--no-session-persistence", "--disable-slash-commands", "--tools", "", "-"]
        else:
            cli, env = find_antigravity_cli(None), antigravity_account_env()
            check_antigravity_model(cli, model, env)
            def remove_numeric_enums(value):
                if isinstance(value, dict):
                    if value.get("type") == "integer":
                        value.pop("enum", None)
                    for child in value.values(): remove_numeric_enums(child)
                elif isinstance(value, list):
                    for child in value: remove_numeric_enums(child)
            schema.pop("$schema", None)
            remove_numeric_enums(schema)
            write_json(schema_path, schema)
            command = [cli, "--log-file", str(workspace / "cli.log"),
                "--model", model, "--output-format", "json", "--json-schema", str(schema_path),
                "--sandbox", "--disable-slash-commands"]
            if not model.endswith(("-low", "-medium", "-high")):
                command += ["--effort", effort]
            command += ["--print", prompt]
        recovered = False
        if agent == "antigravity":
            process, recovered = run_antigravity(command, temporary, env)
        else:
            process = subprocess.run(command, input=prompt,
                text=True, capture_output=True, cwd=temporary, env=env)
        events = process.stdout
        if agent != "codex":
            try: events = json.dumps(json.loads(events), ensure_ascii=False) + "\n"
            except ValueError: events = json.dumps({"type": "invalid_output", "text": events}) + "\n"
        (trial / "events.jsonl").write_text(events)
        telemetry.update(return_code=process.returncode, stderr=process.stderr)
        if recovered:
            telemetry["completed_response_before_shutdown"] = True
        try:
            if agent == "codex":
                usage, tool_calls = parse_usage_and_tools(process.stdout)
            if process.returncode and not recovered:
                raise RuntimeError(f"{agent} exited {process.returncode}; see {trial / 'usage.json'}")
            if agent == "codex":
                payload = read_json(raw_path)
            elif agent == "claude":
                envelope = json.loads(process.stdout)
                usage = envelope.get("usage", {})
                payload = envelope.get("structured_output") or envelope.get("result")
                if isinstance(payload, str): payload = extract_json_payload(payload)
                if usage.get("cache_creation_input_tokens", 0):
                    raise RuntimeError("Claude created a prompt cache despite DISABLE_PROMPT_CACHING=1")
            else:
                payload, usage, tool_calls = parse_antigravity_response(process.stdout)
            if tool_calls:
                raise RuntimeError("Judge used tools; refusing this judgment")
            result = expand_compact_judgment(payload, rubric_ids, prediction_ids)
            validate_judgment(result, rubric_ids, prediction_ids)
            write_json(trial / "judgment.json", result)
        except Exception as exc:
            telemetry["error"] = str(exc)
            raise
        finally:
            telemetry.update(usage=usage, unexpected_tool_call_count=len(tool_calls), unexpected_tool_calls=tool_calls)
            write_json(trial / "usage.json", telemetry)


def leaf_weights(tree):
    """Multiply normalized sibling weights along each root-to-leaf path."""
    result = {}
    def walk(node, mass):
        children = node.get("children", [])
        if not children:
            rid = node["rubric_id"]
            if rid in result: raise ValueError(f"Duplicate tree leaf: {rid}")
            result[rid] = (mass, node)
            return
        weights = [child["weight"] for child in children]
        if any(type(w) is not int or w not in (1, 2, 3) for w in weights):
            raise ValueError("Final tree contains illegal or unresolved weights")
        for child in children:
            walk(child, mass * child["weight"] / sum(weights))
    walk(tree["root"], 1.0)
    return result


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def score(config, predictions_dir, judgments_dir, output_dir, mode):
    criterion_rows, task_rows = [], []
    tree_hashes = {}
    for task, filename in config["tasks"].items():
        predictions = predictions_dir / filename
        rubric, ids, prediction_ids = load_inputs(task, predictions)
        hashes = input_hashes(rubric, predictions)
        votes = []
        for judge in config["judges"]:
            for repeat in range(1, config["trials"] + 1):
                trial = judgments_dir / task / judge["name"] / f"trial_{repeat:02d}"
                votes.append(verify_saved(trial, ids, prediction_ids, hashes, judge))
        tree_path = rubric.parent / "rubric_tree.json"
        weights = leaf_weights(read_json(tree_path))
        flat = {item["rubric_id"]: item for item in read_json(rubric)["rubric_items"]}
        if set(weights) != set(ids): raise ValueError(f"Tree/rubric leaf mismatch: {task}")
        for rid, (_, leaf) in weights.items():
            if any(leaf.get(key) != flat[rid].get(key) for key in ("rubric_item", "stage")):
                raise ValueError(f"Tree/rubric content mismatch: {task}/{rid}")
        tree_hashes[task] = sha256_file(tree_path)
        rows = []
        for rid in ids:
            values = [(-1 if mode == "contradiction_penalty" and vote[rid]["verdict_category"] == "CONTRADICTED" else vote[rid]["score"]) for vote in votes]
            consensus = int(statistics.median(values))
            weight, leaf = weights[rid]
            rows.append({"task": task, "domain": rubric.parent.parent.name, "rubric_id": rid,
                "stage": leaf["stage"], "trial_count": len(values), "vote_sum": sum(values),
                "consensus_score": consensus, "average_score": statistics.mean(values),
                "effective_tree_weight": weight, "weighted_contribution": weight * consensus})
        criterion_rows.extend(rows)
        task_row = {"task": task, "domain": rubric.parent.parent.name, "criterion_count": len(rows),
            "tree_weighted_score": sum(row["weighted_contribution"] for row in rows),
            "tree_average_score": sum(row["effective_tree_weight"] * row["average_score"] for row in rows),
            "flat_consensus_score": statistics.mean(row["consensus_score"] for row in rows)}
        for stage in ("gap_identification", "revision"):
            subset = [row for row in rows if row["stage"] == stage]
            mass = sum(row["effective_tree_weight"] for row in subset)
            task_row[stage + "_score"] = sum(row["weighted_contribution"] for row in subset) / mass if mass else ""
        task_rows.append(task_row)
    write_csv(output_dir / "criterion_scores.csv", criterion_rows)
    write_csv(output_dir / "task_scores.csv", task_rows)
    summary = {"mode": mode, "task_count": len(task_rows), "trials_per_task": len(config["judges"]) * config["trials"],
        "leaf_aggregation": "median of all trial votes (binary: strict majority)",
        "task_aggregation": "recursive sibling-weighted mean", "overall_aggregation": "equal-task mean",
        "tree_weighted_score": statistics.mean(row["tree_weighted_score"] for row in task_rows),
        "tree_average_score": statistics.mean(row["tree_average_score"] for row in task_rows),
        "final_rubric_sha256": tree_hashes}
    write_json(output_dir / "summary.json", summary)
    print(f"Scored {len(task_rows)} tasks: {summary['tree_weighted_score']:.4%}", flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predictions-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, help="Evaluation directory; defaults to <predictions-dir>/evaluation/<mode>")
    parser.add_argument("--task", action="append", help="Full task ID; repeat to select several")
    parser.add_argument("--judges", nargs="+", choices=list(JUDGES), help="Default: gpt claude gemini; saved config is reused")
    parser.add_argument("--trials", type=int, help="Independent trials per judge; default 3")
    parser.add_argument("--mode", choices=("standard", "contradiction_penalty"), default="standard")
    parser.add_argument("--score-only", action="store_true")
    args = parser.parse_args()
    predictions_dir = args.predictions_dir.resolve()
    output = args.output_dir.resolve() if args.output_dir else predictions_dir / "evaluation" / args.mode
    source = predictions_dir / "evaluation/standard" if args.mode == "contradiction_penalty" else output
    config_path = source / "config.json"
    if config_path.exists():
        config = read_json(config_path)
        if not config.get('judging_required', True) and not args.score_only:
            raise ValueError('This model is excluded from further judging in its saved config')
        if args.judges and config["judges"] != [JUDGES[j] for j in args.judges]:
            raise ValueError("Judge settings differ from saved config; use a new --output-dir")
        if args.trials is not None and config["trials"] != args.trials:
            raise ValueError("Trial count differs from saved config; use a new --output-dir")
        if args.task and set(args.task) != set(config["tasks"]):
            raise ValueError("Task selection differs from saved config; use a new --output-dir")
        expected_mode = "standard" if args.mode == "contradiction_penalty" else args.mode
        if config["mode"] != expected_mode: raise ValueError("Saved evaluation mode mismatch")
    else:
        if args.score_only or args.mode == "contradiction_penalty":
            raise ValueError(f"No saved evaluation config: {config_path}")
        tasks = args.task or sorted(p.parent.name for p in (ROOT / "dataset/tasks").glob("*/*/rubric_tree.json"))
        selected = {}
        for task in tasks:
            candidates = list(predictions_dir.glob(f"{task}_*_pairs.csv"))
            if len(candidates) != 1:
                raise ValueError(f"{task}: expected one paired prediction CSV, found {len(candidates)}")
            load_inputs(task, candidates[0])
            selected[task] = candidates[0].name
        config = {"evaluation_version": "slr_eval_evaluation_v1", "mode": args.mode,
            "judges": [JUDGES[j] for j in (args.judges or list(JUDGES))], "trials": args.trials if args.trials is not None else 3, "tasks": selected}
    count = len(config["judges"]) * config["trials"]
    if config["trials"] < 1 or count % 2 != 1 or len({j["name"] for j in config["judges"]}) != len(config["judges"]):
        raise ValueError("Use distinct judges and a positive odd total trial count for unambiguous voting")
    if not config_path.exists(): write_json(config_path, config)
    if args.mode == "contradiction_penalty":
        write_json(output / "config.json", {**config, "mode": args.mode, "judgments_from": os.path.relpath(source, output)})
    if not args.score_only and args.mode != "contradiction_penalty":
        for task, filename in config["tasks"].items():
            predictions = predictions_dir / filename
            rubric, ids, prediction_ids = load_inputs(task, predictions)
            hashes = input_hashes(rubric, predictions)
            for judge in config["judges"]:
                for repeat in range(1, config["trials"] + 1):
                    trial = source / "judgments" / task / judge["name"] / f"trial_{repeat:02d}"
                    if (trial / "judgment.json").exists():
                        verify_saved(trial, ids, prediction_ids, hashes, judge)
                        print(f"Reuse {task} / {judge['name']} / trial {repeat}", flush=True)
                    else:
                        print(f"Judge {task} / {judge['name']} / trial {repeat}", flush=True)
                        run_trial(trial, judge, rubric, predictions, ids, prediction_ids)
    score(config, predictions_dir, source / "judgments", output / "scores", args.mode)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
