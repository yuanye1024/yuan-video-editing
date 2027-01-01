"""Build and query a local trial index without modifying either source library."""

import argparse
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from urllib.parse import quote

if __package__:
    from . import library_lifecycle as life
    from . import materials, motifs
    from .reference_inventory import OUTPUT, digest, draft_roots, probe, trusted
    from .reference_inventory import sources as allowed_sources
else:
    import library_lifecycle as life
    import materials, motifs
    from reference_inventory import OUTPUT, digest, draft_roots, probe, trusted
    from reference_inventory import sources as allowed_sources

ROOT = Path(__file__).resolve().parents[1]
COMPOSABLE = frozenset(("E1", "E2", "J4", "I3", "F4"))
EXAMPLES = {"F4", "E2", "J4", "E1", "D3"}
SKINS = {
    "大师": "neon-geek-dark",
    "发发华": "light-editorial",
    "大肥鱼": "workfisher-abyss-stage",
    "WorkFisher": "workfisher-abyss-stage",
    "FredTalk": "fred-violet-proof",
    "柱子哥": "tzfilm-semantic-dark",
}
THEMES = ("wireframe", "neon-geek-dark", "light-editorial", "gray-cream-bold-cards")


def read(p):
    return json.loads(Path(p).read_bytes())


def save(p, content):
    p.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(content, str):
        content = json.dumps(content, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    tmp = p.with_suffix(p.suffix + "." + str(os.getpid()) + ".tmp")
    tmp.write_text(content)
    tmp.replace(p)


def resources(public):
    import yaml

    lib, style = public / "视觉素材库", public / "动画风格库"
    records = {}
    for base, kinds in [
        (style, ["expressions", "editing", "styles", "backdrops"]),
        (lib, ["motion", "camera-light", "metaphor"]),
    ]:
        for kind in kinds:
            for path in sorted((base / "cards" / kind).glob("*.md")):
                parts = path.read_text().split("---", 2)
                if len(parts) < 3 or parts[0].strip():
                    continue
                meta = yaml.safe_load(parts[1])
                key = meta["id"]
                if key in records:
                    raise ValueError("duplicate card " + key)
                role = {"styles": "风格", "backdrops": "底材", "metaphor": "道具"}.get(kind, "招式")
                if kind == "editing" and meta.get("method_kind") != "scene_method":
                    role = "整片节奏"
                examples = meta.get("examples") or []
                provenance = []
                for example in examples:
                    if not isinstance(example, dict):
                        continue
                    provenance.append(
                        {
                            "origin": example.get("origin", "待核实"),
                            "episode_or_source": example.get("episode_or_source", "待核实"),
                            "source_level": example.get("source_level", []),
                            "verbatim_quote": example.get("verbatim_quote"),
                            "evidence": example.get("evidence"),
                        }
                    )
                if kind == "expressions":
                    asset_tags = ["表达", "关系", "可替换本期对象"]
                elif kind == "metaphor":
                    asset_tags = ["隐喻", "具象道具", "需替换本期对象"]
                elif kind == "editing":
                    asset_tags = ["剪接方法", "按词锚重定时"]
                elif kind == "motion":
                    asset_tags = ["动效白模", "风格可换"]
                elif kind == "camera-light":
                    asset_tags = ["镜头/光线", "风格可换"]
                elif kind == "styles":
                    asset_tags = ["皮", "整片质感"]
                else:
                    asset_tags = [role]
                entry = records[key] = dict(
                    name=meta["name"],
                    role=role,
                    path=str(path),
                    kind=kind,
                    styles=meta.get("compatible_styles", []),
                    asset_tags=asset_tags,
                    provenance=provenance,
                    intent_refs=meta.get("intent_refs", []),
                    source_status=meta.get("status", "trial"),
                )
                if role == "道具":
                    entry.update(
                        origin=[
                            x.get("episode_or_source", "")
                            for x in examples
                            if isinstance(x, dict)
                        ],
                        hints=meta.get("speech_patterns", []),
                    )
                elif kind == "expressions":
                    entry["hints"] = [
                        x.get("excerpt", "") if isinstance(x, dict) else str(x)
                        for x in (meta.get("speech_triggers") or [])
                    ]
                demo = lib / "demos" / kind / key / "index.html"
                if kind in ("motion", "camera-light") and demo.is_file():
                    entry["demo"] = str(demo)
    presets = lib / "jianying-presets/xiaoding-30/catalog.json"
    for row in read(presets)["presets"]:
        key = row["id"]
        rec = records[key] = dict(name=row["name"], role="剪映预设", kind="native", path=str(presets))
        matches = list(
            (lib / "workshop/native-trial/cases").glob("*_" + key.lower() + "/injected_4x3.json")
        )
        if len(matches) == 1 and (matches[0].parent / "readback.json").is_file():
            result = read(matches[0].parent / "readback.json")
            if result.get("ok") is True:
                rec["structural_only"] = str(matches[0])
    return records


def excerpt(src, target, start, duration=3.0):
    if not 0 <= start < src["seconds"] - 1 or not src["audio"]:
        raise ValueError("invalid AV window: " + src["key"])
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-ss",
                str(start),
                "-i",
                src["path"],
                "-t",
                str(duration),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-vf",
                "scale='min(960,iw)':-2",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                "-n",
                str(target),
            ],
            check=True,
        )
    info = probe(target)
    if not info["audio"] or abs(info["seconds"] - min(duration, src["seconds"] - start)) > 0.15:
        raise ValueError("incomplete clip " + str(target))
    return info["seconds"]


def profile(key, ledger):
    row = ledger["cards"].get(key, {})
    used = {e["episode"] for e in row.get("uses", [])}
    order = ledger["episode_order"]
    recent = bool(used.intersection(order[-3:])) and not row.get("signature")
    return dict(
        uses=len(used),
        last=next((ep for ep in reversed(order) if ep in used), None),
        cold=row.get("status") == "cold",
        recent=recent,
        signature=bool(row.get("signature")),
        status="approved" if len(used) >= 2 and row.get("approved_by_yuan") else "trial",
    )


def build(out=OUTPUT):
    scan = read(out / "scan.json")
    public = out.parents[1]
    catalog = resources(public)
    # Do not treat edited paths in a generated manifest as a new source authorization.
    home = Path.home()
    allowlist = list(allowed_sources(public, home))
    approved = {(name, p) for name, base, pattern, _ in allowlist for p in base.glob(pattern)}
    docs = {p for _, _, _, paths in allowlist for p in paths}
    roots = draft_roots(public, home)
    for row in scan["sources"]:
        if (
            (row["key"], Path(row["path"])) not in approved
            or not trusted(Path(row["path"]), home)
            or any(Path(d) not in docs or not trusted(Path(d), home) for d in row["docs"])
        ):
            raise ValueError("unapproved reference " + row["key"])
    for row in scan["templates"]:
        if row["readable"]:
            path = Path(row["path"])
            if (
                not trusted(path, home)
                or not any(path.is_relative_to(base) for base in roots)
                or path.name not in ("draft_content.json", "template.json", "draft_info.json")
                or digest(path) != row["sha256"]
            ):
                raise ValueError("changed reference template, refresh inventory")
    evidence = motifs.mine(scan)
    ledger = life.load_ledger(out / "ledger.json")
    sources = {s["key"]: s for s in scan["sources"]}
    ranking = sorted(motifs.RECIPES, key=lambda k: (k not in EXAMPLES, -len(evidence[k]), k))
    # One trial per use case. Keep older selected moves available when the ranking changes.
    selected = {k for k in ranking if evidence[k] or motifs.RECIPES[k][5] in sources}
    selected = set([k for k in ranking if k in selected][:20])
    if (out / "index.json").is_file():
        selected.update(read(out / "index.json")["moves"].keys() & motifs.RECIPES.keys())
    moves = {}
    for key in sorted(selected):
        scale, lines, needs, risk, refs, author, start, labels = motifs.RECIPES[key]
        src = sources.get(author)
        if not src:
            raise ValueError("reference missing: " + author)
        ids = refs.split()
        links = [catalog[i] for i in ids]
        clip = out / "clips" / f"{key}-{src['sha256'][:12]}-{start}.mp4"
        if not clip.exists() and digest(Path(src["path"])) != src["sha256"]:
            raise ValueError("reference changed, refresh inventory")
        length = excerpt(src, clip, start)
        visual, cut, sound = lines.split("｜")
        title = motifs.SEEDS[key]
        moves[key] = dict(
            id=key,
            name=title,
            scale=scale,
            needs=needs,
            picture=visual,
            cut=cut,
            sound=sound,
            risk=risk,
            assets=ids,
            slots=labels.split("/"),
            demo=next((x["demo"] for x in links if "demo" in x), None),
            source=author,
            start=start,
            duration=length,
            clip=str(clip),
            source_sha256=src["sha256"],
            hits=len(evidence[key]),
            **profile(key, ledger),
        )
        modes = ["[原声参考](../../clips/" + clip.name + ") " + author + " " + str(start) + " 秒"]
        if key in COMPOSABLE:
            modes.append("[可换槽的代码示例](shot.json)（独立无声层）")
            save(
                out / "moves" / key / "shot.json",
                dict(id=key, skin="wireframe", slots=moves[key]["slots"], frames=90),
            )
        for link in links:
            label = "参考说明"
            path = link["path"]
            if "demo" in link:
                label, path = "换皮白模", link["demo"]
            elif "structural_only" in link:
                label, path = "剪映片段，仅结构回读", link["structural_only"]
            elif link["kind"] == "native":
                label = "预设说明，待实测"
            modes.append(
                f"[{link['name']}]({quote(os.path.relpath(path, out / 'moves' / key))})（{label}）"
            )
        save(
            out / "moves" / key / "card.md",
            f"""# {title} · {scale}

**观众变化**　{next(g["name"] for g in motifs.GROUPS if g["id"] == key[0])}，用「{title}」实现。

**适合的料**　{needs}。

**声画顺序建议**　画面先后为「{visual}」。{cut}。{sound}。时间跟本期口播。

**能用的做法**　{"。".join(modes)}。白模验证动作，剪映应用效果另验。

**容易失效**　{risk}。
""",
        )
    kits = {k: dict(v, **profile(k, ledger)) for k, v in catalog.items() if v["role"] == "风格"}
    pilot = public / "动画风格库/剪辑参考/neon-geek-dark/kit/pilot/index.html"
    if pilot.exists():
        kits["neon-geek-dark"]["pilot"] = str(pilot)
    for key, m in moves.items():
        if key in COMPOSABLE:
            m["template"] = str(out / "move.html")
            m["spec"] = str(out / "moves" / key / "shot.json")
            m["compose"] = f"python scripts/arrange.py compose '{m['spec']}' --out {key}.mp4"
    windows = read(out / "windows.json")["records"] if (out / "windows.json").exists() else []
    data = dict(
        version=2,
        windows=[
            {k: r[k] for k in ("key", "clip", "start", "length")}
            for r in windows
            if r["key"] in sources and r["sha256"] == sources[r["key"]]["sha256"]
        ],
        groups=motifs.GROUPS,
        moves=moves,
        kits=kits,
        resources=catalog,
        brand=str(public / "动画风格库/cards/brand-genes.md"),
        candidates=ledger.get("candidates", {}),
        seed_hits={key: len(v) for key, v in evidence.items()},
    )
    save(out / "evidence.json", evidence)
    save(out / "index.json", data)
    web = {
        "groups": motifs.GROUPS,
        "moves": list(moves.values()),
        "pilot": kits["neon-geek-dark"].get("pilot"),
    }

    def link(path):
        return quote(os.path.relpath(path, out)) if path else None

    web["pilot"] = link(web["pilot"])
    web["windows"] = [dict(r, clip=link(r["clip"])) for r in data["windows"] if r["clip"]]
    web["moves"] = [
        dict(
            m,
            clip=link(m["clip"]),
            demo=link(m["demo"]),
            spec=link(m.get("spec")),
            native=any(catalog[x].get("structural_only") for x in m["assets"]),
        )
        for m in web["moves"]
    ]
    save(out / "move.html", (ROOT / "assets/move.html").read_text())
    page = (
        (ROOT / "assets/arrange.html")
        .read_text()
        .replace("/*INDEX*/", json.dumps(web, ensure_ascii=False).replace("<", r"\u003c"))
    )
    save(out / "index.html", page)
    return dict(
        moves=len(moves),
        catalog=dict(Counter(r["role"] for r in catalog.values())),
        native_trials=sum("structural_only" in r for r in catalog.values()),
        page=str(out / "index.html"),
    )


def props_for(data, subject):
    # Provenance stays on the card. Never visit an example's linked episode or personal media.
    anchors = {
        "human-relay-megaphone": "传话筒|来回复制|人工中转",
        "tools-crush-zero-collab": "工具.{0,6}(?:叠|配合|协作)|叠罗汉",
        "weekly-quota-burn-lock": "周额度|配额用光|额度水柱",
        "dough-water-dilution": "面团|面粉|算力.{0,6}摊薄",
        "MET-FK-06": "甲方|便利贴|返工意见",
    }

    def pairs(line):
        return {
            line[i : i + 2]
            for i in range(len(line) - 1)
            if re.fullmatch(r"[\u4e00-\u9fff]{2}", line[i : i + 2])
        }

    terms = pairs(subject)
    ranking = []
    for key, rec in data["resources"].items():
        if rec["role"] != "道具":
            continue
        evidence = rec["name"] + " ".join(str(x) for x in rec.get("hints", []))
        n = len(terms & pairs(evidence))
        if key in anchors and re.search(anchors[key], subject):
            n += 20
        if n >= 2:
            ranking.append((-n, key))
    return [dict(id=k, **data["resources"][k]) for _, k in sorted(ranking)[:2]]


def query(data, sentence, assets="", skin="", include_cold=False, history=()):
    skin = SKINS.get(skin, skin)
    if skin and skin not in data["kits"] and skin != "wireframe":
        raise ValueError("未找到风格 " + skin)
    choices, blocked = [], []
    for key, m in data["moves"].items():
        if m["cold"] and not include_cold:
            continue
        pattern = motifs.PATTERNS[key]
        cues = set(re.findall(pattern, sentence, re.I))
        if not cues:
            continue
        fit, reason, alternative = materials.assess(key, sentence, assets)
        if fit == "missing":
            blocked.append(dict(id=key, name=m.get("name", key), reason=reason, alternative=alternative))
            continue
        score = 4 * len(cues) + (2 if fit == "reported" else 0)
        if (
            key == "E1"
            and re.search("之前|以前|原来|原版|改前", sentence)
            and re.search("现在|之后|如今|新版", sentence)
        ):
            score += 8
        if key == "E2" and re.search(
            "三份|三家|横评|哪家|哪款|哪一个|哪个|多家|同题", sentence
        ):
            score += 7
        if key == "D3" and cues:
            score += 8
        if key == "F4" and cues:
            score += 6
        if key == "J4" and re.search("领取|评论|私信|回复|下载|发你", sentence):
            score += 7
        note = []
        if m["recent"]:
            note.append("最近三期用过")
        if list(history)[-2:] == [key, key] and not m["signature"]:
            note.append("本期连续第三次，留意重复")
        choices.append((bool(note), -score, key, fit, note))
    results = []
    for _, _, key, fit, note in sorted(choices)[:3]:
        m = data["moves"][key]
        items = [dict(id=a, **data["resources"][a]) for a in m["assets"]]
        if key == "D3":
            items.extend(props_for(data, sentence + assets))
        results.append(dict(m, fit=fit, options=items, notes=note, card="moves/" + key + "/card.md"))
    fallback = "可自由原创" if results else "无合适候选，直接原创"
    if not results and blocked:
        fallback = blocked[0]["alternative"]
    return dict(
        choices=results,
        blocked=blocked,
        skin=data["kits"].get(skin),
        rhythm=[
            r["path"]
            for r in data["resources"].values()
            if r["role"] == "整片节奏" and skin in r["styles"]
        ],
        fallback=fallback,
    )


def bind(path, segment_id):
    """Send the editor one checked comparison, never the rest of the project."""
    if __package__:
        from . import validate_director_plan, verify_build
    else:
        import validate_director_plan, verify_build
    root = path.resolve().parent
    state = read(path)
    plan_path = root / state["director_plan"]
    digest = verify_build.sha(plan_path)
    plan = read(plan_path)
    validate_director_plan.validate(plan)
    if (state.get("workflow_version") != 2 or plan["version"] != state["version"]
            or plan["plan_basis"] != state["plan_basis"]):
        raise ValueError("导演方案与当前项目版本不符")
    section = next((s for s in plan["segments"] if s["id"] == segment_id), None)
    if not section:
        raise ValueError("找不到段落 " + segment_id)
    packet = verify_build.rough(root, state["rough"])
    if plan["rough_sha256"] != packet["sha256"]:
        raise ValueError("底片或结果已变动，请重新核对")
    quote = verify_build.check_subtitles.normalize_text(section["quote_range"])
    if not quote or quote not in packet["transcript"]:
        raise ValueError("本段口播与底片不符")
    results = materials.comparison(section, packet, root)
    if not results:
        raise ValueError("此段未绑定实测对比结果")
    inputs = []
    for name, event in results.items():
        source = root / event["source"]
        inputs.append(dict(subject=name, event=event["id"], source=str(source),
                           sha256=packet["files"]["source:" + str(source)],
                           start=event["start"], end=event["end"], state=event["state"],
                           label=f'{name} {event["display"]}' if event.get("display") else name))
    if digest != verify_build.sha(plan_path) or read(path) != state:
        raise ValueError("取件过程中版本已变化")
    return dict(version=state["version"], segment_id=segment_id, scope=section["evidence"]["scope"],
                director_sha256=digest, inputs=inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("build")
    q = sub.add_parser("query")
    q.add_argument("sentence")
    q.add_argument("--assets", default="")
    q.add_argument("--skin", default="")
    q.add_argument("--include-cold", action="store_true")
    q.add_argument("--history", nargs="*", default=[])
    b = sub.add_parser("bind")
    b.add_argument("state", type=Path)
    b.add_argument("segment")
    c = sub.add_parser("compose")
    c.add_argument("spec", type=Path)
    c.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("settle")
    s.add_argument("receipt", type=Path)
    a = parser.parse_args()
    if a.action == "build":
        result = build()
    elif a.action == "bind":
        try:
            result = bind(a.state, a.segment)
        except (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            parser.error(str(exc))
    elif a.action == "compose":
        if __package__:
            from .compose import compose
        else:
            from compose import compose
        result = compose(a.spec, a.out, OUTPUT)
    elif a.action == "settle":
        if __package__:
            from .settle import settle
        else:
            from settle import settle
        result = settle(a.receipt, OUTPUT)
        build()
    else:
        result = query(
            read(OUTPUT / "index.json"), a.sentence, a.assets, a.skin, a.include_cold, a.history
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
