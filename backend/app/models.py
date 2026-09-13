from sqlalchemy import create_engine, Column, Integer, String, DateTime, Numeric, ForeignKey, Text, Boolean, LargeBinary
from sqlalchemy.orm import declarative_base, relationship
from datetime import datetime

Base = declarative_base()

class Store(Base):
    __tablename__ = "stores"
    id = Column(String, primary_key=True, default=lambda: __import__("uuid").uuid4().hex)
    cnpj = Column(String, unique=True)
    name = Column(String, nullable=False)
    address = Column(String)

class Receipt(Base):
    __tablename__ = "receipts"
    id = Column(String, primary_key=True, default=lambda: __import__("uuid").uuid4().hex)
    store_id = Column(String, ForeignKey("stores.id"))
    purchased_at = Column(DateTime, nullable=False)
    total_amount = Column(Numeric(10,2), nullable=False)
    extraction_confirmed = Column(Boolean, default=False)
    raw_extraction = Column(Text)
    image_path = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

class ReceiptItem(Base):
    __tablename__ = "receipt_items"
    id = Column(String, primary_key=True, default=lambda: __import__("uuid").uuid4().hex)
    receipt_id = Column(String, ForeignKey("receipts.id"))
    product_name = Column(String, nullable=False)
    product_code = Column(String)
    quantity = Column(Numeric(10,3), nullable=False)
    unit_price = Column(Numeric(10,4), nullable=False)
    total_price = Column(Numeric(10,2), nullable=False)

print("Schema definido conforme CLAUDE.md")
