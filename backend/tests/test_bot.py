"""Fluxo completo do bot com Telegram, Gemini e Storage falsos e banco de teste."""
from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from PIL import Image

from app.bot import BotService
from app.config import get_settings
from app.db import session_scope
from app import messages
from app.models import (
    FAMILY_HOUSEHOLD_ID, FuelFillup, HouseholdMember, InvImport, InvSuggestion, PendingReceipt, Receipt,
)
from app.schemas import ReceiptExtraction
from app.services.extractor import ExtractionError, ExtractionResult
from app.services.storage import StorageError

CHAT = 111
SEPT_3 = int(datetime(2026, 9, 3, 12, 0, tzinfo=timezone.utc).timestamp())


def jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (2400, 3200), "white").save(buf, format="JPEG")
    return buf.getvalue()


class FakeTelegram:
    def __init__(self):
        self.sent: list[dict] = []
        self.edits: list[dict] = []
        self.answers: list[tuple] = []
        self.markup_cleared = False
        self._next_id = 1000

    def send_message(self, chat_id, text, reply_markup=None, reply_to_message_id=None):
        self._next_id += 1
        self.sent.append({"chat_id": chat_id, "text": text, "markup": reply_markup})
        return {"message_id": self._next_id}

    def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "markup": reply_markup})

    def edit_message_reply_markup(self, chat_id, message_id, reply_markup=None):
        self.markup_cleared = reply_markup is None

    def answer_callback_query(self, callback_query_id, text=None):
        self.answers.append((callback_query_id, text))

    def send_chat_action(self, chat_id, action="typing"):
        pass

    def download_file(self, file_id):
        return jpeg_bytes()

    @property
    def last_text(self) -> str:
        return (self.edits or self.sent)[-1]["text"]


class FakeExtractor:
    def __init__(self, data=None, error=None):
        self.data, self.error, self.calls = data, error, 0

    def extract(self, content, mime="image/jpeg"):
        self.calls += 1
        if self.error:
            raise self.error
        return ExtractionResult(ReceiptExtraction.model_validate(self.data), self.data, "modelo-a")


class FakeStorage:
    configured = True

    def __init__(self, fail=False):
        self.fail, self.paths = fail, []

    def upload(self, data, path, content_type="image/jpeg"):
        if self.fail:
            raise StorageError("bucket não existe")
        self.paths.append(path)
        return path


def link_chat(system_sessions, household_id, chat_id=CHAT):
    """Vincula o chat do Telegram a um membro da casa (como o site fará)."""
    with session_scope(system_sessions) as s:
        s.add(HouseholdMember(household_id=household_id, user_id=uuid.uuid4(),
                              email=f"chat{chat_id}@ex.com", role="owner", telegram_chat_id=chat_id))


@pytest.fixture
def unlinked_bot(clean_db):
    """Bot como em produção: recebe a fábrica comum, a casa sai do chat."""
    def factory(data=None, error=None, storage=None):
        tg = FakeTelegram()
        bot = BotService(
            settings=get_settings(),
            telegram=tg,
            extractor=FakeExtractor(data, error),
            storage=storage or FakeStorage(),
            session_factory=clean_db,
        )
        return bot, tg

    return factory


@pytest.fixture
def make_bot(unlinked_bot, sessions, system_sessions, household_a):
    link_chat(system_sessions, household_a)
    return unlinked_bot


_update_seq = iter(range(1, 10_000))


def photo_update(chat_id=CHAT):
    return {
        "update_id": next(_update_seq),
        "message": {
            "message_id": 7,
            "date": SEPT_3,
            "chat": {"id": chat_id},
            "photo": [{"file_id": "small"}, {"file_id": "big"}],
        },
    }


def text_update(text, chat_id=CHAT):
    return {"update_id": next(_update_seq), "message": {"message_id": 8, "chat": {"id": chat_id}, "text": text}}


def callback_update(data, message_id=1001):
    return {
        "update_id": next(_update_seq),
        "callback_query": {
            "id": "cb1",
            "data": data,
            "message": {"message_id": message_id, "chat": {"id": CHAT}},
        },
    }


def count(sessions, model):
    with session_scope(sessions) as s:
        return s.query(model).count()


def test_receipt_with_matching_sum_is_saved(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1)
    bot.handle_update(photo_update())

    assert "Nota salva" in tg.last_text
    assert "R$ 125,26" in tg.last_text
    with session_scope(sessions) as s:
        receipt = s.query(Receipt).one()
        assert receipt.confirmation_mode == "auto"
        assert receipt.image_path.startswith(f"{FAMILY_HOUSEHOLD_ID}/2026/09/")
        assert len(receipt.items) == 16


def test_mismatch_asks_confirmation_then_saves_with_total(make_bot, sessions, nota2):
    nota2["items"].pop()  # faltou um item: soma 51,46 x total 64,45
    bot, tg = make_bot(nota2)
    bot.handle_update(photo_update())

    assert "A soma não bateu" in tg.last_text
    keyboard = tg.edits[-1]["markup"]["inline_keyboard"]
    callbacks = [row[0]["callback_data"] for row in keyboard]
    assert [c.split(":")[2] for c in callbacks] == ["total", "sum", "discard"]
    assert all(len(c.encode()) <= 64 for c in callbacks)  # limite do Telegram
    assert count(sessions, Receipt) == 0
    assert count(sessions, PendingReceipt) == 1

    bot.handle_update(callback_update(callbacks[0]))
    assert "Nota salva" in tg.last_text
    with session_scope(sessions) as s:
        receipt = s.query(Receipt).one()
        assert receipt.total_amount == Decimal("64.45")
        assert receipt.confirmation_mode == "user_total"
        assert s.query(PendingReceipt).one().status == "saved"

    # clicar de novo não salva duas vezes
    bot.handle_update(callback_update(callbacks[1]))
    assert count(sessions, Receipt) == 1
    assert tg.answers[-1][1] == "Essa nota já foi resolvida."


def test_mismatch_save_with_items_sum(make_bot, sessions, nota2):
    nota2["items"].pop()
    bot, tg = make_bot(nota2)
    bot.handle_update(photo_update())
    sum_button = tg.edits[-1]["markup"]["inline_keyboard"][1][0]["callback_data"]
    bot.handle_update(callback_update(sum_button))
    with session_scope(sessions) as s:
        receipt = s.query(Receipt).one()
        assert receipt.total_amount == Decimal("51.46")
        assert receipt.confirmation_mode == "user_sum"


def test_mismatch_discard(make_bot, sessions, nota2):
    nota2["items"].pop()
    bot, tg = make_bot(nota2)
    bot.handle_update(photo_update())
    discard = tg.edits[-1]["markup"]["inline_keyboard"][2][0]["callback_data"]
    bot.handle_update(callback_update(discard))
    assert "descartada" in tg.last_text
    assert count(sessions, Receipt) == 0


def test_same_receipt_twice_is_not_duplicated(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1)
    bot.handle_update(photo_update())
    bot.handle_update(photo_update())
    assert "já está salva" in tg.last_text
    assert count(sessions, Receipt) == 1


def test_telegram_retry_with_same_update_id_is_ignored(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1)
    update = photo_update()
    bot.handle_update(update)
    bot.handle_update(update)
    assert bot.extractor.calls == 1
    assert count(sessions, Receipt) == 1


def test_unauthorized_chat_gets_its_id_and_nothing_runs(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1)
    bot.handle_update(photo_update(chat_id=999))
    assert "999" in tg.sent[-1]["text"] and "privado" in tg.sent[-1]["text"]
    assert bot.extractor.calls == 0
    assert count(sessions, Receipt) == 0


def test_extraction_error_is_shown(make_bot, sessions):
    bot, tg = make_bot(error=ExtractionError("cota gratuita do Gemini esgotada"))
    bot.handle_update(photo_update())
    assert "cota gratuita" in tg.last_text
    assert count(sessions, Receipt) == 0


def test_no_items_found(make_bot, sessions, nota2):
    nota2["items"] = []
    bot, tg = make_bot(nota2)
    bot.handle_update(photo_update())
    assert "Não encontrei itens" in tg.last_text


def test_storage_failure_still_saves_data(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1, storage=FakeStorage(fail=True))
    bot.handle_update(photo_update())
    assert "Nota salva" in tg.last_text
    with session_scope(sessions) as s:
        assert s.query(Receipt).one().image_path is None


def test_absurd_date_falls_back_to_message_date(make_bot, sessions, nota1):
    nota1["purchased_at"] = "2062-09-01T20:09:47"  # ano lido errado
    bot, tg = make_bot(nota1)
    bot.handle_update(photo_update())
    with session_scope(sessions) as s:
        assert s.query(Receipt).one().purchased_at.year == 2026
    assert "parece errada" in tg.last_text


def test_commands(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1)
    bot.handle_update(text_update("/start"))
    assert "Mande uma foto" in tg.sent[-1]["text"]
    bot.handle_update(text_update("/ultimas"))
    assert "Nenhuma nota" in tg.sent[-1]["text"]
    bot.handle_update(photo_update())
    bot.handle_update(text_update("/ultimas"))
    assert "EXEMPLO" in tg.sent[-1]["text"]
    bot.handle_update(text_update("quanto gastei?"))
    assert tg.sent[-1]["text"] == messages.ASSISTANT_OFF  # sem assistente configurado


def test_month_command(make_bot, sessions, nota1):
    bot, tg = make_bot(nota1)
    bot.now = lambda: datetime(2026, 9, 20, 12, tzinfo=timezone.utc)
    bot.handle_update(photo_update())
    bot.handle_update(text_update("/mes"))
    assert "01/09/2026 a 30/09/2026" in tg.sent[-1]["text"]
    assert "R$ 125,26" in tg.sent[-1]["text"]


# ------------------------------------------------------------ casa do chat
def test_receipt_from_linked_chat_goes_to_its_household(unlinked_bot, system_sessions, household_a, household_b, nota1):
    link_chat(system_sessions, household_a)
    bot, tg = unlinked_bot(nota1)
    bot.handle_update(photo_update())
    assert "Nota salva" in tg.last_text
    with session_scope(system_sessions) as s:
        receipt = s.query(Receipt).one()
        assert receipt.household_id == household_a
        assert receipt.image_path.startswith(f"{household_a}/")


def test_receipt_goes_to_the_other_household_when_chat_is_linked_there(
    unlinked_bot, system_sessions, household_a, household_b, nota1
):
    link_chat(system_sessions, household_b)
    bot, tg = unlinked_bot(nota1)
    bot.handle_update(photo_update())
    with session_scope(system_sessions) as s:
        assert s.query(Receipt).one().household_id == household_b


def _assert_nothing_written(system_sessions):
    with session_scope(system_sessions) as s:
        for model in (Receipt, PendingReceipt, FuelFillup, InvSuggestion, InvImport):
            assert s.query(model).count() == 0, model.__name__


def test_chat_without_household_gets_message_and_saves_nothing(unlinked_bot, system_sessions, household_a, nota1):
    bot, tg = unlinked_bot(nota1)
    bot.handle_update(photo_update())
    assert tg.sent[-1]["text"] == messages.CHAT_SEM_CASA
    assert bot.extractor.calls == 0
    _assert_nothing_written(system_sessions)


@pytest.mark.parametrize(
    "update",
    [
        pytest.param(lambda: text_update("abasteci 40L a 6,19"), id="abasteci"),
        pytest.param(lambda: text_update("/semana"), id="semana"),
        pytest.param(lambda: text_update("/combustivel"), id="combustivel"),
        pytest.param(lambda: text_update("/ultimas"), id="ultimas"),
        pytest.param(lambda: text_update("/mes"), id="mes"),
        pytest.param(lambda: text_update("/aporte 1500"), id="aporte"),
        pytest.param(lambda: text_update("/carteira"), id="carteira"),
        pytest.param(lambda: text_update("/metas"), id="metas"),
        pytest.param(lambda: text_update("/pos BTC 0,1"), id="pos"),
        pytest.param(lambda: text_update("oi"), id="texto"),
        pytest.param(lambda: {"update_id": next(_update_seq), "message": {
            "message_id": 9, "chat": {"id": CHAT},
            "document": {"file_id": "f1", "mime_type": "application/pdf", "file_name": "nota.pdf"}}}, id="pdf"),
        pytest.param(lambda: {"update_id": next(_update_seq), "message": {
            "message_id": 9, "chat": {"id": CHAT},
            "document": {"file_id": "f1", "mime_type": "application/vnd.openxmlformats-officedocument."
                         "spreadsheetml.sheet", "file_name": "posicao.xlsx"}}}, id="planilha"),
    ],
)
def test_every_message_from_chat_without_household_is_refused(unlinked_bot, system_sessions, household_a, nota1, update):
    bot, tg = unlinked_bot(nota1)
    bot.handle_update(update())
    assert tg.sent[-1]["text"] == messages.CHAT_SEM_CASA
    assert len(tg.sent) == 1 and not tg.edits
    assert bot.extractor.calls == 0
    _assert_nothing_written(system_sessions)


@pytest.mark.parametrize(
    "data",
    [f"rc:{uuid.uuid4()}:total", f"rc:{uuid.uuid4()}:discard", f"cf:undo:{uuid.uuid4()}",
     f"iv:imp:{uuid.uuid4()}:ok", f"iv:sug:{uuid.uuid4()}:ok"],
)
def test_buttons_from_chat_without_household_are_refused(unlinked_bot, system_sessions, household_a, data):
    bot, tg = unlinked_bot()
    bot.handle_update(callback_update(data))
    assert tg.sent[-1]["text"] == messages.CHAT_SEM_CASA
    assert not tg.edits
    assert tg.answers == [("cb1", None)]
    _assert_nothing_written(system_sessions)


def test_id_command_works_without_household(unlinked_bot, system_sessions, household_a):
    """O /id é como o titular descobre o número pra vincular o chat: não grava nada."""
    bot, tg = unlinked_bot()
    bot.handle_update(text_update("/id"))
    assert str(CHAT) in tg.sent[-1]["text"]
    _assert_nothing_written(system_sessions)


def test_retry_of_refused_update_is_still_deduplicated(unlinked_bot, system_sessions, household_a, nota1):
    bot, tg = unlinked_bot(nota1)
    update = photo_update()
    bot.handle_update(update)
    bot.handle_update(update)
    assert len(tg.sent) == 1
