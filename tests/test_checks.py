import copy
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from scripts.check_revision import compare, prepare, unique
from scripts.check_media import inspect


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.before = {"S05": {"end": 122, "effects": ["trail"], "asset": "v2"},
                       "S06": {"visible": True}, "voice": {"mute": False},
                       "subs": {"text": "one"}}
        self.after = copy.deepcopy(self.before)
        self.after["S05"]["end"] = 116
        self.request = dict(required=[["S05", "effects"], ["voice", "mute"]],
                            edits=[dict(path=["S05", "end"], before=122, after=116)])
        self.plan = prepare(self.before, self.request)

    def check(self, after):
        return compare(self.before, after, self.plan)

    def test_exact_edit(self):
        self.assertEqual(self.check(self.after)["result"], "pass")

    def test_wrong_or_missing_edit(self):
        for value in (122, 115, True, None):
            self.after["S05"]["end"] = value
            self.assertTrue(self.check(self.after)["missing_edits"])

    def test_other_changes(self):
        for shot, field, value in [("S05", "effects", []), ("S05", "asset", "v1"),
                                   ("S06", "visible", False), ("voice", "mute", True),
                                   ("subs", "text", "two"), ("S06", "new", None)]:
            after = copy.deepcopy(self.after)
            after[shot][field] = value
            report = self.check(after)
            self.assertEqual(report["result"], "fail")
            self.assertIn((shot, field), [x["path"] for x in report["changes"] if not x["allowed"]])

    def test_removed_track(self):
        del self.after["voice"]
        self.assertEqual(self.check(self.after)["result"], "fail")

    def test_stale_baseline_and_missing_field(self):
        del self.before["voice"]
        with self.assertRaises(ValueError):
            self.check(self.after)
        with self.assertRaises(ValueError):
            prepare(self.before, self.request)

    def test_ambiguous_json(self):
        with self.assertRaises(ValueError):
            unique([("a", 1), ("a", 2)])


class MediaTests(unittest.TestCase):
    def run_probe(self, *, audio=True, duration="1", offset="0", bad_pts=False, b=False):
        v = dict(codec_type="video", codec_name="h264", profile="High", width=1920,
                 height=1440, duration="1", start_time="0", avg_frame_rate="30/1",
                 color_range="tv", color_space="bt709", color_primaries="bt709",
                 color_transfer="bt709")
        a = dict(codec_type="audio", codec_name="aac", sample_rate="48000",
                 channels=2, duration=duration, start_time=offset)
        frames = [dict(pts_time=i/30, pict_type="I" if not i else "P", key_frame=i == 0)
                  for i in range(30)]
        if bad_pts:
            frames[1]["pts_time"] = 0
        if b:
            frames[-1]["pict_type"] = "B"
        with patch("scripts.check_media.probe", side_effect=[
                dict(streams=[v, a] if audio else [v]), dict(frames=frames)]), \
                patch("scripts.check_media.subprocess.run") as decode:
            decode.return_value.returncode = 0
            decode.return_value.stderr = b""
            return inspect(Path(__file__), Fraction(30), "1920x1440", 30)

    def test_media(self):
        self.assertEqual(self.run_probe()["result"], "pass")
        for option, check in [({"audio": False}, "audio"), ({"duration": "1.02"}, "duration_delta"),
                              ({"offset": "0.02"}, "start_delta"), ({"bad_pts": True}, "cadence"),
                              ({"b": True}, "no_B")]:
            self.assertIn(check, self.run_probe(**option)["failed"])


class ReviewTests(unittest.TestCase):
    def test_incomplete_review(self):
        from scripts.check_review import summarize
        revision = dict(scope="snapshot_only", actual="a", result="pass")
        media = dict(scope="media_subset_only", sha256="b", result="pass")
        review = dict(snapshot="a", video="b")
        for row in ("project", "technical", "creative", "playback"):
            self.assertEqual(summarize(revision, media, review)["result"], "pending")
            review[row] = dict(result="pass", evidence="test interval")
        self.assertEqual(summarize(revision, media, review)["result"], "pass")
        review["playback"]["evidence"] = " "
        self.assertEqual(summarize(revision, media, review)["result"], "pending")
        media["result"] = "fail"
        self.assertEqual(summarize(revision, media, review)["result"], "fail")
        review["video"] = "other"
        with self.assertRaises(ValueError):
            summarize(revision, media, review)


class DraftTests(unittest.TestCase):
    def test_order_and_duplicate_ids(self):
        from scripts.snapshot_jianying import index_ids
        rows = [{"id": "a"}, {"id": "b"}]
        self.assertEqual(index_ids(rows)["order"], ["a", "b"])
        with self.assertRaises(ValueError):
            index_ids(rows + rows)

    def test_missing_media_keeps_review_pending(self):
        from scripts.snapshot_jianying import snapshot
        draft = {"tracks": [{"id": "v", "segments": [
            {"id": "s", "material_id": "a", "visible": True, "speed": 1}]}],
            "materials": {"videos": [{"id": "a", "path": "relative.mp4"}]}}
        before = snapshot(draft)
        prefix = ["draft", "tracks", "items", "v", "segments", "items", "s"]
        plan = prepare(before, dict(required=[prefix + ["visible"]], edits=[
            dict(path=prefix + ["speed"], before=1, after=2)]))
        segment = draft["tracks"][0]["segments"][0]
        segment["speed"] = 2
        self.assertEqual(compare(before, snapshot(draft), plan)["result"], "pending")
        segment["visible"] = False
        self.assertEqual(compare(before, snapshot(draft), plan)["result"], "fail")

    def test_material_digest(self):
        from scripts.snapshot_jianying import snapshot
        import hashlib
        path = Path(__file__).resolve()
        result = snapshot({"tracks": [{"id": "v", "segments": [
            {"id": "s", "material_id": "a"}]}],
            "materials": {"videos": [{"id": "a", "path": str(path)}]}})
        self.assertEqual(result["media_sha256"]["a"], hashlib.sha256(path.read_bytes()).hexdigest())
