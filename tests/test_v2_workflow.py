"""Synthetic, offline end-to-end checks. No access to personal projects."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import jsonschema

from scripts.arrange import bind as bind_inputs
from scripts.arrange import profile, query, read
from scripts import materials
from scripts.library_lifecycle import empty_ledger, record
from scripts.reference_inventory import trusted
from scripts.scan_reference_inputs import scan
from scripts.settle import credit, settle
from scripts.snapshot_jianying import snapshot
from scripts.validate_director_plan import validate
from scripts.validate_state import check_gate
from scripts.verify_build import (
    audible,
    check_execution,
    expand,
    prepare_screening,
    rough,
    sha,
)
from tests.creative_fixtures import make_project, save, screen

ROOT = Path(__file__).resolve().parents[1]


class V2Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name).resolve()
        self.file = root / "state.json"
        self.state = state = dict(
            phase="edit",
            version="v2-test",
            approved=["style"],
            protected=["logo"],
            authorization={"editable": ["S02"], "forbidden": ["logo"]},
            next_action=["render"],
            open_risks=[],
            gates={
                k: dict(confirmed=True, evidence="test", artifact=k)
                for k in ("style_confirmed", "storyboard_confirmed", "keyframe_sample_confirmed")
            },
        )
        make_project(self.file, state, "final")
        # Fixtures begin with a silent synthetic movie. Create a separate screening export.
        movie = root / "screen.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(root / "clip.mp4"),
                "-f",
                "lavfi",
                "-i",
                "sine=duration=1:frequency=440",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                str(movie),
            ],
            check=True,
        )
        state.update(
            workflow_version=2,
            episode="T101",
            rough=dict(
                cut="screen.mp4",
                words="words.json",
                srt="voice.srt",
                events="events.json",
                issues="issues.json",
            ),
            visual_execution_plan="execution.json",
            jianying_draft="draft.json",
        )
        state["creative_review"].update(video=movie.name, manifest="final/manifest.json")
        state["gates"]["opening_sample_confirmed"] = dict(
            confirmed=True, range="opening", evidence="test"
        )
        (root / "voice.srt").write_text(
            "1\n00:00:00,000 --> 00:00:00,500\n点开\n\n2\n00:00:00,500 --> 00:00:01,000\n完成\n"
        )
        shutil.copyfile(root / "voice.srt", root / "exported.srt")
        save(
            root / "words.json",
            [dict(text="点开", start=0, end=0.4), dict(text="完成", start=0.5, end=0.95)],
        )
        save(root / "issues.json", dict(omissions=[], redactions=[]))
        save(
            root / "events.json",
            [dict(id="R", scope="本次", state="output", start=0.5, end=1, source=movie.name)],
        )
        self.packet = rough(root, state["rough"])
        self.plan = plan = dict(
            contract_version=2,
            version=state["version"],
            plan_basis=state["plan_basis"],
            rough_sha256=self.packet["sha256"],
            synopsis=dict(
                takeaway="成了", journey="实测", highlights=["甲"], gaps=[], skin_adjustments="试用"
            ),
            open_risks=[],
            segments=[
                dict(
                    id="A",
                    quote_range="点开",
                    audience_change="知道入口",
                    content=dict(object="门", action="开", result="开了"),
                    evidence=dict(status="illustrative", reason="说明过程"),
                ),
                dict(
                    id="B",
                    quote_range="完成",
                    audience_change="看到输出",
                    content=dict(object="任务", action="执行", result="完成"),
                    evidence=dict(
                        status="confirmed", event="R", state="output", scope="本次", claims=["5人"]
                    ),
                ),
            ],
        )
        save(root / "plan.json", plan)
        ph = sha(root / "plan.json")
        state["gates"]["storyboard_confirmed"]["plan_sha256"] = ph
        tm = dict(start=0, duration=1000000)
        self.draft = draft = dict(
            duration=1000000,
            materials=dict(videos=[dict(id="film", path=str(movie))]),
            tracks=[
                dict(
                    id="track",
                    type="video",
                    name="实录",
                    segments=[
                        dict(id="placed", material_id="film", target_timerange=tm, source_timerange=tm)
                    ],
                )
            ],
        )
        save(root / "draft.json", draft)
        dh = sha(root / "draft.json")
        save(root / "snap.json", snapshot(draft, dh, sha(movie)))
        state["engineering_checks"]["jianying"] = dict(
            applicable=True, report="snap.json", report_sha256=sha(root / "snap.json")
        )
        self.execution = ex = dict(
            version=state["version"],
            video_sha256=sha(movie),
            draft_sha256=dh,
            director_sha256=ph,
            subtitles="exported.srt",
            shots=[
                dict(
                    id="S0" + str(i + 1),
                    segment_id="AB"[i],
                    start_frame=5 * i,
                    end_frame=5 * i + 5,
                    word_index=i,
                    word=["点开", "完成"][i],
                    action_frame=5 * i,
                    placements=[dict(id="placed", material_id="film", frames=[0, 10])],
                    library_ids=["F1"],
                )
                for i in range(2)
            ],
        )
        ex["shots"][1].update(
            evidence_clip="placed",
            facts=[dict(scope="本次", claim="5人", verified="5人", visible="5人")],
        )
        save(root / "execution.json", ex)
        prepare_screening(state, root)
        save(self.file, state)

    def gate(self, target="sample"):
        return check_gate(self.state, target, self.file)

    def test_scope_and_basis(self):
        self.assertEqual(self.gate("full_expansion")["result"], "pass")
        self.state["sample_segments"] = ["A"]
        self.plan["segments"][1]["evidence"] = dict(status="source_gap", reason="结果未录")
        save(self.root / "plan.json", self.plan)
        self.assertEqual(self.gate()["result"], "pass")
        self.assertEqual(self.gate("full_expansion")["result"], "fail")
        self.state["sample_segments"] = ["B"]
        self.assertIn("unresolved", str(self.gate()))
        self.plan["segments"][1]["intent"] = "改口径"
        with self.assertRaisesRegex(ValueError, "sole segment"):
            validate(self.plan)

    def test_partial_sample_keeps_unscoped_gap(self):
        self.state["sample_segments"] = ["A"]
        self.state["source_gaps"] = [{"segment_id": "B", "reason": "未录"}]
        self.assertEqual(self.gate()["result"], "pass")
        for gap in ("结果没录", {"segment_id": "unknown"}, {"reason": "没录"}):
            self.state["source_gaps"] = [gap]
            self.assertIn("source_gap_resolved", str(self.gate()))

    def test_three_way_sources_and_actual_draft_values(self):
        section = self.plan["segments"][1]
        section["selected_method"] = "E2"
        source = section["evidence"]
        save(self.root / "plan.json", self.plan)
        self.assertIn("缺逐家结果", str(self.gate()))
        self.state["sample_segments"] = ["A"]
        self.assertEqual(self.gate()["result"], "pass")
        self.state["sample_segments"] = ["B"]
        source.update(results={}, state="source", event="甲", claims=[])
        events, clips = [], {}
        self.draft["materials"]["texts"] = []
        shot = self.execution["shots"][1]
        shot.update(result_clips=clips, facts=[])
        for n, name in enumerate("甲乙丙", 1):
            path = self.root / name
            path.write_bytes(b"x" * n)
            events.append(dict(id=name, subject=name, state="source", scope="本次", role="result",
                               source=name, start=0, end=1, display=f"{n} B", metric="bytes"))
            source["results"][name] = name
            clips[name] = name
            self.draft["materials"]["texts"].append(dict(id=name, content=dict(text=f"{name} {n} B")))
            placement = dict(id=name, material_id=name, target_timerange=dict(start=500000, duration=500000))
            self.draft["tracks"].append(dict(type="text", segments=[placement]))
            shot["placements"].append(dict(id=name, material_id=name, frames=[5, 10]))

        def bind():
            save(self.root / "events.json", events)
            self.packet = rough(self.root, self.state["rough"])
            self.plan["rough_sha256"] = self.packet["sha256"]
            save(self.root / "plan.json", self.plan)
            self.execution["director_sha256"] = sha(self.root / "plan.json")

        def check():
            save(self.root / "draft.json", self.draft)
            self.execution["draft_sha256"] = sha(self.root / "draft.json")
            check_execution(self.state, self.root, self.plan, self.packet, self.execution)

        bind()
        self.assertEqual(self.gate()["result"], "pass")
        check()
        result = bind_inputs(self.file, "B")
        self.assertEqual([r["label"] for r in result["inputs"]], ["甲 1 B", "乙 2 B", "丙 3 B"])
        self.assertNotIn("segments", result)
        for key, value, reason in [("subject", "甲", "同题"), ("scope", "另一题", "同题"),
                                   ("source", "甲", "重用"), ("role", "loading", "实际输出"),
                                   ("display", "9 B", "字节数")]:
            original = events[1][key]
            events[1][key] = value
            bind()
            self.assertIn(reason, str(self.gate()))
            events[1][key] = original
        bind()
        del clips["乙"]
        with self.assertRaisesRegex(ValueError, "未装入横评结果 乙"):
            check()
        clips["乙"] = "乙"
        self.draft["materials"]["texts"][1]["content"]["text"] = "乙 23 B"
        with self.assertRaisesRegex(ValueError, "上屏文字"):
            check()

    def test_changed_recording_or_stale_approval(self):
        self.state["gates"]["storyboard_confirmed"]["plan_sha256"] = "stale"
        self.assertIn("out of date", str(self.gate("batch_production")))
        self.state["rough"]["cut"] = "clip.mp4"
        self.assertIn("capture changed", str(self.gate()))
        with self.assertRaisesRegex(ValueError, "silent"):
            audible(self.root / "clip.mp4")

    def test_wrong_fact_missing_track_and_loading(self):
        def check():
            check_execution(self.state, self.root, self.plan, self.packet, self.execution)

        check()
        shot = self.execution["shots"][1]
        shot["facts"][0]["visible"] = "23人"
        with self.assertRaisesRegex(ValueError, "fact mismatch"):
            check()
        shot["facts"][0]["visible"] = "5人"
        shot["placements"][0]["id"] = "dropped"
        with self.assertRaisesRegex(ValueError, "missing/duplicate"):
            check()
        shot["placements"][0]["id"] = "placed"
        self.packet["events"]["R"]["state"] = "processing"
        with self.assertRaisesRegex(ValueError, "scope mismatch"):
            check()
        self.packet["events"]["R"].update(state="output", start=0.7)
        with self.assertRaisesRegex(ValueError, "misses evidence"):
            check()
        self.execution["shots"][0]["segment_id"] = "B"
        with self.assertRaisesRegex(ValueError, "missing director"):
            expand(self.plan, self.execution)

    def test_multiple_shots_can_share_one_segment_and_one_result(self):
        from scripts.verify_build import proof_shots

        self.plan["segments"] = self.plan["segments"][1:]
        self.plan["segments"][0]["quote_range"] = "点开完成"
        self.execution["shots"][0]["segment_id"] = "B"
        self.assertEqual(set(expand(self.plan, self.execution)), {"S01", "S02"})
        self.assertEqual(proof_shots(self.plan, self.execution), {"S02"})
        self.execution["shots"][1].pop("evidence_clip")
        with self.assertRaisesRegex(ValueError, "lacks evidence"):
            proof_shots(self.plan, self.execution)

    def test_review_does_not_accept_an_old_export_as_new(self):
        from scripts.settle import compare

        altered = self.root / "altered.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "color=c=white:size=160x120:rate=10:duration=1",
                "-c:v",
                "libx264",
                str(altered),
            ],
            check=True,
        )
        with self.assertRaisesRegex(ValueError, "differs from reviewed draft"):
            compare(self.root / "screen.mp4", altered, [(0, 10)])
        self.execution["shots"][0]["action_frame"] = 2
        with self.assertRaisesRegex(ValueError, "offset 2 frames"):
            check_execution(self.state, self.root, self.plan, self.packet, self.execution)
        self.execution["shots"][0]["offset_reason"] = "有意让声音先到"
        check_execution(self.state, self.root, self.plan, self.packet, self.execution)

    def test_release_requires_independent_review_and_same_version(self):
        for name, payload in [
            ("director_plan", self.plan),
            ("project_state", self.state),
            ("visual_execution_plan", self.execution),
        ]:
            jsonschema.validate(payload, read(ROOT / "schemas" / (name + ".schema.json")))
        self.assertEqual(self.gate("delivery")["result"], "fail")
        screen(self.file)
        path = self.root / "final/review_record.json"
        report = read(path)
        report["review_scope"].update(pending=0, **{"pass": 2})
        for r in report["ranges"]:
            if "required_state" in r:
                r["observed_state"] = r["required_state"]
            r.update(
                silent_description="test",
                match="pass",
                detail_evidence="test frames",
                observed=dict(object="box", action="move", result="moved"),
                evidence=[
                    dict(start=r["start"], end=r["end"], source="test playback", continuous=True)
                ],
            )
        for item in report["passes"].values():
            item.update(status="pass", evidence="test")
        report["passes"]["playback"]["audio_verified"] = True
        save(path, report)
        self.assertEqual(self.gate("delivery")["result"], "pass", self.gate("delivery"))
        self.state["delivery_mode"] = "dual"
        self.assertIn("draft requires delivery_consistency", str(self.gate("delivery")))
        self.state["delivery_mode"] = "draft"
        shutil.copyfile(self.root / "screen.mp4", self.root / "export.mp4")
        save(self.root / "index.json", dict(moves={"F1": {}, "F2": {}}, kits={}))
        receipt = self.root / "release.json"
        evidence = dict(
            confirmed_by_yuan=True,
            confirmation="test",
            episode="T101",
            version="v2-test",
            state="state.json",
            state_sha256=sha(self.file),
            published_export="export.mp4",
            draft_sha256=self.execution["draft_sha256"],
            published_sha256=sha(self.root / "export.mp4"),
            placements_reviewed=True,
            shots={"S01": dict(retained={}), "S02": dict(retained={"F1": "placed"})},
        )
        save(receipt, evidence)
        self.assertEqual(settle(receipt, self.root)["credited"], ["F1"])
        self.assertFalse(settle(receipt, self.root)["changed"])
        ledger = read(self.root / "ledger.json")
        jsonschema.validate(ledger, read(ROOT / "schemas/library_lifecycle.schema.json"))
        self.assertEqual(profile("F1", ledger)["uses"], 1)
        self.assertEqual(ledger["cards"]["F2"]["unused_consecutive_episodes"], 1)
        evidence["shots"]["S02"]["retained"] = {"F2": "placed"}
        save(receipt, evidence)
        with self.assertRaisesRegex(ValueError, "unbound"):
            settle(receipt, self.root)
        self.draft["duration"] += 10
        save(self.root / "draft.json", self.draft)
        self.assertIn("draft changed", str(self.gate("delivery")))


class IndexTests(unittest.TestCase):
    def test_seven_unused_then_revive_and_promote(self):
        ledger = empty_ledger()
        keys = {"A", "B"}
        for i in range(1, 8):
            credit(ledger, keys, f"T00{i}", str(i), {"A"}, ["A"], originals={"new": False})
            self.assertEqual(profile("B", ledger)["cold"], i == 7)
        self.assertTrue(ledger["candidates"]["new"]["candidate"])
        self.assertEqual(profile("A", ledger)["status"], "approved")
        self.assertTrue(profile("A", ledger)["recent"])
        self.assertFalse(credit(ledger, keys, "T007", "7", {"A"}))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            credit(ledger, keys, "T007", "other", {"B"})
        credit(ledger, keys | {"C"}, "T008", "8", {"B"}, signature=["B"])
        self.assertEqual(ledger["cards"]["C"]["unused_consecutive_episodes"], 1)
        self.assertFalse(profile("B", ledger)["cold"])
        self.assertFalse(profile("B", ledger)["recent"])

    def test_local_privacy_and_duplicate_scopes(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            draft = home / "draft"
            draft.mkdir()
            private = home / "T105-自有"
            private.mkdir()
            save(private / "template.json", {"tracks": []})
            (draft / "template.json").symlink_to(private / "template.json")
            self.assertFalse(trusted(draft / "template.json", home))
            self.assertFalse(scan([], [draft, private])["entries"])
            with self.assertRaisesRegex(ValueError, "production"):
                record(home / "编排库/ledger.json", [])

    def test_props_require_a_metaphor_and_keep_their_source(self):
        resource = dict(role="道具", name="人工中转传话筒", origin=["T060《纸条搭档》"])
        data = dict(
            moves={
                k: dict(id=k, recent=False, cold=False, signature=False, assets=[])
                for k in ("D3", "J4", "C3")
            },
            resources={"human-relay-megaphone": resource},
            kits={},
        )
        result = query(data, "我成了人工传话筒，每天来回复制")["choices"]
        self.assertEqual(result[0]["id"], "D3")
        self.assertEqual(result[0]["options"][0]["origin"], resource["origin"])
        self.assertNotIn("J4", [m["id"] for m in result])
        self.assertEqual(query(data, "请复制提示词")["choices"][0]["options"], [])

    def test_compare_recording_windows(self):
        event = dict(state="output", scope="同题", source="take.mp4")
        packet = dict(events={
            "one": dict(event, subject="A", start=0, end=1),
            "two": dict(event, subject="B", start=1, end=2),
        })
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "take.mp4"
            path.write_bytes(b"test")
            packet["files"] = {"source:" + str(path): sha(path)}
            section = dict(quote_range="两款工具哪家好", evidence=dict(
                status="confirmed", event="one", state="output", scope="同题",
                results={"A": "one", "B": "two"}))
            result = materials.comparison(section, packet, root)
            span = dict(start=0, duration=2000000)
            segment = dict(target_timerange=span, source_timerange=span)
            clip = (segment, dict(path=str(path)), dict(type="video"))
            materials.check_result("B", result["B"], clip, 30, 30, root)
            with self.assertRaisesRegex(ValueError, "结果时段"):
                materials.check_result("B", result["B"], clip, 29, 30, root)
            segment["visible"] = False
            with self.assertRaisesRegex(ValueError, "未在指定时间显示"):
                materials.check_result("B", result["B"], clip, 30, 30, root)
            section["quote_range"] = "三个工具做同一道题"
            with self.assertRaisesRegex(ValueError, "需要 3 份"):
                materials.comparison(section, packet, root)
            section["quote_range"] = "哪一家更好"
            packet["events"]["two"]["start"] = 0.5
            with self.assertRaisesRegex(ValueError, "重用"):
                materials.comparison(section, packet, root)

    def test_asset_descriptions_are_not_evidence(self):
        m = dict(recent=False, cold=False, signature=False, assets=[])
        data = dict(moves={k: dict(m, id=k) for k in ("E2", "F1", "E1", "C2", "C3")},
                    resources={}, kits={})
        line = "三个工具做同一道题，哪家效果更好？"
        for assets in ("只有A的结果，没有B、C", "只有A和B的结果", "只有A", "只有一份结果", "仅有两份", "还缺一家",
                       "三份结果，但不是同一道题", "只有加载中画面，没有结果页"):
            with self.subTest(assets=assets):
                r = query(data, line, assets)
                self.assertFalse(r["choices"])
                self.assertEqual(r["blocked"][0]["id"], "E2")
                self.assertTrue(r["blocked"][0]["alternative"])
        self.assertIn("B、C", str(query(data, line, "只有A的结果，没有B、C")["blocked"]))
        self.assertEqual(query(data, line, "三份结果")["choices"][0]["fit"], "reported")
        self.assertEqual(query(data, line)["choices"][0]["fit"], "unknown")
        with_result = query(data, "哪一家更好，三家横评", "三份结果，没有背景音乐")
        self.assertEqual(with_result["choices"][0]["fit"], "reported")
        self.assertEqual(query(data, "两款工具哪家更好", "两份结果")["choices"][0]["fit"], "reported")
        self.assertFalse(query(data, "处理完毕，结果名单一共23人", "只有加载中画面，没有结果页")["choices"])
        self.assertFalse(query(data, "改之前和改之后对比", "只有新版截图")["choices"])
        self.assertFalse(query(data, "一键跑完", "只有输入，没有输出")["choices"])
        self.assertTrue(query(data, "复制提示词", "只有输入，没有输出")["choices"])
        self.assertFalse(query(data, "这句是铺垫", "没有三份结果，只有输入")["choices"])

    def test_query_not_forced(self):
        m = dict(recent=False, cold=False, signature=False, assets=[])
        data = {
            "moves": {k: dict(m, id=k) for k in ("E1", "E2", "F4", "J4")},
            "resources": {},
            "kits": {},
        }
        for line, key in [
            ("看之前和现在的变化", "E1"),
            ("三家同题横评", "E2"),
            ("每月花了多少钱", "F4"),
            ("评论领取", "J4"),
        ]:
            self.assertEqual(query(data, line)["choices"][0]["id"], key)
        self.assertFalse(query(data, "天气不错")["choices"])
        self.assertTrue(query(data, "三份结果", history=["E2", "E2"])["choices"][0]["notes"])
        data["moves"]["E2"]["cold"] = True
        self.assertFalse(query(data, "三份结果")["choices"])
        self.assertTrue(query(data, "三份结果", include_cold=True)["choices"])
