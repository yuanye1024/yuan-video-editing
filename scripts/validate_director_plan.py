"""Validate the optional v2 director contract without reading media or a project UI."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


def _text(value: Any, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


def validate(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("contract_version") != 2:
        raise ValueError("director plan must declare contract_version=2")
    _text(data.get("version"), "version")
    if not re.fullmatch(r"[a-f0-9]{64}", str(data.get("rough_sha256"))):
        raise ValueError("rough_sha256 must bind this cut")
    basis = data.get("plan_basis")
    if not isinstance(basis, dict) or any(
        not isinstance(basis.get(k), str) or not basis[k].strip()
        for k in ("style", "rhythm", "sources", "narrative")
    ):
        raise ValueError("plan_basis requires style, rhythm, sources and narrative")
    synopsis = data.get("synopsis")
    if not isinstance(synopsis, dict):
        raise ValueError("synopsis is required")
    for key in ("takeaway", "journey", "skin_adjustments"):
        _text(synopsis.get(key), f"synopsis.{key}")
    for key in ("highlights", "gaps"):
        if not isinstance(synopsis.get(key), list):
            raise ValueError(f"synopsis.{key} must be an array")
    segments = data.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("segments must be a non-empty array")
    ids = set()
    for index, segment in enumerate(segments):
        prefix = f"segments[{index}]"
        if not isinstance(segment, dict):
            raise ValueError(f"{prefix} must be an object")
        _text(segment.get("id"), f"{prefix}.id")
        if segment["id"] in ids:
            raise ValueError(f"duplicate segment id: {segment['id']}")
        ids.add(segment["id"])
        for key in ("quote_range", "audience_change"):
            _text(segment.get(key), f"{prefix}.{key}")
        content = segment.get("content")
        if not isinstance(content, dict) or any(
            not isinstance(content.get(k), str) or not content[k].strip()
            for k in ("object", "action", "result")
        ):
            raise ValueError(f"{prefix}.content requires object, action and result")
        evidence = segment.get("evidence")
        if not isinstance(evidence, dict) or evidence.get("status") not in {
            "confirmed",
            "pending",
            "source_gap",
            "illustrative",
        }:
            raise ValueError(f"{prefix}.evidence.status is invalid")
        if "intent" in segment:
            raise ValueError("audience_change is the sole segment intent")
        if evidence["status"] == "confirmed":
            for field in ("event", "state", "scope"):
                _text(evidence.get(field), f"{prefix}.evidence.{field}")
            if evidence["state"] not in ("input", "processing", "output", "source"):
                raise ValueError("unknown state of evidence")
        else:
            _text(evidence.get("reason"), f"{prefix}.evidence.reason")
        if "results" in evidence:
            results = evidence["results"]
            if evidence["status"] != "confirmed" or not isinstance(results, dict) or len(results) < 2:
                raise ValueError(f"{prefix}.evidence.results requires confirmed comparisons")
            for name, event in results.items():
                _text(name, "comparison subject")
                _text(event, "comparison event")
        candidates = segment.get("method_candidates", [])
        if not isinstance(candidates, list) or len(candidates) > 3:
            raise ValueError(f"{prefix}.method_candidates accepts at most 3 items")
    risks = data.get("open_risks")
    if not isinstance(risks, list):
        raise ValueError("open_risks must be an array")
    return {"result": "pass", "contract_version": 2, "segments": len(segments), "ids": sorted(ids)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    args = parser.parse_args()
    result = validate(json.loads(args.plan.read_text(encoding="utf-8")))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"invalid director plan: {exc}")
