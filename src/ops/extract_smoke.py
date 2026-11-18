"""Live Ollama extraction smoke. Prints extracted proposals next to invariants.

Usage:
    python -m src.ops.extract_smoke
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from src import config
from src.ops.extract import EXTRACT_SYSTEM, transcript_prompt, validate_extraction
from src.ops.providers import OpenAICompatibleProvider, pick_json_model
from src.ops.util import public_error

MEETINGS = (
    "academic_w1.md",
    "academic_w2.md",
    "academic_w3.md",
)


def main() -> int:
    try:
        model = pick_json_model()
    except Exception as exc:
        print(f"BLOCKED: {public_error(exc)}")
        return 2
    provider = OpenAICompatibleProvider(model)
    expected = yaml.safe_load((config.OPS_FIXTURES_DIR / "expected.yaml").read_text(encoding="utf-8"))
    out_dir = config.OPS_DIR / "smoke_output"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = out_dir / "report.md"
    lines = [f"# Extraction smoke", "", f"Model: `{model}`", ""]
    failures = []

    def _say(message: str) -> None:
        print(message, flush=True)

    def _checkpoint() -> None:
        report.write_text("\n".join(lines), encoding="utf-8")

    for name in MEETINGS:
        path = config.OPS_FIXTURES_DIR / "meetings" / name
        text = path.read_text(encoding="utf-8")
        _say(f"\n===== {name} ({model}) =====")
        try:
            raw = provider.complete_json(EXTRACT_SYSTEM, transcript_prompt(text))
        except Exception as exc:
            _say(f"ERROR: {public_error(exc)}")
            failures.append(f"{name}: model call failed")
            lines.append(f"## {name}\n\nModel call failed: {public_error(exc)}\n")
            _checkpoint()
            continue
        drafts = validate_extraction(text, raw)
        _say(f"Raw keys: {sorted(raw.keys()) if isinstance(raw, dict) else type(raw)}")
        _say("Validated proposals:")
        for draft in drafts:
            payload = draft["payload"]
            _say(
                f"  - {draft['kind']} valid={draft['valid']} flags={draft['flags']} "
                f"title={payload.get('title')!r} owner={payload.get('owner')!r} "
                f"deadline={payload.get('deadline')!r} status={payload.get('status')!r}"
            )
        lines.append(f"## {name}\n")
        lines.append("### Raw JSON\n")
        lines.append("```json")
        import json

        lines.append(json.dumps(raw, indent=2, ensure_ascii=False)[:4000])
        lines.append("```\n")
        lines.append("### Validated\n")
        for draft in drafts:
            lines.append(f"- {draft['kind']} flags={draft['flags']} payload={draft['payload']}")
        lines.append("")
        for rule in expected.get("meetings", {}).get(name, []):
            ok, detail = _check(drafts, rule)
            _say(("PASS " if ok else "FAIL ") + detail)
            if not ok:
                failures.append(f"{name}: {detail}")
        _checkpoint()
    _say(f"\nWrote {report}")
    if failures:
        _say("Invariant failures:")
        for item in failures:
            _say(f" - {item}")
        return 1
    _say("Invariants held.")
    return 0


def _check(drafts: list[dict], rule: dict) -> tuple[bool, str]:
    kind = rule["kind"]
    pool = [draft for draft in drafts if draft["kind"] == kind and draft.get("valid")]
    if not pool:
        pool = [draft for draft in drafts if draft["kind"] == kind]
    if not pool:
        return False, f"no {kind} proposal"
    if rule.get("owner_null"):
        if any(draft["payload"].get("owner") for draft in pool):
            return False, "expected a task with no owner"
        return True, "owner left empty"
    if rule.get("deadline_null"):
        if any(draft["payload"].get("deadline") for draft in pool):
            return False, "expected a task with no deadline"
        return True, "deadline left empty"
    if rule.get("rationale_required"):
        if not any(draft["payload"].get("rationale") for draft in pool):
            return False, "decision rationale missing"
        return True, "decision rationale present"
    if rule.get("owner"):
        if not any(draft["payload"].get("owner") == rule["owner"] for draft in pool):
            return False, f"owner {rule['owner']} not in validated updates"
    if rule.get("has_deadline"):
        if not any(draft["payload"].get("deadline") for draft in pool):
            return False, "deadline missing"
    if rule.get("blocker") is True:
        if not any(draft["payload"].get("blocker") is True for draft in pool):
            return False, "blocker not recorded"
    if rule.get("status_in"):
        statuses = {draft["payload"].get("status") for draft in pool}
        if not statuses & set(rule["status_in"]):
            return False, f"statuses {statuses} missed {rule['status_in']}"
        return True, f"status among {sorted(statuses)}"
    return True, "rule held"


if __name__ == "__main__":
    sys.exit(main())
