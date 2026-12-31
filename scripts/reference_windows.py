"""Sample only the exact, fingerprinted external reference list. No directory crawling."""

import subprocess
from pathlib import Path

if __package__:
    from .arrange import excerpt, read, save
    from .reference_inventory import OUTPUT, digest, sources, trusted
else:
    from arrange import excerpt, read, save
    from reference_inventory import OUTPUT, digest, sources, trusted


def check_source(row, approved):
    p = Path(row["path"])
    if p not in approved or not trusted(p, Path.home()) or digest(p) != row["sha256"]:
        raise ValueError("Source not on external-only list or changed: " + row["key"])


def frame_changes(path):
    import numpy as np

    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-threads",
            "3",
            "-i",
            str(path),
            "-vf",
            "fps=2,scale=128:72:flags=fast_bilinear,format=gray",
            "-an",
            "-f",
            "rawvideo",
            "-",
        ],
        stdout=subprocess.PIPE,
        check=True,
    )
    frames = np.frombuffer(proc.stdout, dtype=np.uint8).reshape(-1, 72, 128)
    changes = np.abs(np.diff(frames.astype("int16"), axis=0)).mean(axis=(1, 2))
    return [round(float(x), 2) for x in changes]


def main(out=OUTPUT):
    approved = {p for _, base, mask, _ in sources(out.parents[1], Path.home()) for p in base.glob(mask)}
    items = []
    for row in read(out / "scan.json")["sources"]:
        check_source(row, approved)
        path = Path(row["path"])
        changes = frame_changes(path)
        if not changes:
            raise ValueError("no sampled frames " + row["key"])
        peak = max(range(len(changes)), key=changes.__getitem__)
        start = max(0, min((peak + 1) * 0.5 - 1.5, row["seconds"] - 3))
        clip = out / "clips" / ("study-" + row["sha256"][:16] + ".mp4")
        length = excerpt(row, clip, start) if row["audio"] else None
        items.append(
            dict(
                key=row["key"],
                sha256=row["sha256"],
                sample_step=0.5,
                change_mae=changes,
                peak_frame_seconds=(peak + 1) * 0.5,
                clip=str(clip) if length else None,
                start=start,
                length=length,
            )
        )
        print(row["key"], len(changes) + 1, flush=True)
    save(
        out / "windows.json",
        dict(
            records=items,
            note="半秒采样下灰度变化最大的窗口。仅供定位，闪光和镜内运动也可能触发，不能推断切点、风格或招式。",
        ),
    )


if __name__ == "__main__":
    main()
