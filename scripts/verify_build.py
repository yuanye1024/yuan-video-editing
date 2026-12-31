"""v2 quick front door. Final acceptance still requires independent playback."""

import argparse
import json
import subprocess
from pathlib import Path

if __package__:
    from . import (
        check_audio_redlines,
        check_motion_evidence,
        check_revision,
        check_subtitles,
        materials,
        shot_geometry,
        validate_state,
    )
    from .prepare_visual_review import prepare, probe
else:
    import check_audio_redlines
    import check_motion_evidence
    import check_revision
    import check_subtitles
    import materials
    import shot_geometry
    import validate_state
    from prepare_visual_review import prepare, probe

read = check_revision.read
sha = validate_state.file_sha


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def text(s):
    return isinstance(s, str) and bool(s.strip())


def rough(root, packet):
    """Bind the exact cut, captions and the compact operator notes to the plan."""
    paths = {k: root / packet[k] for k in ("cut", "srt", "words", "events", "issues")}
    hashes = {k: sha(p) for k, p in paths.items()}
    words, events, issues = (read(paths[k]) for k in ("words", "events", "issues"))
    require(
        isinstance(issues, dict)
        and all(isinstance(issues.get(k), list) for k in ("omissions", "redactions")),
        "rough notes need omissions and redactions",
    )
    require(
        isinstance(words, list) and words and isinstance(events, list), "invalid rough events/words"
    )
    subs = check_subtitles.parse_srt(paths["srt"])
    end = -1
    for w in words:
        require(
            text(w.get("text")) and 0 <= w["start"] < w["end"] and w["start"] >= end,
            "word timing out of order",
        )
        end = w["start"]
    normalize = check_subtitles.normalize_text
    transcript = normalize("".join(w["text"] for w in words))
    require(
        transcript and normalize("".join(s["text"] for s in subs)) == transcript,
        "SRT vs words mismatch",
    )
    fps, frames, _, _ = probe(paths["cut"])
    require(
        max(max(w["end"] for w in words), max(s["end"] for s in subs)) <= (frames + 1) / fps,
        "rough timing outside cut",
    )
    ids = set()
    for ev in events:
        require(
            text(ev["id"])
            and ev["id"] not in ids
            and ev["state"] in ("input", "processing", "output", "source")
            and text(ev["scope"])
            and 0 <= ev["start"] < ev["end"],
            "invalid screening event",
        )
        ids.add(ev["id"])
        source = root / ev["source"]
        key = "source:" + str(source)
        if key not in hashes:
            hashes[key] = sha(source)
        if ev["state"] != "source":
            rate, n, _, _ = probe(source)
            require(ev["end"] <= (n + 1) / rate, "event outside recording " + ev["id"])
    return dict(
        sha256=check_revision.digest(dict(packet=packet, files=hashes)),
        files=hashes,
        events={e["id"]: e for e in events},
        transcript=transcript,
        words=words,
        issues=issues,
    )


def expand(plan, execution):
    """One segment may contain several shots. Expose only director-owned intents to review."""
    sections = {s["id"]: s for s in plan["segments"]}
    result = {}
    for shot in execution["shots"]:
        key = shot["id"]
        segment = shot["segment_id"]
        require(text(key) and key not in result and segment in sections, "duplicate or orphan shot")
        aim = sections[segment]["audience_change"]
        require(shot.get("intent", aim) == aim, "fine edit changed director intent " + key)
        result[key] = aim
    require(set(sections) == {s["segment_id"] for s in execution["shots"]}, "missing director segment")
    return result


def proof_shots(plan, execution):
    """A real evidence shot can be surrounded by live or illustrative shots."""
    ids = set()
    for segment in plan["segments"]:
        evidence = segment["evidence"]
        if evidence["status"] != "confirmed":
            continue
        linked = [s for s in execution["shots"] if s["segment_id"] == segment["id"]]
        selected = (
            linked
            if len(linked) == 1
            else [
                s for s in linked
                if s.get("evidence_clip") or s.get("result_clips") or s.get("proof") is True
            ]
        )
        require(selected, "segment lacks evidence shot " + segment["id"])
        ids.update(s["id"] for s in selected)
    return ids


def prepare_screening(state, root):
    """Derive review targets from the director, never ask for a second manual copy."""
    plan = read(root / state["director_plan"])
    execution = read(root / state["visual_execution_plan"])
    sections = {s["id"]: s for s in plan["segments"]}
    intents = expand(plan, execution)
    proofs = proof_shots(plan, execution)
    config = state["creative_review"]
    movie = root / config["video"]
    fps = probe(movie)[0]
    require(
        execution["video_sha256"] == sha(movie)
        and execution["version"] == state["version"]
        and execution["director_sha256"] == sha(root / state["director_plan"]),
        "stale screening inputs",
    )
    output = root / config["manifest"]
    require(output.name == "manifest.json", "expected manifest.json")
    shots = []
    for row in execution["shots"]:
        s = sections[row["segment_id"]]
        target = dict(
            row,
            intent=intents[row["id"]],
            quote=s["quote_range"],
            visible_object=s["content"]["object"],
            action=s["content"]["action"],
            result=s["content"]["result"],
            action_at=row["action_frame"] / fps,
        )
        if row["id"] in proofs and s["evidence"].get("state") in ("input", "processing", "output"):
            target["required_state"] = s["evidence"]["state"]
        shots.append(target)
    count, deep = prepare(movie, dict(shots=shots), state["version"], output.parent)
    return dict(result="pass", shots=count, deep=deep, manifest=str(output))


def audible(path, start=0, duration=None):
    require(path.is_file() and path.stat().st_size > 0 and start >= 0, "missing audio " + path.name)
    args = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-i", str(path)]
    if duration is not None:
        require(duration > 0, "empty audio window")
        args += ["-t", str(duration)]
    # Stream bounded chunks, including for long uncut recordings.
    with subprocess.Popen(
        args + ["-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        nonzero = False
        while part := proc.stdout.read(65536):
            if part.strip(b"\0"):
                nonzero = True
        require(proc.wait() == 0 and nonzero, "missing or silent audio " + path.name)


def placements(draft):
    media = {
        m["id"]: m for kind in ("videos", "audios", "texts") for m in draft["materials"].get(kind, [])
    }
    result = {}
    for track in draft["tracks"]:
        for seg in track["segments"]:
            if track["type"] not in ("video", "audio", "text"):
                continue
            uid = seg["id"]
            require(uid and uid not in result, "duplicate placement " + uid)
            mat = media[seg["material_id"]]
            tm = seg["target_timerange"]
            require(tm["start"] >= 0 and tm["duration"] > 0, "empty placement " + uid)
            if track["type"] == "audio" and seg.get("volume", 1) > 0 and not track.get("is_muted"):
                st = seg["source_timerange"]
                audible(Path(mat["path"]), st["start"] / 1e6, st["duration"] / 1e6)
            result[uid] = (seg, mat, track)
    return result


def check_execution(state, root, plan, packet, execution):
    intents = expand(plan, execution)
    proofs = proof_shots(plan, execution)
    motion = check_motion_evidence.check(
        dict(shots=[dict(s, intent=intents[s["id"]]) for s in execution["shots"]])
    )
    require(
        motion["result"] == "pass",
        "motion evidence " + str(motion["violations"][:2] + motion["pending"][:2]),
    )
    require(
        execution["version"] == state["version"]
        and execution["director_sha256"] == sha(root / state["director_plan"]),
        "stale edit or changed director plan",
    )
    movie = root / state["creative_review"]["video"]
    require(execution["video_sha256"] == sha(movie), "new screening export required")
    fps, n, _, _ = probe(movie)
    audible(movie)
    sfx = execution.get("sfx_manifest")
    sound = check_audio_redlines.evaluate(media=movie, sfx_manifest=root / sfx if sfx else None)
    require(
        sound["result"] == "pass",
        "audio check failed " + str(sound["violations"][:2] + sound["pending"][:2]),
    )
    mode = state.get("delivery_mode", "draft")
    require(mode in ("draft", "dual", "mp4"), "unknown delivery mode")
    actual = {}
    if mode != "mp4":
        path = root / state["jianying_draft"]
        require(execution["draft_sha256"] == sha(path), "draft changed since export")
        draft = read(path)
        actual = placements(draft)
        require(
            actual and abs(draft["duration"] * fps / 1e6 - n) <= 1,
            "draft duration differs from screening copy",
        )
    else:
        require(not state.get("jianying_draft"), "unexpected draft in MP4-only mode")
    manifest = read(root / state["creative_review"]["manifest"])
    ranges = {r["id"]: (r["start_frame"], r["end_frame"]) for r in manifest["ranges"]}
    sections = {s["id"]: s for s in plan["segments"]}
    report = []
    comparisons = {k: materials.comparison(s, packet, root) for k, s in sections.items()}
    shown = {k: set() for k in sections}
    for shot in execution["shots"]:
        key = shot["id"]
        start, stop = ranges[key]
        require(
            (shot["start_frame"], shot["end_frame"]) == (start, stop) and 0 <= start < stop <= n,
            "screening range mismatch " + key,
        )
        section = sections[shot["segment_id"]]
        source = section["evidence"]
        anchor = shot["word_index"]
        require(type(anchor) is int and 0 <= anchor < len(packet["words"]), "invalid word index " + key)
        word = packet["words"][anchor]
        require(
            word["text"] == shot["word"]
            and check_subtitles.normalize_text(word["text"])
            in check_subtitles.normalize_text(section["quote_range"]),
            "stale word anchor " + key,
        )
        action = shot["action_frame"]
        require(type(action) is int and start <= action < stop, "action outside shot " + key)
        offset = action - round(word["start"] * fps)
        require(
            not offset or text(shot.get("offset_reason")), f"unexplained offset {offset} frames {key}"
        )
        if actual:
            require(shot.get("placements"), "missing timeline placements " + key)
        mapped = {}
        for row in shot.get("placements", []):
            uid = row["id"]
            require(uid in actual and uid not in mapped, "missing/duplicate timeline clip " + uid)
            seg, mat, track = actual[uid]
            when = seg["target_timerange"]
            a, b = [round(x * fps / 1e6) for x in (when["start"], when["start"] + when["duration"])]
            require(
                [a, b] == row["frames"]
                and a < stop
                and b > start
                and b > a
                and seg["material_id"] == row["material_id"],
                "placement drift " + uid,
            )
            mapped[uid] = actual[uid]
        if key in proofs:
            ev = packet["events"][source["event"]]
            require(
                ev["state"] == source["state"] and ev["scope"] == source["scope"],
                "claim scope mismatch " + key,
            )
            results = comparisons[section["id"]]
            if actual and results:
                links = shot.get("result_clips")
                require(isinstance(links, dict) and links, "missing result clips " + key)
                for name, uid in links.items():
                    require(name in results and uid in mapped, "unknown result clip " + name)
                    materials.check_result(name, results[name], mapped[uid], action, fps, root)
                    shown[section["id"]].add(name)
            elif actual and ev["state"] != "source":
                seg, mat, track = mapped[shot["evidence_clip"]]
                tm = seg["target_timerange"]
                st = seg["source_timerange"]
                require(
                    track["type"] == "video"
                    and Path(mat["path"]).resolve() == (root / ev["source"]).resolve()
                    and not seg.get("reverse")
                    and not seg.get("speed_curve"),
                    "missing or remapped recording " + key,
                )
                at = (action * 1e6 / fps - tm["start"]) / tm["duration"]
                require(
                    0 <= at < 1
                    and ev["start"] <= (st["start"] + at * st["duration"]) / 1e6 < ev["end"],
                    "action misses evidence window " + key,
                )
        facts = shot.get("facts", [])
        if key in proofs and source.get("claims"):
            require([f["claim"] for f in facts] == source["claims"], "missing claim " + key)
        for f in facts:
            require(
                text(f["scope"])
                and text(f["claim"])
                and f["claim"] == f["visible"] == f["verified"]
                and f["scope"] == source.get("scope"),
                "fact mismatch " + key,
            )
        report.append(dict(id=key, offset_frames=offset, facts=facts))
    if actual:
        for segment, results in comparisons.items():
            missing = sorted(set(results) - shown[segment])
            require(not missing, "未装入横评结果 " + "、".join(missing))
    if packet["issues"]["redactions"]:
        geometry = execution.get("checks", {}).get("geometry", {})
        rows = geometry.get("shots", [])
        require(rows, "missing redaction evidence")
        masks = {s["id"]: s for s in rows}
        for item in packet["issues"]["redactions"]:
            key = item["shot"]
            require(
                key in masks
                and masks[key]["timebase"] == "final"
                and (masks[key]["start_frame"], masks[key]["end_frame"]) == ranges[key],
                "redaction scope does not cover shot " + key,
            )
            frames = masks[key]["frames"]
            require(any(f.get("targets") for f in frames), "no privacy target " + key)
    if execution.get("checks") is not None:
        errors = shot_geometry.check(execution["checks"])
        require(not errors, " | ".join(errors))
    if execution.get("subtitles"):
        require(
            (root / execution["subtitles"]).resolve() != (root / state["rough"]["srt"]).resolve(),
            "verify final subtitle export, not rough SRT against itself",
        )
        sub = check_subtitles.evaluate(root / execution["subtitles"], root / state["rough"]["srt"])
        require(sub["result"] == "pass", "subtitle differences " + str(sub["violations"][:3]))
    else:
        require(text(execution.get("no_subtitles_reason")), "missing subtitle check")
    if state.get("revision") or state["phase"] == "revision":
        rev = state["revision"]
        require(actual, "revision requires current draft snapshot")
        snap = read(root / state["engineering_checks"]["jianying"]["report"])
        result = check_revision.compare(read(root / rev["before"]), snap, read(root / rev["scope"]))
        require(result["result"] == "pass", "revision changed protected content")
    return report


def verify(state, root, target):
    plan = read(root / state["director_plan"])
    require(plan.get("contract_version") == 2, "v2 plan required")
    packet = rough(root, state["rough"])
    require(packet["sha256"] == plan["rough_sha256"], "rough cut, words or capture changed")
    sections = {s["id"]: s for s in plan["segments"]}
    scope = state.get("sample_segments", list(sections)) if target == "sample" else list(sections)
    require(
        isinstance(scope, list) and scope and set(scope) <= sections.keys(),
        "unknown or empty sample scope",
    )
    for key in scope:
        s = sections[key]
        quote = check_subtitles.normalize_text(s["quote_range"])
        require(quote and quote in packet["transcript"], "quote not in rough cut " + key)
        e = s["evidence"]
        require(e["status"] in ("confirmed", "illustrative"), "unresolved source " + key)
        materials.comparison(s, packet, root)
        if e["status"] == "confirmed":
            event = packet["events"].get(e["event"])
            require(
                event and event["state"] == e["state"] and event["scope"] == e["scope"],
                "missing evidence, scope or result " + key,
            )
    if target != "sample":
        require(
            state.get("gates", {}).get("storyboard_confirmed", {}).get("plan_sha256")
            == sha(root / state["director_plan"]),
            "storyboard approval out of date",
        )
    if target == "delivery":
        return check_execution(state, root, plan, packet, read(root / state["visual_execution_plan"]))
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", type=Path)
    parser.add_argument(
        "--target", choices=("rough", "screening", *validate_state.GATE_TARGETS), required=True
    )
    parser.add_argument("--details", action="store_true")
    a = parser.parse_args()
    state = read(a.state)
    before = sha(a.state)
    if a.target == "screening":
        result = prepare_screening(state, a.state.resolve().parent)
    elif a.target == "rough":
        result = {
            "result": "pass",
            "rough_sha256": rough(a.state.resolve().parent, state["rough"])["sha256"],
        }
    else:
        result = validate_state.check_gate(state, a.target, a.state)
        if not a.details:
            result.pop("passed_gates", None)
    require(sha(a.state) == before, "state changed during validation")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["result"] != "pass")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"invalid: {exc}")
