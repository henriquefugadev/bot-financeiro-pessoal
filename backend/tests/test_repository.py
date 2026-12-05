from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app import repository
from app.db import session_scope
from app.models import Store
from app.schemas import ReceiptExtraction

TZ = ZoneInfo("America/Sao_Paulo")


def _save(session, extraction, when=None, mode="auto"):
    return repository.save_receipt(
        session,
        extraction,
        purchased_at=when or extraction.purchased_at.replace(tzinfo=TZ),
        items_sum=sum(i.total_price for i in extraction.items),
        total_amount=extraction.total_amount,
        confirmation_mode=mode,
        image_path="2026/09/x.jpg",
        chat_id=111,
        model="modelo-a",
        raw={"ok": True},
    )


def test_store_name_matching():
    norm = repository.normalize_store_name
    assert repository.store_names_match(norm("Supermercado Extra"), norm("EXTRA LTDA"))
    assert repository.store_names_match(norm("SUPERMERCADO EXEMPLO"), norm("Exemplo"))
    assert not repository.store_names_match(norm("Bretas Supermercados"), norm("Exemplo Atacado"))
    assert not repository.store_names_match(norm("Supermercado BH"), norm("Supermercado Bahamas"))


def test_save_receipt_and_items(sessions, extraction1):
    with session_scope(sessions) as s:
        receipt = _save(s, extraction1)
        receipt_id = receipt.id
    with session_scope(sessions) as s:
        loaded = repository.recent_receipts(s)[0]
        assert loaded.id == receipt_id
        assert loaded.total_amount == Decimal("125.26")
        assert len(loaded.items) == 16
        assert loaded.items[1].quantity == Decimal("1.156")
        assert loaded.items[1].normalized_name == "AC SUI LOMBO KG"
        assert loaded.store.cnpj == "11222333000181"


def test_same_store_reused_by_cnpj(sessions, extraction1, nota2):
    with session_scope(sessions) as s:
        _save(s, extraction1)
        _save(s, ReceiptExtraction.model_validate(nota2))
    with session_scope(sessions) as s:
        assert s.query(Store).count() == 1


def test_store_without_cnpj_matched_by_name(sessions, nota2):
    nota2["cnpj"] = None
    nota2["access_key"] = None
    nota2["store_name"] = "Supermercado Extra"
    with session_scope(sessions) as s:
        _save(s, ReceiptExtraction.model_validate(nota2))
    nota2["store_name"] = "EXTRA LTDA"
    nota2["purchased_at"] = "2026-09-10T10:00:00"
    with session_scope(sessions) as s:
        _save(s, ReceiptExtraction.model_validate(nota2))
        assert s.query(Store).count() == 1


def test_duplicate_detection(sessions, extraction1, nota2):
    when = extraction1.purchased_at.replace(tzinfo=TZ)
    with session_scope(sessions) as s:
        _save(s, extraction1)
    with session_scope(sessions) as s:
        assert repository.find_duplicate(s, extraction1, when) is not None
        # sem chave de acesso: mesmo total no mesmo minuto
        nota2["access_key"] = None
        other = ReceiptExtraction.model_validate(nota2)
        assert repository.find_duplicate(s, other, when) is None
        other.total_amount = Decimal("125.26")
        assert repository.find_duplicate(s, other, when + timedelta(seconds=30)) is not None


def test_mark_update_processed(sessions):
    with session_scope(sessions) as s:
        assert repository.mark_update_processed(s, 42) is True
        assert repository.mark_update_processed(s, 42) is False
        assert repository.mark_update_processed(s, 43) is True


def test_month_summary(sessions, extraction1, nota2):
    with session_scope(sessions) as s:
        _save(s, extraction1)
        _save(s, ReceiptExtraction.model_validate(nota2))
    with session_scope(sessions) as s:
        sept = repository.month_summary(s, 2026, 9, "America/Sao_Paulo")
        assert sept.count == 2
        assert sept.total == Decimal("189.71")
        assert sept.top_stores[0][1] == Decimal("189.71")
        assert repository.month_summary(s, 2026, 10, "America/Sao_Paulo").count == 0


def test_purge_old_updates(sessions):
    with session_scope(sessions) as s:
        repository.mark_update_processed(s, 1)
    with session_scope(sessions) as s:
        old = s.get(repository.ProcessedUpdate, 1)
        old.created_at = datetime.now(timezone.utc) - timedelta(days=10)
    with session_scope(sessions) as s:
        assert repository.purge_old_updates(s) == 1
