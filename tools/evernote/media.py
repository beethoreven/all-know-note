"""Attachments: what they are by their content, and the small JPEG the app shows for each."""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps

# Ids come from the content, so running the tool again gives the same files the same names, and a picture
# used in two notes is stored once.
NAMESPACE = uuid.UUID("6b0c5f0e-6a0e-4c43-9c62-52f5f3a1d1a7")

# The size pictures are shown at: the width of the phone's screen, a third of its height.
MAX_WIDTH, MAX_HEIGHT, QUALITY = 1080, 880, 85

EXTENSIONS = {"JPEG": "jpg", "MPO": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}


class Unsupported(Exception):
    pass


class Broken(Exception):
    """A picture whose bytes were once treated as text: every byte that isn't valid there became 0xFD.
    Evernote can't show it either, and nothing brings it back."""


@dataclass
class Media:
    """An embed for the body, and the files it needs by their path in the package."""
    embed: dict
    files: dict[str, bytes] = field(default_factory=dict)

    """The path of the untouched original."""
    original: str = ""


def id_of(kind: str, md5: str) -> str:
    return str(uuid.uuid5(NAMESPACE, f"{kind}:{md5}"))


def _fit(width: int, height: int) -> tuple[int, int]:
    scale = min(1.0, MAX_HEIGHT / height, MAX_WIDTH / width)
    return max(1, round(width * scale)), max(1, round(height * scale))


def preview(image: Image.Image) -> tuple[bytes, int, int]:
    """Upright, shrunk, on white where it was see-through, and without the photo's own data."""
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        image = image.convert("RGBA")
        white = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(white, image)
    image = image.convert("RGB")
    size = _fit(*image.size)
    if size != image.size:
        image = image.resize(size, Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "JPEG", quality=QUALITY, optimize=True)
    return out.getvalue(), *size


def build(data: bytes, md5: str) -> Media:
    if data[:4] == b"\xfd" * 4 or data[:4] == b"\xfdPNG":
        raise Broken
    if data[4:8] == b"ftyp" and data[8:12] not in (b"heic", b"heix", b"mif1", b"msf1", b"avif"):
        return _video(data, md5)
    try:
        image = Image.open(io.BytesIO(data))
        ext = EXTENSIONS[image.format]
        moving = getattr(image, "n_frames", 1) > 1 and ext in ("gif", "webp")
        image.seek(0)
        small, width, height = preview(image)
    except (OSError, KeyError) as e:
        raise Unsupported(f"a file that is no picture or video the app knows ({data[:12]!r}): {e}") from e
    cover = id_of("image", md5)
    files = {f"images/{cover}.jpg": small}
    # A GIF of a single frame has no other way to keep its file.
    if moving or ext == "gif":
        id_ = id_of("animation", md5)
        path = f"animations/{id_}.{ext}"
        embed = {"id": id_, "ext": ext, "cover": cover, "w": width, "h": height, "bytes": len(data)}
        return Media({"note_animation": _json(embed)}, {**files, path: data}, path)
    id_ = id_of("original", md5)
    path = f"originals/{id_}.{ext}"
    embed = {"id": cover, "w": width, "h": height, "original": {"id": id_, "ext": ext, "bytes": len(data)}}
    return Media({"note_image": _json(embed)}, {**files, path: data}, path)


def _video(data: bytes, md5: str) -> Media:
    with tempfile.TemporaryDirectory() as tmp:
        file = Path(tmp) / "video.mp4"
        file.write_bytes(data)
        info = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "format=duration:stream=codec_name",
             "-of", "json", str(file)], check=True, capture_output=True).stdout)
        if not info.get("streams"):
            raise Unsupported("an MP4 without a picture")
        # ffmpeg turns the frame upright by itself.
        frame = subprocess.run(["ffmpeg", "-v", "error", "-i", str(file), "-frames:v", "1", "-f", "image2pipe", "-c:v",
                                "png", "-"], check=True, capture_output=True).stdout
    small, width, height = preview(Image.open(io.BytesIO(frame)))
    cover, id_ = id_of("image", md5), id_of("video", md5)
    path = f"videos/{id_}.mp4"
    embed = {"id": id_, "cover": cover, "w": width, "h": height, "ms": round(float(info["format"]["duration"]) * 1000),
             "bytes": len(data)}
    return Media({"note_video": _json(embed)}, {f"images/{cover}.jpg": small, path: data}, path)


def _json(value: dict) -> str:
    return json.dumps(value, separators=(",", ":"))
