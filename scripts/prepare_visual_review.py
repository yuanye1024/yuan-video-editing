"""Build silent overview sheets and targeted native-resolution evidence from a CFR export."""
import argparse
import hashlib
import json
import math
import re
import subprocess
from fractions import Fraction
from pathlib import Path


RISK = re.compile(r'实操|录屏|点击|按下|打开|拖动|滑动|滚动|输入|上传|选择|提交|生成|输出|出现|变化|切换|对比|前后|结果|显示|加载|完成|按钮|标注|圈|框|箭头|文字|读屏|截图|速查|转场|遮挡|移动|翻转|替换|拖拽|把.{1,14}(?:到|成|进|出|放)|'
                  r'click|drag|scroll|input|output|button|overlay|loading', re.I)
FIELDS = ('quote', 'intent', 'visible_object', 'action', 'result', 'transition', 'risk')


def read_srt(text):
    def seconds(stamp):
        h, m, s, ms = map(int, re.split(r'[:,.]', stamp))
        if m >= 60 or s >= 60:
            raise ValueError(stamp)
        return h * 3600 + m * 60 + s + ms / 1000

    cues = []
    for block in re.split(r'\n\s*\n', text.replace('\r', '').strip()):
        lines = block.splitlines()
        if lines and lines[0].isdigit():
            lines.pop(0)
        stamp = r'(\d+:\d\d:\d\d[,.]\d{3})'
        match = lines and re.fullmatch(stamp + r'\s*-->\s*' + stamp, lines[0])
        if not match or len(lines) < 2:
            raise ValueError('Invalid SRT block: ' + block[:50])
        cues.append(dict(start=seconds(match[1]), end=seconds(match[2]), text=' '.join(lines[1:])))
    return cues


def _frame(t, fps):
    if type(t) not in (int, float) or not math.isfinite(t) or t < 0:
        raise ValueError('Invalid timestamp')
    return round(t * fps)


def plan_ranges(shots, captions, fps, first, stop):
    """Use actual timeline boundaries, clipping a crossing cue to both shots."""
    cues = []
    for c in captions:
        start, end = _frame(c['start'], fps), _frame(c['end'], fps)
        if start >= end or not c['text'].strip():
            raise ValueError('Invalid or empty caption')
        cues.append((start, end, c['text']))
    rows, ids, cursor = [], set(), first
    for shot in shots:
        key = shot.get('id', shot.get('shot'))
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError('Invalid or duplicate id')
        ids.add(key)
        if 'start_frame' in shot or 'end_frame' in shot:
            a, b = shot.get('start_frame'), shot.get('end_frame')
            if type(a) is not int or type(b) is not int or 'start' in shot or 'end' in shot:
                raise ValueError('Use one time format per shot')
        else:
            a, b = _frame(shot['start'], fps), _frame(shot['end'], fps)
        if a != cursor or not a < b <= stop:
            raise ValueError(f'{key}: expected contiguous range starting at {cursor}')
        cursor = b
        parts = [dict(start_frame=max(a, l), end_frame=min(b, r), text=t)
                 for l, r, t in cues if l < b and a < r]
        anchors = {k: _frame(shot[k], fps) for k in ('action_at', 'result_at') if k in shot}
        if any(n < a or n >= b for n in anchors.values()):
            raise ValueError(f'{key}: anchor outside shot')
        target = {k: shot[k] for k in FIELDS if shot.get(k)}
        text = ' '.join([*map(str, target.values()), *(c['text'] for c in parts)])
        reasons = sorted(set(RISK.findall(text)))
        for k in ('roi', 'risk', 'required_state', *anchors):
            if shot.get(k) is not None:
                reasons.append(k)
        if len(parts) >= 3:
            reasons.append('multi_cue')
        if b-a >= 6*fps:
            reasons.append('long')
        if not text.strip():
            reasons.append('no_target')
        row = dict(id=key, start=a/fps, end=b/fps, start_frame=a, end_frame=b,
                   overview=sorted({a, (a+b)//2, b-1}), cues=parts, target=target,
                   tier='deep' if reasons else 'quick', reasons=reasons, anchors=anchors)
        if 'required_state' in shot:
            if shot['required_state'] not in ('input', 'processing', 'output'):
                raise ValueError('Invalid required_state')
            row['required_state'] = shot['required_state']
        if 'roi' in shot:
            row['roi'] = shot['roi']
        rows.append(row)
    if not rows or cursor != stop:
        raise ValueError('Incomplete review scope')
    return rows


def probe(movie):
    info = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
        'stream=width,height,avg_frame_rate,nb_frames:packet=pts_time', '-of', 'json', str(movie)]))
    if not info.get('streams'):
        raise ValueError('Missing video stream')
    stream = info['streams'][0]
    if stream['avg_frame_rate'] == '0/0':
        raise ValueError('Unknown frame rate')
    fps = float(Fraction(stream['avg_frame_rate']))
    stamps = sorted(float(p['pts_time']) for p in info['packets'])
    if (fps <= 0 or not stamps or len(stamps) != int(stream.get('nb_frames', len(stamps)))
            or any(abs(t*fps-i) > .1 for i, t in enumerate(stamps))):
        raise ValueError('Expected constant frame rate and zero start')
    return fps, len(stamps), stream['width'], stream['height']


def decode(movie, vf, w, h, count):
    from PIL import Image
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-noautorotate', '-i', str(movie),
           '-map', '0:v:0', '-vf', vf, '-fps_mode', 'passthrough', '-frames:v', str(count),
           '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        for _ in range(count):
            data = proc.stdout.read(w*h*3)
            if len(data) != w*h*3:
                raise ValueError('Incomplete frame decode')
            yield Image.frombytes('RGB', (w, h), data)
        if proc.wait():
            raise ValueError('FFmpeg failed')


def scan(movie, rows, w, h, mask):
    """One low-resolution pass. Rank changes by the strongest local block per cue."""
    import numpy as np
    first, stop = rows[0]['start_frame'], rows[-1]['end_frame']
    stream = decode(movie, f"trim=start_frame={first}:end_frame={stop},scale=160:120",
                    160, 120, stop-first)
    for row in rows:
        a, b = row['start_frame'], row['end_frame']
        scores = {}
        prev = None
        for n in range(a, b):
            frame = next(stream)
            if row['tier'] == 'quick':
                continue
            cur = np.asarray(frame, dtype=np.int16)
            if prev is not None:
                delta = np.abs(cur-prev)
                if mask:
                    delta[int(mask[0]*120/h):math.ceil(mask[1]*120/h)] = 0
                blocks = delta.reshape(12, 10, 16, 10, 3).mean(axis=(1, 3, 4))
                y, x = np.unravel_index(blocks.argmax(), blocks.shape)
                scores[n] = (float(blocks[y, x] - blocks.mean()), int((x+.5)*w/16), int((y+.5)*h/12))
            prev = cur
        if row['tier'] == 'quick':
            continue
        frames = set(row['overview'])
        peaks = set()
        for cue in [row, *row['cues']]:
            lo, hi = cue['start_frame'], cue['end_frame']
            frames.update((lo, (lo+hi)//2, hi-1))
            peak = max(range(max(a+1, lo), hi), key=lambda n: scores[n][0], default=None)
            if peak and scores[peak][0] > 0:
                peaks.add(peak)
        if b-a <= 9:
            frames.update(range(a, b))
        frames.update(peaks)
        for n in row['anchors'].values():
            frames.update(i for i in (n-1, n, n+1) if a <= i < b)
        row['peaks'] = sorted(peaks)
        interior = [n for n in sorted(peaks) if a+(b-a)*.1 <= n < b-(b-a)*.1]
        peak = max(interior or sorted(peaks), key=lambda n: scores[n][0], default=(a+b)//2)
        _, x, y = scores.get(peak, (0, w//2, h//2))
        cw, ch = min(512, w), min(320, h)
        row.setdefault('roi', [max(0, min(w-cw, x-cw//2)), max(0, min(h-ch, y-ch//2)), cw, ch])
        row['crop_frames'] = sorted({max(a, peak-1), peak, b-1, *row['anchors'].values()})
        row['frames'] = sorted(frames.union(row['crop_frames'], {min(b-1, peak+1)}))
    next(stream, None)


def sheet(images, path, cols):
    from PIL import Image, ImageDraw
    w, h = images[0][1].size
    cols = min(cols, len(images))
    canvas = Image.new('RGB', (cols*w, math.ceil(len(images)/cols)*(h+18)))
    draw = ImageDraw.Draw(canvas)
    for i, (n, image) in enumerate(images):
        x, y = i%cols*w, i//cols*(h+18)
        draw.text((x+2, y+2), f'f{n}', fill='white')
        canvas.paste(image, (x, y+18))
    canvas.save(path, quality=93, subsampling=0)


def render(movie, rows, out, w, h, mask):
    selected = [n for r in rows for n in r.get('frames', r['overview'])]
    vf = "select='" + '+'.join(f'eq(n,{n})' for n in selected) + "'"
    stream = decode(movie, vf, w, h, len(selected))
    for i, row in enumerate(rows, 1):
        overview, details, crops = [], [], {}
        for n in row.get('frames', row['overview']):
            image = next(stream)
            if row['tier'] == 'deep':
                if n in row['crop_frames']:
                    x, y, cw, ch = row['roi']
                    crops[n] = image.crop((x, y, x+cw, y+ch))
                details.append((n, image.resize((400, round(400*h/w)))))
            if n in row['overview']:
                if mask:
                    image.paste('black', (0, mask[0], w, mask[1]))
                overview.append((n, image.resize((320, round(320*h/w)))))
        row['sheet'] = f'{i:03}_overview.jpg'
        sheet(overview, out / row['sheet'], 3)
        if details:
            row.update(detail=f'{i:03}_detail.jpg', crop=f'{i:03}_crop.png')
            sheet(details, out / row['detail'], 3)
            sheet([(n, crops[n]) for n in row['crop_frames']], out / row['crop'], 3)
    next(stream, None)


def draft(manifest):
    rows = []
    for r in manifest['ranges']:
        row = dict(id=r['id'], start=r['start'], end=r['end'], silent_description='',
                   expected=' / '.join([*map(str, r['target'].values()), *(c['text'] for c in r['cues'])]),
                   observed=dict(object='', action='', result=''), match='pending', issues=[],
                   evidence=[dict(start=n/manifest['fps'], end=(n+1)/manifest['fps'],
                                  source=f"{r['sheet']}#f{n}", continuous=False) for n in r['overview']])
        if r['tier'] == 'deep':
            row['detail_evidence'] = ''
        if 'required_state' in r:
            row.update(required_state=r['required_state'], observed_state='unknown')
        rows.append(row)
    passes = {k: dict(status='pending', evidence='') for k in ('silent', 'voice', 'playback', 'technical')}
    passes['playback']['audio_verified'] = False
    return dict(review_version='visual-review-v2', project_version=manifest['project_version'],
                video_sha256=manifest['video_sha256'], ranges=rows, passes=passes,
                review_scope={'items_total': len(rows), 'pass': 0, 'fail': 0, 'pending': len(rows)})


def prepare(movie, plan, version, out, frames=None, mask=None):
    if out.exists():
        raise FileExistsError(out)
    if not version.strip() or plan.get('project_version', version) != version:
        raise ValueError('Project version mismatch')
    stat = movie.stat()
    fps, count, w, h = probe(movie)
    first, stop = frames or (0, count)
    if not 0 <= first < stop <= count or mask and not 0 <= mask[0] < mask[1] <= h:
        raise ValueError('Invalid review scope or mask')
    rows = plan_ranges(plan['shots'], plan.get('captions', []), fps, first, stop)
    for row in rows:
        if 'roi' in row:
            x, y, cw, ch = row['roi']
            if not (all(type(v) is int for v in row['roi']) and 0 <= x < x+cw <= w and 0 <= y < y+ch <= h):
                raise ValueError('Invalid roi')
    digest = hashlib.sha256()
    with movie.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            digest.update(chunk)
    manifest = dict(project_version=version, video_sha256=digest.hexdigest(), fps=fps,
                    frame_count=count, scope=[first, stop], mask=mask, ranges=rows)
    scan(movie, rows, w, h, mask)
    out.mkdir()
    render(movie, rows, out, w, h, mask)
    manifest['image_sha256'] = {
        row[name]: hashlib.sha256((out / row[name]).read_bytes()).hexdigest()
        for row in rows for name in ('sheet', 'detail', 'crop') if name in row
    }
    if movie.stat().st_mtime_ns != stat.st_mtime_ns or movie.stat().st_ino != stat.st_ino:
        raise ValueError('Movie changed during extraction')
    for name, obj in [('manifest', manifest), ('review_record', draft(manifest))]:
        (out / (name+'.json')).write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n')
    return len(rows), sum(r['tier'] == 'deep' for r in rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('movie', type=Path)
    parser.add_argument('plan', type=Path)
    parser.add_argument('version')
    parser.add_argument('out', type=Path)
    parser.add_argument('--frames', type=int, nargs=2)
    parser.add_argument('--mask', type=int, nargs=2)
    parser.add_argument('--srt', type=Path)
    args = parser.parse_args()
    try:
        plan = json.loads(args.plan.read_text())
        if args.srt:
            if 'captions' in plan:
                raise ValueError('Use only one caption source')
            plan['captions'] = read_srt(args.srt.read_text(encoding='utf-8-sig'))
        total, deep = prepare(args.movie, plan, args.version, args.out, args.frames, args.mask)
        print(f'pending: {total} shots, {deep} deep. Start with *_overview.jpg')
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
