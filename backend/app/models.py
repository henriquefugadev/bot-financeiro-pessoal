"""Modelos SQLAlchemy. O schema oficial do Postgres está em db/migrations/*.sql
(os dois precisam andar juntos). Os tipos são genéricos pra os testes rodarem
também em SQLite."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.rag.vector import Vector
from app.tenant import TenantScoped

JSONType = JSON().with_variant(JSONB(), "postgresql")

# Casa da família, criada pela 004 com os dados que já existiam.
FAMILY_HOUSEHOLD_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Dimensão dos embeddings (gemini-embedding-001 com outputDimensionality=768). Igual à 005.
EMBEDDING_DIM = 768


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Household(Base):
    """Casa: dona dos dados. Tabelas com o mixin `TenantScoped` apontam pra cá (004)."""

    __tablename__ = "households"
    __table_args__ = (
        CheckConstraint(
            "billing_status in ('trial', 'active', 'past_due', 'canceled', 'courtesy')",
            name="households_billing_status_check",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    billing_status: Mapped[str] = mapped_column(Text, nullable=False, default="trial")
    # módulos ligados na casa, ex.: {"investments": true}
    modules: Mapped[Any] = mapped_column(JSONType, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class HouseholdMember(Base):
    """Usuário (Supabase Auth) de uma casa. Cada usuário pertence a no máximo uma casa."""

    __tablename__ = "household_members"
    __table_args__ = (
        CheckConstraint("role in ('owner', 'member')", name="household_members_role_check"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, unique=True)  # id do Supabase Auth
    email: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)  # owner | member
    telegram_chat_id: Mapped[Optional[int]] = mapped_column(BigInteger, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Store(TenantScoped, Base):
    __tablename__ = "stores"
    __table_args__ = (UniqueConstraint("household_id", "cnpj", name="stores_household_id_cnpj_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    cnpj: Mapped[Optional[str]] = mapped_column(String(14))
    name: Mapped[str] = mapped_column(Text, nullable=False)
    legal_name: Mapped[Optional[str]] = mapped_column(Text)
    normalized_name: Mapped[Optional[str]] = mapped_column(Text, index=True)
    address: Mapped[Optional[str]] = mapped_column(Text)
    city: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    receipts: Mapped[list["Receipt"]] = relationship(back_populates="store")


class Receipt(TenantScoped, Base):
    __tablename__ = "receipts"
    __table_args__ = (UniqueConstraint("household_id", "access_key", name="receipts_household_id_access_key_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("stores.id"))
    purchased_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    items_sum: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    access_key: Mapped[Optional[str]] = mapped_column(String(44))
    nfce_number: Mapped[Optional[str]] = mapped_column(Text)
    payment_method: Mapped[Optional[str]] = mapped_column(Text)
    extraction_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    # auto = soma bateu | user_total = usuário confirmou o total da nota | user_sum = usou a soma dos itens
    confirmation_mode: Mapped[str] = mapped_column(String(20), default="auto")
    extraction_model: Mapped[Optional[str]] = mapped_column(Text)
    raw_extraction: Mapped[Optional[Any]] = mapped_column(JSONType)
    image_path: Mapped[Optional[str]] = mapped_column(Text)
    telegram_chat_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(Text, nullable=False, default="Mercado")  # Mercado | Combustível
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    store: Mapped[Optional[Store]] = relationship(back_populates="receipts")
    items: Mapped[list["ReceiptItem"]] = relationship(
        back_populates="receipt", cascade="all, delete-orphan", order_by="ReceiptItem.line_number"
    )


class ReceiptItem(TenantScoped, Base):
    __tablename__ = "receipt_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("receipts.id", ondelete="CASCADE"), index=True)
    line_number: Mapped[Optional[int]] = mapped_column(Integer)
    product_name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[Optional[str]] = mapped_column(Text, index=True)
    product_code: Mapped[Optional[str]] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 3), nullable=False)
    unit: Mapped[Optional[str]] = mapped_column(String(10))
    unit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 4))
    total_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    discount: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=Decimal("0"))
    category: Mapped[Optional[str]] = mapped_column(Text)  # 005: Hortifruti, Laticínios... (consumo.ITEM_CATEGORIES)

    receipt: Mapped[Receipt] = relationship(back_populates="items")


class PendingReceipt(TenantScoped, Base):
    """Nota cuja soma não bateu, aguardando o usuário decidir pelos botões.

    A função serverless não guarda estado entre chamadas, então a extração
    fica no banco até o clique em "Salvar" ou "Descartar"."""

    __tablename__ = "pending_receipts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    chat_id: Mapped[Optional[int]] = mapped_column(BigInteger)  # null = enviada pelo site
    extraction: Mapped[Any] = mapped_column(JSONType, nullable=False)
    extraction_model: Mapped[Optional[str]] = mapped_column(Text)
    image_path: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | saved | discarded
    receipt_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("receipts.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProcessedUpdate(Base):
    """update_id já tratado — evita salvar a mesma nota 2x quando o Telegram reenvia."""

    __tablename__ = "processed_updates"

    update_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ============================================================ investimentos (002)
# Prefixo inv_. Valores com numeric; percentuais como fração (0 a 1).
# Classes: RF, ACOES_BR, FII, EXTERIOR, CRIPTO (check no SQL, sem tabela própria).


class InvMember(TenantScoped, Base):
    __tablename__ = "inv_members"
    __table_args__ = (
        UniqueConstraint("household_id", "telegram_chat_id", name="inv_members_household_id_telegram_chat_id_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    telegram_chat_id: Mapped[Optional[int]] = mapped_column(BigInteger)


class InvAccount(TenantScoped, Base):
    __tablename__ = "inv_accounts"
    __table_args__ = (UniqueConstraint("household_id", "name", name="inv_accounts_household_id_name_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    institution: Mapped[Optional[str]] = mapped_column(Text)
    owner_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("inv_members.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # b3 | exterior | cripto | manual


class InvSetting(TenantScoped, Base):
    __tablename__ = "inv_settings"

    # PK (household_id, key): cada casa tem as próprias configurações
    household_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("households.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[Any] = mapped_column(JSONType)


class InvGoal(TenantScoped, Base):
    __tablename__ = "inv_goals"
    __table_args__ = (UniqueConstraint("household_id", "code", name="inv_goals_household_id_code_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # reserva | mensal | datada | longo_prazo
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=99)
    target_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    months_of_expenses: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 2))
    target_date: Mapped[Optional[date]] = mapped_column(Date)
    monthly_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))         # mensal: valor fixo por mês
    income_target_monthly: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))  # longo_prazo: renda passiva alvo
    income_yield_aa: Mapped[Optional[Decimal]] = mapped_column(Numeric(6, 4))         # rendimento real usado na renda
    expected_real_return_aa: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0.04"))
    max_share: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("1"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    class_targets: Mapped[list["InvGoalClassTarget"]] = relationship(
        back_populates="goal", cascade="all, delete-orphan", order_by="InvGoalClassTarget.class_code"
    )


class InvGoalClassTarget(TenantScoped, Base):
    __tablename__ = "inv_goal_class_targets"

    goal_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inv_goals.id", ondelete="CASCADE"), primary_key=True)
    class_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    target_pct: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)

    goal: Mapped[InvGoal] = relationship(back_populates="class_targets")


class InvAsset(Base):
    __tablename__ = "inv_assets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[Optional[str]] = mapped_column(Text)
    class_code: Mapped[str] = mapped_column(String(20), nullable=False)
    market: Mapped[Optional[str]] = mapped_column(String(10))  # B3 | US | CRYPTO | None (genérico)
    currency: Mapped[str] = mapped_column(String(3), default="BRL")  # BRL | USD
    price_source: Mapped[Optional[str]] = mapped_column(String(20))  # brapi | yahoo | mercadobitcoin | None
    fractional: Mapped[bool] = mapped_column(Boolean, default=True)
    is_generic: Mapped[bool] = mapped_column(Boolean, default=False)


class InvHolding(TenantScoped, Base):
    """Posição atual (fonte da verdade). quantity 0 = "quero começar a comprar".
    manual_value (na moeda do ativo) vale quando não há quantidade × cotação."""

    __tablename__ = "inv_holdings"
    __table_args__ = (UniqueConstraint("account_id", "asset_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inv_accounts.id"), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inv_assets.id"), nullable=False)
    goal_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("inv_goals.id"), index=True)
    weight: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("1"))
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8))
    manual_value: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    value_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    account: Mapped[InvAccount] = relationship()
    asset: Mapped[InvAsset] = relationship()
    goal: Mapped[Optional[InvGoal]] = relationship()


class InvPrice(Base):
    __tablename__ = "inv_prices"

    asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inv_assets.id", ondelete="CASCADE"), primary_key=True)
    price_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InvMarketSeries(Base):
    __tablename__ = "inv_market_series"

    series: Mapped[str] = mapped_column(String(20), primary_key=True)  # USDBRL | CDI | IPCA | IBOV
    ref_date: Mapped[date] = mapped_column(Date, primary_key=True)
    value: Mapped[Decimal] = mapped_column(Numeric(20, 8), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InvSuggestion(TenantScoped, Base):
    __tablename__ = "inv_suggestions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reference_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    policy_snapshot: Mapped[Any] = mapped_column(JSONType, nullable=False)
    result: Mapped[Any] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="sugerido")  # sugerido | executado | descartado
    chat_id: Mapped[Optional[int]] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class InvImport(TenantScoped, Base):
    """Planilha da B3 lida, esperando o clique em Aplicar/Cancelar (serverless não guarda estado)."""

    __tablename__ = "inv_imports"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    positions: Mapped[Any] = mapped_column(JSONType, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | applied | cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class InvTransaction(TenantScoped, Base):
    """Log de movimentações. A posição vem de inv_holdings; a I2 usa isto pra rentabilidade."""

    __tablename__ = "inv_transactions"
    __table_args__ = (
        UniqueConstraint("household_id", "external_ref", name="inv_transactions_household_id_external_ref_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inv_accounts.id"), nullable=False)
    asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inv_assets.id"), nullable=False)
    goal_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("inv_goals.id"))
    type: Mapped[str] = mapped_column(String(20), nullable=False)  # compra | venda | provento | ajuste
    quantity: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8))
    unit_price: Mapped[Optional[Decimal]] = mapped_column(Numeric(20, 8))
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    fees: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), default="BRL")
    fx_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # sugestao | b3 | manual
    external_ref: Mapped[Optional[str]] = mapped_column(Text)
    # compra do "fiz assim" ou provento reinvestido nessa sugestão (provento sem isto = ainda não reinvestido)
    suggestion_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("inv_suggestions.id"), index=True)


# ============================================================ consumo e RAG (005)


class FuelFillup(TenantScoped, Base):
    """Abastecimento: da foto do cupom do posto (receipt_id) ou da mensagem "abasteci 40L a 6,19"."""

    __tablename__ = "fuel_fillups"
    __table_args__ = (
        CheckConstraint("source in ('foto', 'texto')", name="fuel_fillups_source_check"),
        CheckConstraint("abs(total - liters * price_per_liter) <= 0.05", name="fuel_fillups_total_matches_check"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    filled_on: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    liters: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    price_per_liter: Mapped[Decimal] = mapped_column(Numeric(8, 3), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    store_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("stores.id", ondelete="SET NULL"))
    station_name: Mapped[Optional[str]] = mapped_column(Text)
    fuel_type: Mapped[Optional[str]] = mapped_column(Text)
    odometer_km: Mapped[Optional[int]] = mapped_column(Integer)
    receipt_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        ForeignKey("receipts.id", ondelete="CASCADE"), unique=True
    )
    source: Mapped[str] = mapped_column(String(10), nullable=False)  # foto | texto
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    store: Mapped[Optional[Store]] = relationship()


class ProductEmbedding(TenantScoped, Base):
    """Vetor (embedding) do nome normalizado de um produto: a base da busca semântica do RAG."""

    __tablename__ = "product_embeddings"
    __table_args__ = (
        UniqueConstraint("household_id", "normalized_name",
                         name="product_embeddings_household_id_normalized_name_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    model: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

