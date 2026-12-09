"""Normalise phone photos before the reader sees them (plan step 2.5).

- only JPEG and PNG are accepted, checked by the file's content, not its name
  (iPhones convert HEIC to JPEG themselves when the upload asks for JPEG/PNG)
- apply EXIF rotation (phones store portrait photos sideways + a flag)
- shrink to MAX_LONG_SIDE so reading stays fast
"""
from pathlib import Path

from PIL import Image, ImageOps

import settings

ALLOWED = {".jpg", ".jpeg", ".png"}
SIGNATURES = {"JPEG": b"\xff\xd8\xff", "PNG": b"\x89PNG\r\n\x1a\n"}
ONLY = "Only JPEG and PNG photos can be uploaded."


def allowed(filename: str, head: bytes) -> bool:
    """True when the name ends .jpg/.jpeg/.png and the first bytes really are JPEG or PNG."""
    return (Path(filename or "").suffix.lower() in ALLOWED
            and any(head.startswith(sig) for sig in SIGNATURES.values()))


def normalise(src: Path, dst_dir: Path) -> Path:
    """Return path to a JPEG the reader can open."""
    if src.suffix.lower() not in ALLOWED:
        raise ValueError(f"{ONLY} Got {src.suffix or 'no extension'}.")
    img = Image.open(src, formats=tuple(SIGNATURES))  # Pillow refuses anything else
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
