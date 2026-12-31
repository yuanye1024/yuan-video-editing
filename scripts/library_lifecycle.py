"""Card lifecycle ledger driven only by explicit --use --episode --evidence.

This mechanism is pure file I/O: it reads the ledger JSON (plus an optional
explicit events/episode-order file), and never reads, walks, or scans personal
finished videos. Evidence strings are stored verbatim as audit notes, never
opened. A card becomes ``cold`` after 7 consecutive distinct unused episodes
in the declared episode order; its record is always kept and no file is
deleted. Any qualifying use returns it to ``active``.

Python 3.9 compatible (no hashlib.file_digest, no zip(strict=...)).
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
COLD_THRESHOLD_EPISODES = 7


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _dedupe(items):
    seen = set()
    out = []
    for item in items:
        key = str(item)
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def natural_episode_key(value):
    """Sort T072-style IDs numerically while keeping other IDs deterministic."""
    text = str(value)
    match = re.search(r"(\d+)(?!.*\d)", text)
    if match:
        return (0, int(match.group(1)), text.lower())
    return (1, 0, text.lower())


def parse_episode_order(value):
    """Accept a JSON list, a JSON object with episode_order, a text file, or CSV."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        return _dedupe(value)
    raw = str(value).strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if raw != "-" and path.is_file():
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            payload = json.loads(text)
            if isinstance(payload, dict) and isinstance(payload.get("episode_order"), list):
                return _dedupe(payload["episode_order"])
            if isinstance(payload, list):
                return _dedupe(payload)
            raise ValueError("episode-order JSON must be an array or an object with episode_order")
        lines = [line.strip() for line in text.splitlines()]
        return _dedupe(line for line in lines if line and not line.startswith("#"))
    if raw == "-":
        text = sys.stdin.read()
        return _dedupe(part.strip() for part in text.replace("\n", ",").split(","))
    return _dedupe(part.strip() for part in raw.split(","))


def empty_ledger():
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at": _now(),
        "cold_threshold_episodes": COLD_THRESHOLD_EPISODES,
        "episode_order": [],
        "cards": {},
    }


def load_ledger(path):
    path = Path(path).expanduser()
    if not path.exists():
        return empty_ledger()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("cards"), dict):
        raise ValueError("ledger must be an object with a cards object")
    payload.setdefault("schema_version", SCHEMA_VERSION)
    payload.setdefault("cold_threshold_episodes", COLD_THRESHOLD_EPISODES)
    payload.setdefault("episode_order", [])
    return payload


def save_ledger(path, ledger):
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def event_qualifies(event):
    """Only an explicit use with episode and evidence counts as alive-to-final."""
    return (
        isinstance(event, dict)
        and event.get("use") is True
        and bool(str(event.get("card") or "").strip())
        and bool(str(event.get("episode") or "").strip())
        and bool(str(event.get("evidence") or "").strip())
    )


def _effective_order(ledger, episode_order=None):
    if episode_order is not None:
        return _dedupe(episode_order)
    stored = ledger.get("episode_order")
    if isinstance(stored, list) and stored:
        return _dedupe(stored)
    episodes = set()
    for card in ledger.get("cards", {}).values():
        for use in card.get("uses", []):
            if isinstance(use, dict) and use.get("episode"):
                episodes.add(str(use["episode"]))
    return sorted(episodes, key=natural_episode_key)


def apply_event(ledger, event):
    """Append one qualifying use event; returns False when ignored."""
    if not event_qualifies(event):
        return False
    card_id = str(event["card"]).strip()
    episode = str(event["episode"]).strip()
    evidence = str(event["evidence"]).strip()
    card = ledger["cards"].setdefault(
        card_id,
        {
            "card_id": card_id,
            "registered_at": _now(),
            "registered_at_episode": episode,
            "uses": [],
        },
    )
    record = {
        "episode": episode,
        "evidence": evidence,
        "recorded_at": _now(),
    }
    if record not in card["uses"]:
        card["uses"].append(record)
    order = ledger.setdefault("episode_order", [])
    if episode not in order:
        order.append(episode)
    return True


def compute_report(ledger, episode_order=None, mode="status"):
    """Compute consecutive distinct unused episodes and active/cold status."""
    order = _effective_order(ledger, episode_order)
    index = {episode: pos for pos, episode in enumerate(order)}
    cards = {}
    for card_id in sorted(ledger.get("cards", {})):
        card = ledger["cards"][card_id]
        uses = card.get("uses", []) if isinstance(card.get("uses"), list) else []
        used_pairs = []
        for use in uses:
            if isinstance(use, dict) and use.get("episode"):
                used_pairs.append((str(use["episode"]), str(use.get("evidence", ""))))
        used_episodes = _dedupe(ep for ep, _ in used_pairs)
        used_indices = [index[ep] for ep in used_episodes if ep in index]
        registered = card.get("registered_at_episode")
        first_index = (
            index[str(registered)] if registered is not None and str(registered) in index else 0
        )
        # Duplicate uses of the same episode collapse to one distinct index.
        last_used_index = max(used_indices) if used_indices else first_index - 1
        unused = max(0, len(order) - 1 - last_used_index)
        last_used_episode = None
        if used_indices:
            last_used_episode = order[max(used_indices)]
        elif used_pairs:
            last_used_episode = sorted(_dedupe(ep for ep, _ in used_pairs), key=natural_episode_key)[-1]
        entry = {
            "card_id": card_id,
            "registered_at": card.get("registered_at"),
            "registered_at_episode": registered,
            "uses": [{"episode": ep, "evidence": ev, "recorded_at": ""} for ep, ev in used_pairs],
            "status": "cold" if unused >= COLD_THRESHOLD_EPISODES else "active",
            "last_used_episode": last_used_episode,
            "unused_consecutive_episodes": unused,
        }
        cards[card_id] = entry
    summary = {
        "total_cards": len(cards),
        "active": sum(1 for c in cards.values() if c["status"] == "active"),
        "cold": sum(1 for c in cards.values() if c["status"] == "cold"),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "mode": mode,
        "generated_at": _now(),
        "cold_threshold_episodes": COLD_THRESHOLD_EPISODES,
        "episode_order": order,
        "episode_count": len(order),
        "cards": cards,
        "summary": summary,
        "files_deleted": 0,
        "scanned_own_videos": False,
    }


def record(ledger_path, events, episode_order=None):
    """Apply events to the ledger, persist it, and return the resulting status report."""
    destination = Path(ledger_path).expanduser().resolve()
    ledger = load_ledger(destination)
    if "settlements" in ledger or destination.parent.name == "编排库":
        raise ValueError("use arrange.py settle for production ledgers")
    ledger["cold_threshold_episodes"] = COLD_THRESHOLD_EPISODES
    if episode_order is not None:
        ledger["episode_order"] = _dedupe(episode_order)
    applied = 0
    for event in events:
        applied += 1 if apply_event(ledger, event) else 0
    order = _effective_order(ledger)
    ledger["episode_order"] = order
    report = compute_report(ledger, order, mode="record")
    ledger["updated_at"] = _now()
    for card_id, card in ledger["cards"].items():
        computed = report["cards"][card_id]
        card["status"] = computed["status"]
        card["last_used_episode"] = computed["last_used_episode"]
        card["unused_consecutive_episodes"] = computed["unused_consecutive_episodes"]
    save_ledger(ledger_path, ledger)
    report["ledger"] = str(Path(ledger_path).expanduser())
    report["events_applied"] = applied
    report["ignored_events"] = len(events) - applied
    return report


def status(ledger_path, episode_order=None):
    """Read-only status computation; does not create or modify the ledger."""
    ledger = load_ledger(ledger_path)
    return compute_report(ledger, episode_order, mode="status")


def _load_events(path):
    if str(path) == "-":
        payload = json.loads(sys.stdin.read())
    else:
        payload = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("events"), list):
        return payload["events"]
    if isinstance(payload, list):
        return payload
    raise ValueError("events JSON must be a list or an object with an events array")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Track visual card cold/active lifecycle from explicit final-cut uses only"
    )
    parser.add_argument(
        "--ledger",
        default="library_lifecycle.json",
        help="Path to the JSON ledger (default: ./library_lifecycle.json)",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--record", action="store_true", help="Apply explicit use events and persist the ledger"
    )
    mode.add_argument(
        "--status", action="store_true", help="Compute and print status without changing files"
    )
    parser.add_argument(
        "--episode-order",
        help="Ordered distinct episodes (JSON list/file, text file, or comma-separated)",
    )
    parser.add_argument("--events", help="JSON file with an events array for --record ('-' for stdin)")
    parser.add_argument(
        "--use", action="store_true", help="Explicitly declare that the card was used through final cut"
    )
    parser.add_argument("--card", action="append", default=[], help="Card ID to record (repeatable)")
    parser.add_argument("--episode", help="Episode ID of the qualifying use")
    parser.add_argument("--evidence", help="Explicit audit evidence string (never opened)")
    parser.add_argument("--output", type=Path, help="Also write the JSON result to this path")
    args = parser.parse_args(argv)

    try:
        order = parse_episode_order(args.episode_order)
        if args.status:
            result = status(args.ledger, order)
        else:
            if args.events:
                events = _load_events(args.events)
            elif args.card:
                if not (args.use and args.episode and args.evidence):
                    parser.error(
                        "recording a use requires explicit --use --episode --evidence together with --card"
                    )
                events = [
                    {"use": True, "card": card, "episode": args.episode, "evidence": args.evidence}
                    for card in args.card
                ]
            else:
                parser.error(
                    "--record requires --events FILE or --card with --use --episode --evidence"
                )
            result = record(args.ledger, events, order)
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if args.output:
            output = Path(args.output).expanduser()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text + "\n", encoding="utf-8")
        print(text)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
