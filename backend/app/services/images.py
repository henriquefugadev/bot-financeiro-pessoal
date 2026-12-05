"""Preparação da foto: corrige rotação do celular, reduz e reexporta em JPEG."""
from __future__ import annotations

import logging
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

MAX_WIDTH = 1600
MAX_HEIGHT = 4096
JPEG_QUALITY = 82


class ImageError(Exception):
    pass


def prepare_image(image_bytes: bytes) -> bytes:
    try:
        img = Image.open(BytesIO(image_bytes))
        img = ImageOps.exif_transpose(img)  # foto de celular costuma vir "deitada" no EXIF
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageError("Não reconheci esse arquivo como imagem. Envie a nota como foto (JPG/PNG).") from exc

    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")

    img.thumbnail((MAX_WIDTH, MAX_HEIGHT), Image.Resampling.LANCZOS)

    out = BytesIO()
    img.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    data = out.getvalue()
    logger.info(
        "Imagem preparada: %d KB -> %d KB (%dx%d)",
        len(image_bytes) // 1024,
        len(data) // 1024,
        img.width,
        img.height,
    )
    return data
