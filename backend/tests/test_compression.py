# backend/tests/test_compression.py
from app.services.compression import compress_image

def test_compress_image_preserves_content():
    # Create a simple 10x10 white image
    from PIL import Image
    import io

    img = Image.new('RGB', (2000, 3000), color='white')
    buf = io.BytesIO()
    img.save(buf, format='JPEG')
    original_bytes = buf.getvalue()

    compressed = compress_image(original_bytes)

    # Should be smaller after compression
    assert len(compressed) < len(original_bytes)

    # Should be valid JPEG
    result = Image.open(io.BytesIO(compressed))
    assert result.format == 'JPEG'
    assert result.size[0] <= 1500  # Width capped
