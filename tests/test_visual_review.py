import copy
import unittest


class VisualReviewTests(unittest.TestCase):
    def record(self):
        return {
            "review_version": "visual-review-v1",
            "project_version": "T071-v5",
            "video_sha256": "video-hash",
            "review_scope": {"items_total": 1, "pass": 1, "fail": 0, "pending": 0},
            "ranges": [
                {
                    "id": "S05",
                    "start": 0.0,
                    "end": 2.4,
                    "silent_description": "页面显示两个选项，随后出现完成状态。",
                    "expected": "展示两个选项并显示完成状态",
                    "observed": {
                        "object": "两个选项",
                        "action": "选择并提交",
                        "result": "完成状态",
                    },
                    "match": "pass",
                    "evidence": [{"start": 0.0, "end": 2.4, "source": "video_view", "continuous": True}],
                    "issues": [],
                }
            ],
            "passes": {
                "silent": {"status": "pass", "evidence": "S05 00:00-00:02.4"},
                "voice": {"status": "pass", "evidence": "S05 00:00-00:02.4"},
                "playback": {"status": "pass", "evidence": "S05 00:00-00:02.4", "audio_verified": True},
                "technical": {"status": "pass", "evidence": "qa_positive.json"},
            },
            "summary": {"status": "pass", "miss_count": 0, "false_positive_count": 0},
        }

    def test_valid_record_passes(self):
        from scripts.check_visual_review import validate_record

        report = validate_record(self.record())
        self.assertEqual(report["result"], "pass")
        self.assertEqual(report["missing"], [])

    def test_missing_continuous_playback_evidence_stays_pending(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["passes"]["playback"] = {"status": "pass", "evidence": ""}
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("playback_evidence", report["missing"])

    def test_pass_cannot_hide_loading_as_result(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["ranges"][0]["observed"]["result"] = "加载页面"
        record["ranges"][0]["issues"] = []
        report = validate_record(record)
        self.assertEqual(report["result"], "fail")
        self.assertIn("loading_as_result", report["failed"])

    def test_missing_result_and_short_evidence_are_detected(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["ranges"][0]["observed"]["result"] = ""
        record["ranges"][0]["evidence"] = [{"start": 0.5, "end": 0.5, "source": "single_frame"}]
        report = validate_record(record)
        self.assertEqual(report["result"], "fail")
        self.assertIn("missing_result", report["failed"])
        self.assertIn("non_continuous_range", report["failed"])

    def test_version_mismatch_blocks_release(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["project_version"] = "old-version"
        report = validate_record(record, expected_project_version="T071-v5")
        self.assertEqual(report["result"], "pending")
        self.assertIn("version_mismatch", report["missing"])

    def test_issue_status_requires_evidence(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["ranges"][0]["issues"] = [{"code": "cropped_result", "status": "fail"}]
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("issue_evidence", report["missing"])

    def test_scope_counts_must_cover_every_review_item(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["review_scope"] = {"items_total": 2, "pass": 1, "fail": 0, "pending": 0}
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("scope_count_mismatch", report["missing"])

    def test_playback_without_audio_verification_cannot_pass(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["passes"]["playback"]["audio_verified"] = False
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("playback_audio", report["missing"])

    def test_evidence_without_source_is_incomplete(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["ranges"][0]["evidence"] = [{"start": 0.0, "end": 2.4, "continuous": True}]
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("evidence_source", report["missing"])

    def test_sparse_frames_cannot_claim_continuous_review(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["ranges"][0]["evidence"][0]["continuous"] = False
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("continuous_evidence", report["missing"])

    def test_calibration_outcome_requires_ground_truth_evidence(self):
        from scripts.check_visual_review import validate_record

        record = self.record()
        record["calibration"] = [{"outcome": "FN", "tag": "cropped_result"}]
        report = validate_record(record)
        self.assertEqual(report["result"], "pending")
        self.assertIn("calibration_evidence", report["missing"])

    def test_range_outcome_overrides_green_passes(self):
        from scripts.check_visual_review import validate_record
        for verdict in ("fail", "pending"):
            with self.subTest(verdict=verdict):
                record = self.record()
                record["ranges"][0]["match"] = verdict
                record["review_scope"].update({"pass": 0, verdict: 1})
                self.assertEqual(validate_record(record)["result"], verdict)

    def test_issue_outcome_overrides_green_range(self):
        from scripts.check_visual_review import validate_record
        for verdict in ("fail", "pending"):
            with self.subTest(verdict=verdict):
                record = self.record()
                record["ranges"][0]["issues"] = [
                    dict(code="annotation_misaligned", status=verdict, evidence="f26 框下沿穿过按钮文字")]
                report = validate_record(record)
                self.assertEqual(report["result"], verdict)
                self.assertIn("annotation_misaligned", report["failed" if verdict == "fail" else "missing"])

    def test_completed_loading_is_not_a_loading_screen(self):
        from scripts.check_visual_review import validate_record
        record = self.record()
        record["ranges"][0]["observed"]["result"] = "加载完成后，两端均显示文件清单"
        self.assertEqual(validate_record(record)["result"], "pass")

    def test_supplementary_frames_do_not_cancel_continuous_review(self):
        from scripts.check_visual_review import validate_record
        record = self.record()
        record["ranges"][0]["evidence"].append(
            dict(start=1, end=1.1, source="detail.jpg", continuous=False))
        self.assertEqual(validate_record(record)["result"], "pass")
        record["ranges"][0]["evidence"][0]["end"] = 1
        self.assertEqual(validate_record(record)["result"], "pending")

    def test_duplicate_or_missing_target_is_not_coverage(self):
        from scripts.check_visual_review import validate_record
        record = self.record()
        record["ranges"].append(copy.deepcopy(record["ranges"][0]))
        record["review_scope"].update({"items_total": 2, "pass": 2})
        self.assertEqual(validate_record(record)["result"], "pending")
        record = self.record()
        record["ranges"][0]["expected"] = ""
        self.assertEqual(validate_record(record)["result"], "pending")

    def test_pending_records_can_be_stored(self):
        import json
        from pathlib import Path
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("optional schema validation requires jsonschema")
        schema = json.loads((Path(__file__).parents[1] / "schemas/visual_review.schema.json").read_text())
        record = self.record()
        record["ranges"][0]["evidence"][0]["continuous"] = False
        record["passes"]["playback"].update(status="pending", audio_verified=False)
        record["summary"]["status"] = "pending"
        self.assertTrue(Draft202012Validator(schema).is_valid(record))

    def test_unseen_shot_is_pending_not_a_confirmed_defect(self):
        from scripts.check_visual_review import validate_record
        record = self.record()
        record["ranges"][0].update(match="pending", observed={}, evidence=[])
        record["review_scope"].update({"pass": 0, "pending": 1})
        self.assertEqual(validate_record(record)["result"], "pending")

    def test_processing_does_not_prove_requested_output(self):
        from scripts.check_visual_review import validate_record
        record = self.record()
        row = record["ranges"][0]
        row.update(required_state="output", observed_state="processing")
        row["observed"]["result"] = "正在分析请求，计时器增加"
        self.assertEqual(validate_record(record)["result"], "fail")
        row.update(required_state="processing")
        self.assertEqual(validate_record(record)["result"], "pass")
        row.update(observed_state="unknown")
        self.assertEqual(validate_record(record)["result"], "pending")


class ManifestBindingTests(unittest.TestCase):
    def test_cannot_drop_retime_or_skip_a_deep_review(self):
        from scripts.check_visual_review import validate_record
        record = VisualReviewTests().record()
        manifest = dict(project_version='T071-v5', video_sha256='video-hash',
                        ranges=[dict(id='S05', start=0, end=2.4, tier='deep')])
        def result():
            return validate_record(record, 'T071-v5', manifest)['result']
        self.assertEqual(result(), 'pending')
        record['ranges'][0]['detail_evidence'] = 'f20 按钮与框重合'
        self.assertEqual(result(), 'pass')
        record['video_sha256'] = 'other'
        self.assertEqual(result(), 'pending')
        record['video_sha256'] = 'video-hash'
        manifest['ranges'][0]['end'] = 2.6
        self.assertEqual(result(), 'pending')
        manifest['ranges'][0]['end'] = 2.4
        manifest['ranges'].append(dict(id='S06', start=2.4, end=3, tier='quick'))
        self.assertEqual(result(), 'pending')

    def test_generated_review_requires_manifest_even_with_all_passes(self):
        from scripts.check_visual_review import validate_record
        record = VisualReviewTests().record()
        record['review_version'] = 'visual-review-v2'
        self.assertIn('manifest', validate_record(record)['missing'])
        self.assertEqual(validate_record(record)['result'], 'pending')
