"""Render one editable slot recipe into an independent silent 4:3 layer, offline."""

import base64
import json
import subprocess
from urllib.parse import urlencode

if __package__:
    from .arrange import SKINS, THEMES, read
else:
    from arrange import SKINS, THEMES, read


def parameters(spec, folder, catalog):
    key = spec["id"]
    move = catalog["moves"].get(key, {})
    if not move.get("template"):
        raise ValueError("this recipe is reference/demo only")
    slots = spec["slots"]
    expected = len(move["slots"])
    if (
        not isinstance(slots, list)
        or len(slots) != expected
        or any(not isinstance(s, str) or not 0 < len(s.strip()) <= 24 for s in slots)
    ):
        raise ValueError(f"{key} requires {expected} labels of 1–24 characters")
    theme = SKINS.get(spec["skin"], spec["skin"])
    if theme not in catalog["kits"] and theme not in THEMES:
        raise ValueError("unknown skin")
    images = spec.get("images", [None] * expected)
    if not isinstance(images, list) or len(images) != expected:
        raise ValueError("provide one image or null per slot")
    refs = []
    for name in images:
        if not name:
            refs.append(None)
            continue
        path = (folder / name).resolve()
        if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp") or not path.is_file():
            raise ValueError("expected an existing local PNG, JPG or WebP")
        refs.append(path.as_uri())
    return dict(
        id=key,
        theme=theme,
        slots=json.dumps(slots),
        images=json.dumps(refs),
        frame=0,
        caption=spec.get("caption", "同一条件"),
    )


def compose(source, output, out):
    from playwright.sync_api import sync_playwright

    spec = read(source)
    params = parameters(spec, source.resolve().parent, read(out / "index.json"))
    if output.exists() or output.suffix.lower() != ".mp4":
        raise ValueError("choose a new MP4 output path")
    frames = spec.get("frames", 90)
    if type(frames) is not int or not 2 <= frames <= 1800:
        raise ValueError("frames must be an integer between 2 and 1800")
    page_url = (out / "move.html").resolve().as_uri() + "?" + urlencode(params)
    with sync_playwright() as engine:
        browser = engine.chromium.launch(headless=True, args=["--allow-file-access-from-files"])
        page = browser.new_page(offline=True)
        page.goto(page_url)
        page.evaluate("window.assetsReady")
        args = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-f",
            "image2pipe",
            "-framerate",
            "30",
            "-i",
            "-",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ]
        with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
            for i in range(frames):
                frame = page.evaluate(
                    """f=>{window.seekTo(f);return document.querySelector(
                      'canvas').toDataURL('image/png').split(',')[1]}""",
                    round(89 * i / (frames - 1)),
                )
                proc.stdin.write(base64.b64decode(frame))
            proc.stdin.close()
            if proc.wait():
                raise ValueError("ffmpeg export failed")
        browser.close()
    return dict(
        layer=str(output),
        id=spec["id"],
        frames=frames,
        fps=30,
        width=960,
        height=720,
        kind="silent layer",
        source=str(source),
    )
