import sqlalchemy as sa

revision = '001_initial'
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    # Create stores table
    op.execute("""
        CREATE TABLE IF NOT EXISTS stores (
            id TEXT PRIMARY KEY DEFAULT uuid_generate_v4()::text,
            cnpj TEXT UNIQUE,
            name TEXT NOT NULL,
            address TEXT
        )
    """)

    # Create receipts table
    op.execute("""
        CREATE TABLE IF NOT EXISTS receipts (
            id TEXT PRIMARY KEY DEFAULT uuid_generate_v4()::text,
            store_id TEXT REFERENCES stores(id),
            purchased_at TIMESTAMPTZ NOT NULL,
            total_amount NUMERIC(10,2) NOT NULL,
            extraction_confirmed BOOLEAN DEFAULT FALSE,
            raw_extraction TEXT,
            image_path TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
    """)

    # Create receipt_items table
    op.execute("""
        CREATE TABLE IF NOT EXISTS receipt_items (
            id TEXT PRIMARY KEY DEFAULT uuid_generate_v4()::text,
            receipt_id TEXT REFERENCES receipts(id),
            product_name TEXT NOT NULL,
            product_code TEXT,
            quantity NUMERIC(10,3) NOT NULL,
            unit_price NUMERIC(10,4) NOT NULL,
            total_price NUMERIC(10,2) NOT NULL
        )
    """)

def downgrade():
    op.execute("DROP TABLE IF EXISTS receipt_items")
    op.execute("DROP TABLE IF EXISTS receipts")
    op.execute("DROP TABLE IF EXISTS stores")
