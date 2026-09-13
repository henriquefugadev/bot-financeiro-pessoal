# backend/tests/test_database.py
"""
Tests for database service.
"""
from unittest.mock import patch, MagicMock, PropertyMock
from datetime import datetime


class TestDatabaseUrlRequired:
    """Tests for DATABASE_URL environment variable requirement."""

    def test_get_engine_raises_without_database_url(self):
        """Test that get_engine raises ValueError when DATABASE_URL is not set."""
        with patch.dict("os.environ", {}, clear=True):
            # Need to reimport to pick up the patched environment
            import importlib
            import app.services.database as db_module
            importlib.reload(db_module)

            try:
                db_module.DATABASE_URL = None
                db_module.get_engine()
                assert False, "Should have raised ValueError"
            except ValueError as e:
                assert "DATABASE_URL not set" in str(e)


class TestUpsertStore:
    """Tests for upsert_store function."""

    @patch("app.services.database.get_session")
    @patch("app.services.database.Store")
    def test_upsert_store_creates_new_when_not_exists(self, mock_store_class, mock_get_session):
        """Test upsert_store creates new store when CNPJ doesn't exist."""
        mock_session = MagicMock()
        mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_get_session.return_value.__exit__ = MagicMock(return_value=None)

        # Simulate no existing store
        mock_query = MagicMock()
        mock_query.filter.return_value.first.return_value = None
        mock_session.query.return_value = mock_query

        mock_store_instance = MagicMock()
        mock_store_class.return_value = mock_store_instance

        from app.services.database import upsert_store
        result = upsert_store(cnpj="12345678000100", name="Test Store")

        mock_store_class.assert_called_once()
        mock_session.add.assert_called_once()
        assert result is mock_store_instance

    @patch("app.services.database.get_session")
    @patch("app.services.database.Store")
    def test_upsert_store_returns_existing(self, mock_store_class, mock_get_session):
        """Test upsert_store returns existing store when CNPJ exists."""
        mock_session = MagicMock()
        mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_get_session.return_value.__exit__ = MagicMock(return_value=None)

        # Simulate existing store
        existing_store = MagicMock()
        existing_store.id = "existing-id"
        mock_query = MagicMock()
        mock_query.filter.return_value.first.return_value = existing_store
        mock_session.query.return_value = mock_query

        from app.services.database import upsert_store
        result = upsert_store(cnpj="12345678000100", name="Test Store")

        # Should NOT create new store
        mock_store_class.assert_not_called()
        assert result is existing_store


class TestCreateReceipt:
    """Tests for create_receipt function."""

    @patch("app.services.database.get_session")
    @patch("app.services.database.Receipt")
    def test_create_receipt_with_all_fields(self, mock_receipt_class, mock_get_session):
        """Test create_receipt creates receipt with all fields."""
        mock_session = MagicMock()
        mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_get_session.return_value.__exit__ = MagicMock(return_value=None)

        mock_receipt_instance = MagicMock()
        mock_receipt_instance.id = "new-receipt-id"
        mock_receipt_class.return_value = mock_receipt_instance

        from app.services.database import create_receipt
        result = create_receipt(
            store_id="store-123",
            purchased_at=datetime(2026, 9, 6),
            total_amount=150.50,
            extraction_confirmed=True
        )

        mock_receipt_class.assert_called_once()
        mock_session.add.assert_called_once()
        assert result is mock_receipt_instance

    @patch("app.services.database.get_session")
    @patch("app.services.database.Receipt")
    def test_create_receipt_minimal_fields(self, mock_receipt_class, mock_get_session):
        """Test create_receipt works with minimal required fields."""
        mock_session = MagicMock()
        mock_get_session.return_value.__enter__ = MagicMock(return_value=mock_session)
        mock_get_session.return_value.__exit__ = MagicMock(return_value=None)

        mock_receipt_instance = MagicMock()
        mock_receipt_instance.id = "new-receipt-id"
        mock_receipt_class.return_value = mock_receipt_instance

        from app.services.database import create_receipt
        result = create_receipt(
            store_id="store-123",
            purchased_at=datetime(2026, 9, 6),
            total_amount=100.00
        )

        mock_receipt_class.assert_called_once()
        assert result is mock_receipt_instance
