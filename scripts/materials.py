"""Planning hints are advisory. Only a project's bound events can support a claim."""

import json
import re
from pathlib import Path


def count(text, unit):
    match = re.search(r"(\d+|[一二两三四五六七八九十])\s*(?:" + unit + ")", text)
    if match:
        token = match[1].replace("两", "二")
        return int(token) if token.isdecimal() else "零一二三四五六七八九十".index(token)


def compared_count(line):
    expected = count(line, "家|款|个工具|种工具|套方案|份结果|组结果|个结果|个模型")
    # “哪一家更好” asks about the winner, not the size of the field.
    return expected if expected and expected >= 2 else None


NO_RESULT = re.compile(
    r"(?:没有|缺少?|没录到?|未拍到?|看不到|还没出|暂无|无)(?:最终|实际|完成后的?)?(?:结果|输出|成品|反馈|名单)"
    r"|(?:结果页?|输出)(?:没录到?|缺失|还没出|未出现)"
    r"|^(?:只有|仅有|只录到?|仅)(?:加载中?|转圈|等待|输入)(?:画面|页面|截图|框|过程)?(?:$|[，,。；;])"
)

# Only explicit contradictions disqualify an idea. Do not use these hints at delivery.
SHORTAGES = {
    "E1": (r"(?:只有|仅有|只剩|只录了?)(?:新|旧|改后|改前|现在|之前|之后)|(?:没有|缺)(?:新|旧|改前|改后|之前|之后)",
           "缺少同一对象的另一版", "先展示现有版本，补录另一版后再做对照。"),
    "C3": (r"(?:没有|缺少?|没录到?)(?:提示词|输入|原文)", "缺输入原文", "只展示已录到的操作，补原文后再讲输入。"),
    "F4": (r"(?:没有|缺少?|不清楚)(?:单价|数量|计价周期|价格|账单)", "缺计价依据", "先讲收费方式，暂缓列总价。"),
    "J4": (r"(?:没有|缺少?|未准备)(?:资源|链接|资料包|领取方式)", "缺资源或领取方式", "只预告资源，确认可领取后再引导。"),
}


def assess(key, sentence, assets):
    """Return (fit, reason, alternative). Reported means described, never verified."""
    raw = re.sub(r"\s+", "", assets)
    if not raw:
        return "unknown", "", ""
    if key in ("A1", "C2", "E2", "F1") and NO_RESULT.search(raw):
        return "missing", "未录到结果", "保留提问或实际等待过程，补同次输出后再展示结果。"
    if key in SHORTAGES:
        pattern, reason, action = SHORTAGES[key]
        if re.search(pattern, raw):
            return "missing", reason, action
    if key == "E2":
        if re.search(r"不同题|不是同一|条件不一|题目不同|输入不同|口径不同|同一.{0,4}不一致", raw):
            return "missing", "各家比较条件不同", "先分别演示，按同一条件重跑后再并排。"
        need = compared_count(sentence) or 2
        have = count(raw, "份(?:可比|同题)?(?:结果|输出)|个结果|家结果|组结果|款结果")
        if have is None:
            have = count(raw, "份|个结果|家|组结果|款")
        missing = re.search(
            r"(?:还缺|缺少?|没有|未提供|没录到|少了)"
            r"([A-Za-z甲乙丙丁][A-Za-z0-9甲乙丙丁、和与]*|[一二两三四五六七八九\d]+[份家组]|另外[一二两三\d]+家)",
            raw,
        )
        missing = missing or re.search(r"([A-Za-z甲乙丙丁]+)的?(?:结果)?(?:没录到|没拍|缺失)", raw)
        listed = re.search(
            r"(?:只有|仅有|只剩|仅有了|只拿到)([A-Za-z甲乙丙丁]+(?:[、和与][A-Za-z甲乙丙丁]+)*)"
            r"(?:的?结果|的?输出|$|[，,。；;])", raw,
        )
        if listed:
            have = len(set(re.split("[、和与]", listed[1].casefold())))
        if missing or (have is not None and have < need):
            detail = "缺 " + missing[1] if missing else f"至少需要 {need} 份结果，现有 {have} 份"
            return "missing", detail, "先展示已有的单项结果或保留提问，补齐同题结果再横评。"
        if have is not None and re.search(r"结果|输出|成品", raw):
            return "reported", "", ""
    return "unknown", "", ""


def comparison(section, packet, root):
    """Resolve the director's subject -> event map from this cut, never from search hints."""
    evidence = section["evidence"]
    results = evidence.get("results")
    if results is None and section.get("selected_method") != "E2":
        return {}
    if evidence["status"] == "illustrative" and results is None:
        return {}
    if evidence["status"] != "confirmed" or not isinstance(results, dict):
        raise ValueError("横评缺逐家结果 " + section["id"])
    expected = compared_count(section["quote_range"])
    if len(results) < 2 or (expected is not None and len(results) != expected):
        raise ValueError(f"横评需要 {expected or '至少两'} 份同题结果，收到 {len(results)} 份")
    primary = packet["events"].get(evidence["event"])
    if not primary or primary["state"] != evidence["state"]:
        raise ValueError("横评主证据缺失或状态不符")
    if evidence["event"] not in results.values():
        raise ValueError("横评主证据未列入结果")
    found, seen, names = {}, {}, set()
    for name, event_id in results.items():
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError(f"{name} 缺结果编号")
        clean = name.strip().casefold()
        if not clean or clean in names or name != name.strip():
            raise ValueError("横评对象名为空或重复")
        names.add(clean)
        event = packet["events"].get(event_id)
        if not event or event.get("subject") != name or event["scope"] != evidence["scope"]:
            raise ValueError(f"{name} 缺少同题结果，核对来源、名字和比较条件")
        still = event["state"] == "source"
        if not (event["state"] == "output" or (still and event.get("role") == "result")):
            raise ValueError(f"{name} 要用实际输出，输入或加载过程不能作结果")
        source = root / event["source"]
        digest = packet["files"]["source:" + str(source)]
        intervals = seen.setdefault(digest, [])
        if any(still or other_still or (event["start"] < end and start < event["end"])
               for other_still, start, end in intervals):
            raise ValueError(f"{name} 重用了其他对象的同一份结果")
        intervals.append((still, event["start"], event["end"]))
        if source.stat().st_size == 0:
            raise ValueError(f"{name} 结果文件为空")
        if event.get("metric") == "bytes" and event.get("display") != f"{source.stat().st_size} B":
            raise ValueError(f"{name} 字节数与源文件不一致")
        found[name] = event
    return found


def check_result(name, event, placement, action, fps, root):
    """Check the actual media or native text and its span, not an editor's checklist."""
    segment, material, track = placement
    tm = segment["target_timerange"]
    at = (action * 1e6 / fps - tm["start"]) / tm["duration"]
    if (not 0 <= at < 1 or track.get("is_hidden") or track.get("is_muted")
            or segment.get("visible") is False or (segment.get("clip") or {}).get("alpha", 1) <= 0):
        raise ValueError(f"{name} 结果未在指定时间显示")
    if track["type"] == "text" and event["state"] == "source":
        label = event.get("display")
        content = material["content"]
        if isinstance(content, str):
            content = json.loads(content)
        if not label or content.get("text") != f"{name} {label}":
            raise ValueError(f"{name} 上屏文字与结果不符")
        return
    if (track["type"] != "video" or Path(material["path"]).resolve() != (root / event["source"]).resolve()
            or segment.get("reverse") or segment.get("speed_curve")):
        raise ValueError(f"{name} 上屏素材与结果不符")
    if event["state"] == "output":
        source = segment["source_timerange"]
        time = (source["start"] + at * source["duration"]) / 1e6
        if not event["start"] <= time < event["end"]:
            raise ValueError(f"{name} 未显示结果时段")
