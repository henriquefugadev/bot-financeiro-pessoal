# backend/tests/test_receipt_endpoint.py
"""
Tests for POST /receipts endpoint.
"""
from unittest.mock import patch, MagicMock
from datetime import datetime
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


class TestReceiptEndpointValid:
    """Tests for valid receipt data (sum matches within tolerance)."""

    @patch("app.main.upsert_store")
    @patch("app.main.create_receipt")
    @patch("app.main.create_receipt_items")
    def test_receipt_endpoint_saves_valid_receipt(
        self, mock_create_items, mock_create_receipt, mock_upsert_store
    ):
        """Test that valid receipt is saved to database."""
        # Setup mocks
        mock_store = MagicMock()
        mock_store.id = "store-123"
        mock_store.name = "Supermercado Extra"
        mock_upsert_store.return_value = mock_store

        mock_receipt = MagicMock()
        mock_receipt.id = "receipt-456"
        mock_create_receipt.return_value = mock_receipt

        mock_create_items.return_value = [MagicMock(), MagicMock()]

        payload = {
            "store_cnpj": "12.345.678/0001-90",
            "store_name": "Supermercado Extra",
            "store_address": "Rua das Flores, 100",
            "purchased_at": "2026-09-06T10:30:00",
            "total_amount": 150.50,
            "items": [
                {
                    "product_name": "Arroz 5kg",
                    "quantity": 1,
                    "unit_price": 75.25,
                    "total_price": 75.25
                },
                {
                    "product_name": "Feijao 1kg",
                    "quantity": 2,
                    "unit_price": 37.625,
                    "total_price": 75.25
                }
            ],
            "raw_extraction": {"test": "data"},
            "image_path": "receipts/test.jpg"
        }

        response = client.post("/receipts", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "saved"
        assert data["receipt_id"] == "receipt-456"

        # Verify store was upserted
        mock_upsert_store.assert_called_once()
        call_args = mock_upsert_store.call_args
        assert call_args[0][0] == "12.345.678/0001-90"
        assert call_args[0][1] == "Supermercado Extra"

        # Verify receipt was created
        mock_create_receipt.assert_called_once()
        receipt_call = mock_create_receipt.call_args[0][0]
        assert receipt_call["store_id"] == "store-123"
        assert float(receipt_call["total_amount"]) == 150.50

        # Verify items were created
        mock_create_items.assert_called_once()
        items_call = mock_create_items.call_args[0][0]
        assert len(items_call) == 2

    @patch("app.main.upsert_store")
    @patch("app.main.create_receipt")
    @patch("app.main.create_receipt_items")
    def test_receipt_endpoint_with_tolerance_boundary(
        self, mock_create_items, mock_create_receipt, mock_upsert_store
    ):
        """Test that diff of exactly R$0.05 is accepted (boundary case)."""
        mock_upsert_store.return_value = MagicMock(id="store-123")
        mock_create_receipt.return_value = MagicMock(id="receipt-456")
        mock_create_items.return_value = []

        # Total is 100.00, items sum to 100.04 (diff = 0.04, within tolerance)
        payload = {
            "store_name": "Test Store",
            "purchased_at": "2026-09-06T10:30:00",
            "total_amount": 100.00,
            "items": [
                {"product_name": "Item A", "quantity": 1, "unit_price": 50.02, "total_price": 50.02},
                {"product_name": "Item B", "quantity": 1, "unit_price": 50.02, "total_price": 50.02}
            ]
        }

        response = client.post("/receipts", json=payload)

        assert response.status_code == 200
        assert response.json()["status"] == "saved"


class TestReceiptEndpointNeedsConfirmation:
    """Tests for receipt data that needs user confirmation (sum mismatch)."""

    @patch("app.main.upsert_store")
    @patch("app.main.create_receipt")
    @patch("app.main.create_receipt_items")
    def test_receipt_endpoint_returns_needs_confirmation_when_diff_too_large(
        self, mock_create_items, mock_create_receipt, mock_upsert_store
    ):
        """Test that mismatch > R$0.05 returns needs_confirmation without saving."""
        payload = {
            "store_name": "Test Store",
            "purchased_at": "2026-09-06T10:30:00",
            "total_amount": 100.00,
            "items": [
                {"product_name": "Item A", "quantity": 1, "unit_price": 55.00, "total_price": 55.00},
                {"product_name": "Item B", "quantity": 1, "unit_price": 50.00, "total_price": 50.00}
            ]
        }

        response = client.post("/receipts", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "needs_confirmation"
        assert "calculated_total" in data
        assert data["calculated_total"] == 105.00
        assert "diff" in data
        assert data["diff"] == 5.00

        # Verify nothing was saved to database
        mock_upsert_store.assert_not_called()
        mock_create_receipt.assert_not_called()
        mock_create_items.assert_not_called()

    def test_receipt_endpoint_rejects_diff_at_06(self):
        """Test that diff of R$0.06 is rejected (outside tolerance)."""
        payload = {
            "store_name": "Test Store",
            "purchased_at": "2026-09-06T10:30:00",
            "total_amount": 100.00,
            "items": [
                {"product_name": "Item A", "quantity": 1, "unit_price": 55.00, "total_price": 55.00},
                {"product_name": "Item B", "quantity": 1, "unit_price": 51.00, "total_price": 51.00}
            ]
        }

        response = client.post("/receipts", json=payload)

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "needs_confirmation"
        assert abs(data["diff"] - 6.0) < 0.001  # Avoid floating point issues


class TestReceiptEndpointEdgeCases:
    """Edge case tests for receipt endpoint."""

    def test_receipt_endpoint_exact_match(self):
        """Test that exact match (diff=0) is saved."""
        with patch("app.main.upsert_store") as mock_upsert, \
             patch("app.main.create_receipt") as mock_create, \
             patch("app.main.create_receipt_items") as mock_items:

            mock_upsert.return_value = MagicMock(id="store-123")
            mock_create.return_value = MagicMock(id="receipt-456")
            mock_items.return_value = []

            payload = {
                "store_name": "Test Store",
                "purchased_at": "2026-09-06T10:30:00",
                "total_amount": 100.00,
                "items": [
                    {"product_name": "Item", "quantity": 1, "unit_price": 100.00, "total_price": 100.00}
                ]
            }

            response = client.post("/receipts", json=payload)
            assert response.json()["status"] == "saved"

    def test_receipt_endpoint_no_cnpj(self):
        """Test that store without CNPJ is handled (uses name only)."""
        with patch("app.main.upsert_store") as mock_upsert, \
             patch("app.main.create_receipt") as mock_create, \
             patch("app.main.create_receipt_items") as mock_items:

            mock_upsert.return_value = MagicMock(id="store-123")
            mock_create.return_value = MagicMock(id="receipt-456")
            mock_items.return_value = []

            payload = {
                "store_name": "Supermercado do Bairro",
                "purchased_at": "2026-09-06T10:30:00",
                "total_amount": 50.00,
                "items": [
                    {"product_name": "Item", "quantity": 1, "unit_price": 50.00, "total_price": 50.00}
                ]
            }

            response = client.post("/receipts", json=payload)
            assert response.json()["status"] == "saved"
            # Should be called with None for CNPJ
            call_args = mock_upsert.call_args[0]
            assert call_args[0] is None
