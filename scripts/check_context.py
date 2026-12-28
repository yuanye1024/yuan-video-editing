"""Check whether a model run stayed within a declared context allowlist."""
import json
import sys
from pathlib import Path

def check(manifest, run):
    paths = (item["path"] if isinstance(item, dict) else item for item in manifest["modules"])
    allowed = {str(Path(p).resolve()) for p in paths}
    optional = {str(Path(p).resolve()) for p in manifest.get("optional", [])}
    if not isinstance(run.get("loaded_files"), list):
        raise ValueError("loaded_files array required")
    loaded = {str(Path(p).resolve()) for p in run.get("loaded_files", []) if not str(p).startswith("git:")}
    # Git baseline references are compared by their declared logical path.
    logical_allowed = set(manifest.get("logical_modules", []))
    logical_loaded = {p for p in run.get("loaded_files", []) if str(p).startswith("git:")}
    extra = sorted((loaded - allowed - optional) | (logical_loaded - logical_allowed))
    missing = sorted((allowed - loaded) | (logical_allowed - logical_loaded))
    return {"result": "pass" if not extra and not missing else "context_violation", "allowed": sorted(allowed | optional | logical_allowed), "loaded": sorted(loaded | logical_loaded), "extra": extra, "missing": missing}

if __name__ == "__main__":
    if len(sys.argv) != 3: raise SystemExit("usage: check_context.py MANIFEST RUN")
    try:
        result = check(json.loads(Path(sys.argv[1]).read_text()), json.loads(Path(sys.argv[2]).read_text()))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"result": "pending", "error": str(exc)}, ensure_ascii=False)); raise SystemExit(2)
    print(json.dumps(result, ensure_ascii=False, indent=2)); raise SystemExit(0 if result["result"] == "pass" else 1)
