"""Count only an explicitly submitted final release, never search the user's movies."""

import fcntl
import re
import subprocess

if __package__:
    from . import library_lifecycle as life
    from .arrange import save
    from .validate_state import check_gate
    from .verify_build import probe, read, require, sha, text
else:
    import library_lifecycle as life
    from arrange import save
    from validate_state import check_gate
    from verify_build import probe, read, require, sha, text


def credit(ledger, keys, episode, proof, used, approved=(), signature=(), originals=None):
    """One finalized issue is one opportunity to use each registered move or skin."""
    require(
        re.fullmatch(r"T[0-9]{3,}", episode) and episode == f"T{int(episode[1:]):03d}",
        "canonical episode required",
    )
    require(
        set(used) <= keys and set(approved) <= set(used) and set(signature) <= keys,
        "unknown method or unsupported approval",
    )
    order = ledger["episode_order"]
    records = ledger.setdefault("settlements", {})
    require(set(order) == set(records), "unverified existing episode history")
    if episode in records:
        require(
            proof == records[episode]["proof"] and sorted(used) == records[episode]["used"],
            "conflicting final release for same episode",
        )
        return False
    require(not any(r["proof"] == proof for r in records.values()), "duplicate release")
    order.append(episode)
    records[episode] = {"proof": proof, "used": sorted(used)}
    for key in keys:
        row = ledger["cards"].setdefault(
            key, dict(card_id=key, registered_at_episode=episode, registered_at=life._now(), uses=[])
        )
        if key in used:
            life.apply_event(ledger, dict(card=key, episode=episode, evidence=proof, use=True))
        if key in approved:
            row["approved_by_yuan"] = True
        if key in signature:
            row["signature"] = True
    pool = ledger.setdefault("candidates", {})
    for name, praised in (originals or {}).items():
        item = pool.setdefault(name, dict(episodes=[], candidate=False))
        item["episodes"].append(episode)
        if praised or (len(order) >= 3 and item["episodes"][-3:] == order[-3:]):
            item["candidate"] = True
    ledger["updated_at"] = life._now()
    for key, row in life.compute_report(ledger)["cards"].items():
        for field in ("status", "last_used_episode", "unused_consecutive_episodes"):
            ledger["cards"][key][field] = row[field]
    return True


def frame(path, number):
    command = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(path),
        "-vf",
        f"select=eq(n\\,{number}),scale=320:240",
        "-frames:v",
        "1",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    image = subprocess.check_output(command)
    require(len(image) == 320 * 240 * 3, "missing release frame")
    return image


def compare(screening, release, ranges):
    fps, count, width, height = probe(screening)
    require(
        probe(release) == (fps, count, width, height), "reconform hand-edited release before settlement"
    )
    samples = {}
    for a, b in ranges:
        require(type(a) is int and type(b) is int and 0 <= a < b <= count, "invalid verification range")
        for n in {a, (a + b) // 2, b - 1}:
            if n in samples:
                continue
            one, two = frame(screening, n), frame(release, n)
            mae = sum(abs(x - y) for x, y in zip(one, two)) / len(one)
            require(mae <= 3, f"release frame {n} differs from reviewed draft")
            samples[n] = round(mae, 4)
    return samples


def settle(receipt, out):
    r = read(receipt)
    root = receipt.resolve().parent
    state_path = root / r["state"]
    state = read(state_path)
    require(
        state.get("workflow_version") == 2
        and r["confirmed_by_yuan"] is True
        and text(r["confirmation"])
        and r["version"] == state["version"]
        and state["episode"] == r["episode"]
        and state.get("jianying_draft"),
        "explicit final draft required",
    )
    require(sha(state_path) == r["state_sha256"], "stale state")
    verdict = check_gate(state, "delivery", state_path)
    require(verdict["result"] == "pass", str(verdict["missing_gates"]))
    base = state_path.resolve().parent
    execution = read(base / state["visual_execution_plan"])
    movie = base / state["creative_review"]["video"]
    release = root / r["published_export"]
    require(
        sha(release) == r["published_sha256"] and r["draft_sha256"] == execution["draft_sha256"],
        "wrong draft or release",
    )
    catalog = read(out / "index.json")
    keys = set(catalog["moves"]) | set(catalog["kits"])
    used = set()
    originals = {}
    ranges = []
    # Require an explicit check of omissions and substitutions, including originals.
    require(
        r.get("placements_reviewed") is True
        and set(r["shots"]) == {s["id"] for s in execution["shots"]},
        "final timeline must cover every shot",
    )
    for shot in execution["shots"]:
        selection = r["shots"][shot["id"]]
        tags = selection["retained"]
        require(set(tags) <= set(shot.get("library_ids", [])), "unbound credit")
        window = (shot["start_frame"], shot["end_frame"])
        if not tags:
            ranges.append(window)
        for key in tags:
            clip = tags[key]
            placed = next((p for p in shot["placements"] if p["id"] == clip), None)
            require(placed, "missing credited clip")
            ranges.append((max(window[0], placed["frames"][0]), min(window[1], placed["frames"][1])))
            used.add(key)
        if selection.get("original"):
            name = selection["original"]
            require(name == shot.get("original") and text(name), "original not in cut")
            originals[name] = originals.get(name, False) or text(selection.get("yuan_praise"))
    samples = compare(movie, release, ranges)
    require(
        sha(state_path) == r["state_sha256"]
        and sha(release) == r["published_sha256"]
        and sha(base / state["jianying_draft"]) == r["draft_sha256"]
        and sha(movie) == execution["video_sha256"],
        "files changed during settlement",
    )
    with (out / ".settlement.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = out / "ledger.json"
        ledger = life.load_ledger(path)
        changed = credit(
            ledger,
            keys,
            r["episode"],
            r["published_sha256"],
            used,
            r.get("approved", []),
            r.get("signature", []),
            originals,
        )
        if changed:
            ledger["settlements"][r["episode"]].update(
                receipt_sha256=sha(receipt), draft_sha256=r["draft_sha256"], frames=samples
            )
            save(path, ledger)
    return dict(
        episode=r["episode"], changed=changed, credited=sorted(used), sampled_frames=len(samples)
    )
