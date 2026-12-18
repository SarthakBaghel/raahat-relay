"""Encode labelled clips from verified browser checkpoints without including invitations."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont


def render(report, frames_dir, destination):
    destination.mkdir(mode=0o700, parents=True, exist_ok=True)
    fonts = Path("/System/Library/Fonts/Supplemental")
    small = ImageFont.truetype(str(fonts / "Arial.ttf"), 20)
    width, height = 1152, 960
    media = {}
    for clip, frames in report["frames"].items():
        with TemporaryDirectory(prefix="raahat-phase10-recording-") as temp:
            temp = Path(temp)
            lines = []
            for index, item in enumerate(frames, 1):
                canvas = Image.new("RGB", (width, height), "#142c39")
                draw = ImageDraw.Draw(canvas)
                draw.text((32, 12), "Raahat Relay  |  Staged AWS rehearsal  |  Browser checkpoints",
                          font=small, fill="#b5d1df")
                caption = item["caption"]
                for font_size in (32, 29, 25, 21):
                    title = ImageFont.truetype(str(fonts / "Arial Bold.ttf"), font_size)
                    if draw.textlength(caption, font=title) <= width - 64:
                        break
                draw.text((32, 43), caption, font=title, fill="#fcfaf3")
                screen = Image.open(frames_dir / item["file"]).convert("RGB")
                screen.thumbnail((width - 52, 850))
                canvas.paste(screen, ((width - screen.width) // 2, 88))
                filename = f"step-{index:02}.png"
                canvas.save(temp / filename)
                lines.extend([f"file '{filename}'", "duration 4"])
                if clip == "fairness-warning":
                    backup = destination / "fairness-warning.png"
                    shutil.copyfile(temp / filename, backup)
                    backup.chmod(0o600)
            if not lines:
                continue
            lines.append(f"file '{filename}'")
            manifest = temp / "frames.txt"
            manifest.write_text("\n".join(lines) + "\n")
            video = destination / (clip + ".mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "1", "-i",
                            str(manifest), "-r", "24", "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", str(video)], check=True)
            video.chmod(0o600)
            duration = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                                "-of", "default=nk=1:nw=1", str(video)], text=True)
            subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-f", "null", "-"], check=True)
            media[clip] = {"file": video.name, "frames": len(frames), "seconds": float(duration)}
    return media


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.results.read_text())
    if not report["checks"] or not all(check["passed"] for check in report["checks"].values()):
        parser.error("Record only runs whose browser checks passed.")
    clips = render(report, args.results.parent, args.destination)
    args.metadata.write_text(json.dumps(clips, indent=2) + "\n")


if __name__ == "__main__":
    main()
