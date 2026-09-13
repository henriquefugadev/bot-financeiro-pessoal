# backend/tests/test_storage.py
from unittest.mock import patch, MagicMock
from app.services.storage import upload_receipt_image, download_telegram_file

@patch("app.services.storage.requests")
def test_download_telegram_file(mock_requests):
    # Mock first call (getFile) - returns file path
    mock_getfile_response = MagicMock()
    mock_getfile_response.json.return_value = {"result": {"file_path": "photos/file123.jpg"}}

    # Mock second call (download file) - returns actual bytes
    mock_download_response = MagicMock()
    mock_download_response.content = b"fake_image_bytes"

    mock_requests.get.side_effect = [mock_getfile_response, mock_download_response]

    result = download_telegram_file("file123", "fake_token")
    assert result == b"fake_image_bytes"
    assert mock_requests.get.call_count == 2

@patch("app.services.storage.requests.post")
@patch("app.services.storage.SUPABASE_URL", "https://example.supabase.co")
@patch("app.services.storage.SUPABASE_KEY", "fake_key")
def test_upload_receipt_image(mock_post):
    """Test upload_receipt_image uploads to Supabase Storage."""
    mock_post.return_value = MagicMock()

    result = upload_receipt_image(b"fake_bytes", "image.jpg")
    assert "example.supabase.co" in result
