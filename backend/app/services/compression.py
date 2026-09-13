# backend/app/services/compression.py
from io import BytesIO
from PIL import Image
from app.services.logger import get_logger

logger = get_logger("compression")

MAX_WIDTH = 1500
JPEG_QUALITY = 80

def compress_image(image_bytes: bytes) -> bytes:
    """Compress image: resize to max 1500px width, save as JPEG 80%."""
    logger.info(f"Comprimindo imagem: {len(image_bytes)} bytes")

    img = Image.open(BytesIO(image_bytes))

    # Convert to RGB if necessary (for PNG with transparency)
    if img.mode in ('RGBA', 'P'):
        img = img.convert('RGB')

    # Resize if wider than MAX_WIDTH
    if img.width > MAX_WIDTH:
        ratio = MAX_WIDTH / img.width
        new_height = int(img.height * ratio)
        img = img.resize((MAX_WIDTH, new_height), Image.Resampling.LANCZOS)
        logger.info(f"Imagem redimensionada para {img.width}x{img.height}")

    # Save as JPEG
    output = BytesIO()
    img.save(output, format='JPEG', quality=JPEG_QUALITY, optimize=True)
    compressed_bytes = output.getvalue()

    logger.info(f"Imagem comprimida: {len(compressed_bytes)} bytes ({len(compressed_bytes)/len(image_bytes)*100:.1f}% do original)")
    return compressed_bytes
