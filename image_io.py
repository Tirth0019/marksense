"""Normalise phone photos before the reader sees them (plan step 2.5).

- iPhone HEIC/HEIF -> JPEG (OpenCV cannot read HEIC)
- apply EXIF rotation (phones store portrait photos sideways + a flag)
- shrink to MAX_LONG_SIDE so reading stays fast
"""
from pathlib import Path

from PIL import Image, ImageOps

import settings

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:  # still works for JPG/PNG
    pass

ALLOWED = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}


def normalise(src: Path, dst_dir: Path) -> Path:
    """Return path to a JPEG the reader can open."""
    if src.suffix.lower() not in ALLOWED:
        raise ValueError(f"Unsupported file type: {src.suffix}")
    img = Image.open(src)
    img = ImageOps.exif_transpose(img).convert("RGB")
    long_side = max(img.size)
    if long_side > settings.MAX_LONG_SIDE:
        scale = settings.MAX_LONG_SIDE / long_side
        img = img.resize((round(img.width * scale), round(img.height * scale)),
                         Image.LANCZOS)
    dst = dst_dir / f"{src.stem}.jpg"
    img.save(dst, "JPEG", quality=92)
    return dst


def preview(src: Path, width: int) -> Path:
    """Smaller JPEG copy of an image for phone screens, cached beside the original."""
    dst = src.with_name(f"{src.stem}_w{width}.jpg")
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    img = Image.open(src).convert("RGB")
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
    tmp = dst.with_suffix(".tmp")
    img.save(tmp, "JPEG", quality=80, optimize=True, progressive=True)
    tmp.replace(dst)  # atomic: a half-written preview is never served
    return dst
