"""Reject production-facing text that exposes internal making language."""
import argparse
import hashlib
import json
import re
from pathlib import Path


# These are internal production labels. Descriptive audience language such as
# "实测" or "真实界面" is intentionally left available to the director.
BLOCKED_TERMS = (
    "痛点破题", "对应口播", "录屏脱敏", "脱敏邮箱", "自动化收口",
    "实战高潮", "中间思考已省略", "复盘启示", "原速看段",
)
PATTERNS = (re.compile(r"第\s*[\d一二三四五六七八九十百两]+\s*步揭晓"),
            re.compile(r"脱敏公开邮箱"), re.compile(r"^\s*看段\s*$"))


VISIBLE_KEYS = {"text", "content", "visible_text", "label", "subtitle", "title", "caption",
                "texts", "labels", "captions", "progress", "headline"}
HIDDEN_BRANCHES = {"time_marks", "metadata", "comments", "source", "script", "style", "draft"}


def _strings(value, path=(), visible=True):
    if isinstance(value, str):
        if visible and value.strip():
            if path and path[-1] == "content" and value.lstrip().startswith("{"):
                try:
                    decoded = json.loads(value)
                except ValueError:
                    pass
                else:
                    if "text" in decoded:
                        yield from _strings(decoded["text"], path + ("text",))
                        return
            yield path, value
    elif isinstance(value, dict):
        for key, child in value.items():
            if str(key) in HIDDEN_BRANCHES:
                continue
            next_path = path + (str(key),)
            yield from _strings(child, next_path, str(key) in VISIBLE_KEYS)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _strings(child, path + (str(index),), visible)


def scan(value, allow_terms=()):
    blocked = set(BLOCKED_TERMS) - set(allow_terms)
    matches = []
    for path, value in _strings(value):
        for term in sorted(blocked):
            if term in value:
                matches.append({"path": ".".join(path), "term": term, "text": value})
        for pattern in PATTERNS:
            match = pattern.search(value)
            if match:
                matches.append({"path": ".".join(path), "term": match.group(), "text": value})
    return matches


def inspect(path, allow_terms=()):
    path = Path(path).resolve()
    raw = path.read_bytes()
    if path.suffix.lower() == ".json":
        value = json.loads(raw)
    else:
        # Supplement rendered copy with a static template scan. Do not execute source.
        value = raw.decode("utf-8-sig")
        if path.suffix.lower() in {".html", ".htm", ".js", ".jsx", ".ts", ".tsx"}:
            value = re.sub(r"<!--.*?-->|/\*.*?\*/", "", value, flags=re.S)
            value = [line for line in value.splitlines() if not line.lstrip().startswith("//")]
    count = sum(1 for _ in _strings(value))
    if not count and not (isinstance(value, dict) and value.get("texts") == []):
        raise ValueError("no visible copy found; provide extracted text or explicit empty texts")
    matches = scan(value, allow_terms)
    return {"path": str(path), "source_sha256": hashlib.sha256(raw).hexdigest(),
            "strings_checked": count, "result": "fail" if matches else "pass", "matches": matches}


def verify_report(report_path, source_path):
    report = json.loads(Path(report_path).read_text())
    source = inspect(source_path)
    if report.get("source_sha256") != source["source_sha256"]:
        raise ValueError("audience text source hash mismatch")
    if report.get("result") != "pass" or source["result"] != "pass":
        raise ValueError("internal production wording remains")
    return {"result": "pass", "source_sha256": source["source_sha256"], "matches": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        report = inspect(args.source)
        if args.report:
            args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        report = {"result": "pending", "error": str(exc)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit({"pass": 0, "fail": 1, "pending": 2}[report["result"]])


if __name__ == "__main__":
    main()
