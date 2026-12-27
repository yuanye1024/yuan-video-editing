import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.check_visual_review import validate_record
from scripts.prepare_visual_review import plan_ranges, prepare, read_srt


class ReviewPreparationTests(unittest.TestCase):
    def setUp(self):
        self.shots = [dict(id='a', start=0, end=1, quote='开场'),
                      dict(id='b', start=1, end=2, quote='介绍'),
                      dict(id='c', start=2, end=3, quote='收尾')]

    def test_crossing_caption_promotes_both_neighbors(self):
        rows = plan_ranges(self.shots, [dict(start=.8, end=1.3, text='点击按钮')], 30, 0, 90)
        self.assertEqual([r['tier'] for r in rows], ['deep', 'deep', 'quick'])
        self.assertEqual(rows[1]['cues'][0]['start_frame'], 30)
        self.assertEqual(rows[0]['cues'][0]['end_frame'], 30)

    def test_coverage_and_anchors(self):
        for change in [dict(id='a'), dict(start=1.1), dict(start=.9), dict(action_at=2),
                       dict(end=float('nan')), dict(start_frame=30)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                plan_ranges([self.shots[0], dict(self.shots[1], **change)], [], 30, 0, 60)
        with self.assertRaises(ValueError):
            plan_ranges(self.shots[:2], [], 30, 0, 90)

    def test_short_shot_and_explicit_focus(self):
        shot = dict(id='cut', start_frame=42, end_frame=43, roi=[0, 0, 5, 5])
        row, = plan_ranges([shot], [], 30, 42, 43)
        self.assertEqual(row['tier'], 'deep')
        self.assertEqual(row['overview'], [42])

    def test_srt(self):
        cues = read_srt('1\r\n00:00:00,700 --> 00:00:02,300\r\n字\r\n幕\r\n')
        self.assertEqual(cues[0]['end'], 2.3)
        with self.assertRaises(ValueError):
            read_srt('1\n00:xx:01 --> 00:02\nabc')

    def test_motion_native_crop_and_no_false_release(self):
        import jsonschema
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            movie = path / 'in.mp4'
            subprocess.run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i',
                            'color=black:size=320x240:rate=10:duration=3', '-vf',
                            "drawbox=x=80:y=40:w=70:h=60:c=white:t=fill:enable='gte(n,16)'",
                            '-c:v', 'libx264', str(movie)], check=True)
            self.shots[1].update(action_at=1.2, result_at=1.9, roi=[80, 40, 70, 60])
            out = path / 'pack'
            prepare(movie, dict(shots=self.shots), 'v1', out)
            manifest = json.loads((out / 'manifest.json').read_text())
            record = json.loads((out / 'review_record.json').read_text())
            jsonschema.validate(record, json.loads(Path('schemas/visual_review.schema.json').read_text()))
            self.assertEqual(validate_record(record, 'v1', manifest)['result'], 'pending')
            a, b, c = manifest['ranges']
            self.assertNotIn('crop', a)
            self.assertEqual(b['peaks'], [16])
            self.assertTrue({10, 12, 15, 16, 19} <= set(b['frames']))
            self.assertEqual(a['overview'][-1]+1, b['overview'][0])
            with Image.open(out / b['crop']) as crop:
                self.assertEqual(crop.width, 70 * 3)
                self.assertEqual(b['crop_frames'], [12, 15, 16, 19])
                self.assertLess(crop.getpixel((100, 28))[0], 10)
                self.assertGreater(crop.getpixel((170, 28))[0], 240)
            self.assertFalse(record['passes']['playback']['audio_verified'])
            with self.assertRaises(FileExistsError):
                prepare(movie, dict(shots=self.shots), 'v1', out)

    def test_motion_descriptions_and_non_demonstration(self):
        self.shots[0]['action'] = '把卡片送到背面'
        self.shots[1]['intent'] = '介绍效果'
        self.shots[2]['intent'] = '主持人收口'
        cues = [dict(start=1, end=1.6, text='把前面那张切到后面去'),
                dict(start=2, end=2.6, text='这些动效都很实用')]
        rows = plan_ranges(self.shots, cues, 30, 0, 90)
        self.assertEqual([r['tier'] for r in rows], ['deep', 'deep', 'quick'])

    def test_static_short_clip_uses_distinct_crop_frames(self):
        from unittest.mock import patch
        from PIL import Image
        from scripts.prepare_visual_review import scan
        row, = plan_ranges([dict(id='short', start_frame=0, end_frame=2, risk='核查')], [], 30, 0, 2)
        with patch('scripts.prepare_visual_review.decode', return_value=iter([Image.new('RGB',(160,120))]*2)):
            scan(None, [row], 320, 240, None)
        self.assertEqual(row['crop_frames'], [0, 1])
