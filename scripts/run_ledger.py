"""Record comparable context and model-run metrics without inventing provider usage."""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

def build(args):
    files = [Path(x).resolve() for x in args.loaded]
    entries = []
    for p in files:
        text = p.read_text()
        entries.append({"path": str(p), "chars": len(text), "bytes": len(text.encode()), "lines": text.count("\n") + 1})
    result = {"recorded_at": datetime.now(timezone.utc).isoformat(),
              "model": args.model, "reasoning": args.reasoning, "mode": args.mode,
              "condition": args.condition, "loaded": entries,
              "input_chars": sum(x["chars"] for x in entries),
              "output_chars": args.output_chars,
              "provider_usage": None,
              "usage_status": "unavailable"}
    receipt_path = getattr(args, "receipt", None)
    if receipt_path:
        receipt_text = Path(receipt_path).read_text()
        result["receipt_chars"] = len(receipt_text)
        result["receipt_budget"] = 1200
        result["receipt_over_budget"] = len(receipt_text) > result["receipt_budget"]
    if args.provider_usage:
        result["provider_usage"] = json.loads(Path(args.provider_usage).read_text())
        result["usage_status"] = "reported_by_provider"
    return result

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True); p.add_argument("--reasoning", required=True)
    p.add_argument("--condition", choices=["original", "optimized"], required=True)
    p.add_argument("--mode", choices=["cold_start", "restart"], required=True)
    p.add_argument("--loaded", nargs="+", required=True); p.add_argument("--output-chars", type=int, default=0)
    p.add_argument("--provider-usage"); p.add_argument("--receipt")
    args = p.parse_args()
    try: print(json.dumps(build(args), ensure_ascii=False, indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as exc: p.error(str(exc))
