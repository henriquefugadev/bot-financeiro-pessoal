# backend/app/services/database.py
"""
Database service for the financial system.
Handles connection, store, receipt, and receipt item operations.
"""
import os
from contextlib import contextmanager
from typing import Optional, Dict, Any, List

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.engine import Engine

from app.models import Store, Receipt, ReceiptItem, Base
from app.services.logger import get_logger

logger = get_logger(__name__)

# Database URL from environment
DATABASE_URL = os.environ.get("DATABASE_URL")


def get_engine() -> Engine:
    """Get SQLAlchemy engine instance."""
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL not set")
    engine = create_engine(DATABASE_URL)
    return engine


@contextmanager
def get_session() -> Session:
    """Context manager for database sessions."""
    engine = get_engine()
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db():
    """Initialize database tables."""
    engine = get_engine()
    Base.metadata.create_all(engine)


def upsert_store(cnpj: str = None, name: str = None, address: str = None) -> Optional[Store]:
    """Insert or update a store."""
    with get_session() as session:
        if cnpj:
            store = session.query(Store).filter(Store.cnpj == cnpj).first()
            if store:
                if name and store.name != name:
                    store.name = name
                if address and store.address != address:
                    store.address = address
                session.flush()
                return store

        if name:
            store = session.query(Store).filter(Store.name == name).first()
            if store:
                if cnpj and store.cnpj is None:
                    store.cnpj = cnpj
                if address and store.address != address:
                    store.address = address
                session.flush()
                return store

        store = Store(cnpj=cnpj, name=name, address=address)
        session.add(store)
        session.flush()
        logger.info(f"Created new store: {store.id} ({name})")
        return store


def create_receipt(
    store_id: str,
    purchased_at,
    total_amount: float,
    extraction_confirmed: bool = False,
    raw_extraction: str = None,
    image_path: str = None
) -> Receipt:
    """Create a new receipt."""
    with get_session() as session:
        receipt = Receipt(
            store_id=store_id,
            purchased_at=purchased_at,
            total_amount=total_amount,
            extraction_confirmed=extraction_confirmed,
            raw_extraction=raw_extraction,
            image_path=image_path
        )
        session.add(receipt)
        session.flush()
        logger.info(f"Created receipt: {receipt.id} (total: R${total_amount})")
        return receipt


def create_receipt_with_items(
    store_id: str,
    purchased_at,
    total_amount: float,
    extraction_confirmed: bool = False,
    raw_extraction: str = None,
    image_path: str = None,
    items: List[Dict[str, Any]] = None
) -> Receipt:
    """
    Create a receipt and its items in a single transaction.
    If items creation fails, the receipt is rolled back.

    Args:
        store_id: ID of the store
        purchased_at: Purchase datetime
        total_amount: Total receipt amount
        extraction_confirmed: Whether extraction was validated
        raw_extraction: Raw JSON from extraction
        image_path: Path to stored image
        items: List of item dicts containing:
            - product_name: Name of the product
            - product_code: Optional EAN code
            - quantity: Quantity purchased
            - unit_price: Price per unit
            - total_price: Total price for this line

    Returns:
        The created Receipt instance
    """
    with get_session() as session:
        # Create receipt
        receipt = Receipt(
            store_id=store_id,
            purchased_at=purchased_at,
            total_amount=total_amount,
            extraction_confirmed=extraction_confirmed,
            raw_extraction=raw_extraction,
            image_path=image_path
        )
        session.add(receipt)
        session.flush()
        logger.info(f"Created receipt: {receipt.id} (total: R${total_amount})")

        # Create items within the same transaction
        created_items = []
        for item_data in (items or []):
            item = ReceiptItem(
                receipt_id=receipt.id,
                product_name=item_data.get("product_name", "Unknown"),
                product_code=item_data.get("product_code"),
                quantity=item_data.get("quantity", 1),
                unit_price=item_data.get("unit_price", 0),
                total_price=item_data.get("total_price", 0)
            )
            session.add(item)
            created_items.append(item)

        session.flush()
        logger.info(f"Created {len(created_items)} items for receipt {receipt.id}")

        # Return receipt with items attached
        return receipt


def create_receipt_items(receipt_id: str, items: List[Dict[str, Any]]) -> List[ReceiptItem]:
    """
    Create receipt items for a receipt.
    Args:
        receipt_id: ID of the parent receipt
        items: List of item dicts containing:
            - product_name: Name of the product
            - product_code: Optional EAN code
            - quantity: Quantity purchased
            - unit_price: Price per unit
            - total_price: Total price for this line
    Returns:
        List of created ReceiptItem instances
    """
    with get_session() as session:
        created_items = []
        for item_data in items:
            item = ReceiptItem(
                receipt_id=receipt_id,
                product_name=item_data["product_name"],
                product_code=item_data.get("product_code"),
                quantity=item_data["quantity"],
                unit_price=item_data["unit_price"],
                total_price=item_data["total_price"]
            )
            session.add(item)
            created_items.append(item)

        session.flush()
        logger.info(f"Created {len(created_items)} items for receipt {receipt_id}")
        return created_items


def get_receipt_by_id(receipt_id: str) -> Optional[Receipt]:
    """Get a receipt by its ID."""
    with get_session() as session:
        return session.query(Receipt).filter(Receipt.id == receipt_id).first()


def get_store_by_cnpj(cnpj: str) -> Optional[Store]:
    """Get a store by its CNPJ."""
    with get_session() as session:
        return session.query(Store).filter(Store.cnpj == cnpj).first()


def get_receipt_items(receipt_id: str) -> List[ReceiptItem]:
    """Get all items for a receipt."""
    with get_session() as session:
        return session.query(ReceiptItem).filter(ReceiptItem.receipt_id == receipt_id).all()
