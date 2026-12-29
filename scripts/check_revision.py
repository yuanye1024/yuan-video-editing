"""Read-only, exact comparison of two JSON snapshots against a pre-edit plan."""
import hashlib
import json
import sys
from pathlib import Path


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def lookup(data, path):
    if not isinstance(path, list) or not path:
        raise ValueError("expected nonempty path array")
    for key in path:
        if not isinstance(key, str) or not isinstance(data, dict) or key not in data:
            raise ValueError(f"missing baseline field {path}")
        data = data[key]
    return data


def changes(a, b, path=()):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            child = path + (key,)
            if key not in b:
                yield child, {"removed": a[key]}
            elif key not in a:
                yield child, {"added": b[key]}
            else:
                yield from changes(a[key], b[key], child)
    elif canonical(a) != canonical(b):
        yield path, {"before": a, "after": b}


def compare(before, after, plan):
    if not all(isinstance(x, dict) and x for x in (before, after, plan)):
        raise ValueError("expected nonempty objects")
    if set(plan) != {"baseline", "required", "edits"} or plan["baseline"] != digest(before):
        raise ValueError("wrong plan or baseline")
    for key in ("required", "edits"):
        if not isinstance(plan[key], list) or not plan[key]:
            raise ValueError(f"missing {key}")
    for path in plan["required"]:
        value = lookup(before, path)
        if value is None or value == "" or value == {} or value == []:
            raise ValueError(f"unknown protected field {path}")
    expected = {}
    for edit in plan["edits"]:
        if set(edit) != {"path", "before", "after"}:
            raise ValueError("invalid edit")
        old = lookup(before, edit["path"])
        new = edit["after"]
        path = tuple(edit["path"])
        if (path in expected or type(old) not in (str, int, float, bool)
                or type(old) is not type(new) or old == new
                or canonical(old) != canonical(edit["before"])):
            raise ValueError(f"invalid edit at {path}")
        expected[path] = new
    evidence = []
    for path, diff in changes(before, after):
        allowed = (path in expected and "after" in diff
                   and canonical(diff["after"]) == canonical(expected[path]))
        evidence.append(dict(path=path, allowed=allowed, **diff))
        if allowed:
            del expected[path]
    pending = []
    for data in (before, after):
        if data.get("jianying_snapshot") == 1:
            pending.extend(data["pending"])
    result = "fail" if expected or any(not e["allowed"] for e in evidence) else "pass"
    if pending and result == "pass":
        result = "pending"
    return dict(scope="snapshot_only", baseline=digest(before), actual=digest(after),
                changes=evidence, missing_edits=list(expected),
                pending=[json.loads(s) for s in sorted({canonical(item) for item in pending})], result=result)


def read(path):
    return json.loads(Path(path).read_text(), object_pairs_hook=unique)


def prepare(before, request):
    if set(request) != {"required", "edits"}:
        raise ValueError("expected required and edits")
    plan = dict(request, baseline=digest(before))
    compare(before, before, plan)  # Validate before saving authorization.
    return plan


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: check_revision.py --prepare BEFORE REQUEST | BEFORE AFTER PLAN")
    try:
        if sys.argv[1] == "--prepare":
            print(canonical(prepare(read(sys.argv[2]), read(sys.argv[3]))))
            sys.exit(0)
        report = compare(*(read(p) for p in sys.argv[1:]))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        report = dict(result="pending", error=str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])
