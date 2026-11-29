"""Check the four December migration samples without contacting Instagram."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


EVENTS = ("event-2026-12-selena-white-moon", "event-2026-12-lilith-black-moon")
CAPTION_LIMIT = 2200


def inspect_media(path, expected_codec):
    if not path.is_file():
        return f"{path.name}: missing file"

    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,width,height",
                "-of", "json", str(path),
            ],
            capture_output=True, text=True, check=True, timeout=30,
        )
        streams = json.loads(result.stdout)["streams"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return f"{path.name}: could not read media metadata"

    if not streams:
        return f"{path.name}: no image or video stream"

    stream = streams[0]
    if stream.get("codec_name") != expected_codec or not (
        stream.get("width", 0) and stream.get("height", 0)
    ):
        return f"{path.name}: expected a readable {expected_codec} stream"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media_root", type=Path)
    args = parser.parse_args()
    report = ["## Instagram media dry run", ""]
    failed = False

    for event in EVENTS:
        folder = args.media_root / event
        posts = (
            ("Reel", folder / "reels/caption.txt", [folder / "reels/reel.mp4"], "h264"),
            ("Carousel", folder / "caption-carousel.txt",
             [folder / f"c{index}.jpg" for index in range(1, 7)], "mjpeg"),
        )
        for kind, caption_path, files, codec in posts:
            errors = []
            caption_length = "unavailable"
            try:
                caption = caption_path.read_text(encoding="utf-8-sig").strip()
                caption_length = str(len(caption))
                if not caption:
                    errors.append("empty caption")
                elif len(caption) > CAPTION_LIMIT:
                    errors.append(f"caption exceeds {CAPTION_LIMIT} characters")
            except (OSError, UnicodeError):
                errors.append("cannot read UTF-8 caption")

            for path in files:
                error = inspect_media(path, codec)
                if error:
                    errors.append(error)

            status = ", ".join(errors) if errors else "passed"
            failed |= bool(errors)
            report.append(f"- {event} / {kind} ({caption_length} caption characters): {status}")

    summary = "\n".join(report) + "\n"
    print(summary, end="")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as output:
            output.write(summary)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
