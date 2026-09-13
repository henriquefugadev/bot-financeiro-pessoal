# backend/tests/test_webhook.py
"""
Tests for Telegram webhook handler with photo receipt processing.
"""
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
import json
import os

# Set required environment variables before importing app
os.environ.setdefault("TELEGRAM_TOKEN", "test_token")

from app.main import app

client = TestClient(app)


@patch("app.main.requests")
@patch("app.main.download_telegram_file")
@patch("app.main.compress_image")
@patch("app.main.upload_receipt_image")
@patch("app.main.extract_receipt")
@patch("app.main.upsert_store")
@patch("app.main.create_receipt")
@patch("app.main.create_receipt_items")
def test_webhook_handles_photo_message(
    mock_create_items,
    mock_create_receipt,
    mock_upsert_store,
    mock_extract,
    mock_upload,
    mock_compress,
    mock_download,
    mock_storage_requests
):
    """
    Test that webhook correctly processes a photo message:
    1. Downloads from Telegram
    2. Compresses image
    3. Uploads to Supabase Storage
    4. Calls Gemini extractor
    5. Validates sum and persists to DB
    6. Sends result message to Telegram
    """
    # Mock Telegram file download
    mock_download.return_value = b"fake_image_bytes"

    # Mock compression
    mock_compress.return_value = b"compressed_image_bytes"

    # Mock upload to Supabase
    mock_upload.return_value = "https://example.supabase.co/storage/v1/object/public/receipts/test.jpg"

    # Mock Gemini extraction - valid sum
    mock_extract.return_value = {
        "candidates": [{
            "content": {
                "parts": [{
                    "text": json.dumps({
                        "store_name": "Supermercado Extra",
                        "cnpj": "12.345.678/0001-90",
                        "purchased_at": "2026-09-06T10:30:00",
                        "total_amount": 100.50,
                        "items": [
                            {"product_name": "Arroz 5kg", "quantity": 1, "unit_price": 25.50, "total_price": 25.50},
                            {"product_name": "Feijao 1kg", "quantity": 2, "unit_price": 12.00, "total_price": 24.00},
                            {"product_name": "Macarrao", "quantity": 3, "unit_price": 10.00, "total_price": 30.00},
                            {"product_name": "Oleo", "quantity": 1, "unit_price": 21.00, "total_price": 21.00}
                        ]
                    })
                }]
            }
        }]
    }

    # Mock DB operations
    mock_upsert_store.return_value = MagicMock(id="store-123")
    mock_create_receipt.return_value = MagicMock(id="receipt-456")
    mock_create_items.return_value = []

    # Mock storage requests (for Supabase upload)
    mock_storage_requests.post.return_value = MagicMock()

    # Send webhook payload
    payload = {
        "message": {
            "chat": {"id": 123456789},
            "photo": [{"file_id": "photo_file_id"}]
        }
    }

    response = client.post("/webhook/telegram", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

    # Verify the flow was executed
    mock_download.assert_called_once()
    mock_compress.assert_called_once_with(b"fake_image_bytes")
    mock_upload.assert_called_once()
    mock_extract.assert_called_once()
    mock_upsert_store.assert_called_once()
    mock_create_receipt.assert_called_once()
    mock_create_items.assert_called_once()


@patch("app.main.requests")
@patch("app.main.download_telegram_file")
@patch("app.main.compress_image")
@patch("app.main.upload_receipt_image")
@patch("app.main.extract_receipt")
def test_webhook_handles_sum_mismatch(
    mock_extract,
    mock_upload,
    mock_compress,
    mock_download,
    mock_storage_requests
):
    """
    Test that webhook asks for confirmation when sum doesn't match total.
    """
    # Mock Telegram file download
    mock_download.return_value = b"fake_image_bytes"
    mock_compress.return_value = b"compressed_image_bytes"
    mock_upload.return_value = "https://example.supabase.co/storage/v1/object/public/receipts/test.jpg"

    # Mock Gemini extraction - SUM MISMATCH (items sum to 50.00, total is 100.00)
    mock_extract.return_value = {
        "candidates": [{
            "content": {
                "parts": [{
                    "text": json.dumps({
                        "store_name": "Supermercado Extra",
                        "purchased_at": "2026-09-06T10:30:00",
                        "total_amount": 100.00,
                        "items": [
                            {"product_name": "Item 1", "quantity": 1, "unit_price": 25.00, "total_price": 25.00},
                            {"product_name": "Item 2", "quantity": 1, "unit_price": 25.00, "total_price": 25.00}
                        ]
                    })
                }]
            }
        }]
    }

    mock_storage_requests.post.return_value = MagicMock()

    payload = {
        "message": {
            "chat": {"id": 123456789},
            "photo": [{"file_id": "photo_file_id"}]
        }
    }

    response = client.post("/webhook/telegram", json=payload)
    assert response.status_code == 200

    # Should return pending_confirmation status
    assert response.json()["status"] == "pending_confirmation"


@patch("app.main.requests")
def test_webhook_handles_text_message(mock_requests):
    """Test that text messages are acknowledged without sending response."""
    mock_requests.post.return_value = MagicMock()

    payload = {
        "message": {
            "chat": {"id": 123456789},
            "text": "Olá, tudo bem?"
        }
    }

    response = client.post("/webhook/telegram", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    # Regular text messages don't trigger any response


@patch("app.main.requests")
def test_webhook_handles_start_command(mock_requests):
    """Test that /start command sends welcome message."""
    mock_requests.post.return_value = MagicMock()

    payload = {
        "message": {
            "chat": {"id": 123456789},
            "text": "/start"
        }
    }

    response = client.post("/webhook/telegram", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

    # Verify welcome message was sent
    mock_requests.post.assert_called()
    call_args = mock_requests.post.call_args
    assert "sendMessage" in call_args[0][0]
    assert "Olá" in call_args[1]["json"]["text"]


@patch.dict("os.environ", {"TELEGRAM_SECRET_TOKEN": "my_secret_token"}, clear=False)
@patch("app.main.requests")
def test_webhook_rejects_unauthorized_request(mock_requests):
    """Test that requests without valid secret token are rejected when token is configured."""
    # Need to reload main to pick up new env var
    import importlib
    import app.main as main_module
    importlib.reload(main_module)

    # Re-create client with reloaded module
    from fastapi.testclient import TestClient
    test_client = TestClient(main_module.app)

    payload = {
        "message": {
            "chat": {"id": 123456789},
            "text": "/start"
        }
    }

    response = test_client.post(
        "/webhook/telegram",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong_token"}
    )
    assert response.status_code == 403


@patch.dict("os.environ", {"TELEGRAM_SECRET_TOKEN": "my_secret_token"})
@patch("app.main.requests")
def test_webhook_accepts_authorized_request(mock_requests):
    """Test that requests with valid secret token are accepted."""
    mock_requests.post.return_value = MagicMock()

    payload = {
        "message": {
            "chat": {"id": 123456789},
            "text": "/start"
        }
    }

    response = client.post(
        "/webhook/telegram",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "my_secret_token"}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
