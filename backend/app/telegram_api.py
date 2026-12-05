"""Cliente mínimo da Bot API do Telegram (HTTP puro, sem framework).

Todas as mensagens usam parse_mode=HTML — lembre de escapar textos vindos da
IA/usuário com `html.escape` antes de mandar.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

MAX_MESSAGE_LENGTH = 4096


class TelegramError(Exception):
    pass


def inline_keyboard(rows: list[list[tuple[str, str]]]) -> dict[str, Any]:
    """[[("texto", "callback_data"), ...], ...] -> reply_markup."""
    return {
        "inline_keyboard": [[{"text": text, "callback_data": data} for text, data in row] for row in rows]
    }


class TelegramAPI:
    def __init__(self, token: str, client: Optional[httpx.Client] = None) -> None:
        self.token = token
        self.client = client or httpx.Client(timeout=20.0)

    @property
    def _base(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    def call(self, method: str, **params: Any) -> Any:
        if not self.token:
            raise TelegramError("TELEGRAM_TOKEN não configurado")
        payload = {k: v for k, v in params.items() if v is not None}
        try:
            resp = self.client.post(f"{self._base}/{method}", json=payload)
        except httpx.HTTPError as exc:
            raise TelegramError(f"{method}: falha de rede ({type(exc).__name__})") from exc
        try:
            data = resp.json()
        except ValueError as exc:
            raise TelegramError(f"{method}: resposta inválida HTTP {resp.status_code}") from exc
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description', 'erro desconhecido')}")
        return data.get("result")

    # ---- mensagens -------------------------------------------------------
    def send_message(
        self,
        chat_id: int,
        text: str,
        reply_markup: Optional[dict] = None,
        reply_to_message_id: Optional[int] = None,
    ) -> dict:
        return self.call(
            "sendMessage",
            chat_id=chat_id,
            text=text[:MAX_MESSAGE_LENGTH],
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=reply_markup,
            reply_parameters={"message_id": reply_to_message_id, "allow_sending_without_reply": True}
            if reply_to_message_id
            else None,
        )

    def edit_message_text(
        self, chat_id: int, message_id: int, text: str, reply_markup: Optional[dict] = None
    ) -> None:
        try:
            self.call(
                "editMessageText",
                chat_id=chat_id,
                message_id=message_id,
                text=text[:MAX_MESSAGE_LENGTH],
                parse_mode="HTML",
                disable_web_page_preview=True,
                reply_markup=reply_markup,
            )
        except TelegramError as exc:
            if "message is not modified" not in str(exc):
                raise

    def edit_message_reply_markup(self, chat_id: int, message_id: int, reply_markup: Optional[dict] = None) -> None:
        """Troca (ou remove, com None) os botões sem mexer no texto."""
        try:
            self.call(
                "editMessageReplyMarkup",
                chat_id=chat_id,
                message_id=message_id,
                reply_markup=reply_markup or {"inline_keyboard": []},
            )
        except TelegramError as exc:
            if "message is not modified" not in str(exc):
                raise

    def answer_callback_query(self, callback_query_id: str, text: Optional[str] = None) -> None:
        try:
            self.call("answerCallbackQuery", callback_query_id=callback_query_id, text=text)
        except TelegramError as exc:  # query expirada não é motivo pra quebrar o fluxo
            logger.warning("answerCallbackQuery falhou: %s", exc)

    def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        try:
            self.call("sendChatAction", chat_id=chat_id, action=action)
        except TelegramError as exc:
            logger.debug("sendChatAction falhou: %s", exc)

    # ---- arquivos --------------------------------------------------------
    def download_file(self, file_id: str) -> bytes:
        info = self.call("getFile", file_id=file_id)
        file_path = info.get("file_path")
        if not file_path:
            raise TelegramError("getFile: arquivo sem file_path (maior que 20 MB?)")
        url = f"https://api.telegram.org/file/bot{self.token}/{file_path}"
        try:
            resp = self.client.get(url)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise TelegramError(f"download do arquivo falhou ({type(exc).__name__})") from exc
        return resp.content

    # ---- webhook ---------------------------------------------------------
    def set_webhook(self, url: str, secret_token: str, drop_pending_updates: bool = False) -> Any:
        return self.call(
            "setWebhook",
            url=url,
            secret_token=secret_token or None,
            allowed_updates=["message", "callback_query"],
            drop_pending_updates=drop_pending_updates,
            max_connections=5,
        )

    def get_webhook_info(self) -> dict:
        return self.call("getWebhookInfo")

    def set_my_commands(self, commands: list[tuple[str, str]]) -> Any:
        return self.call(
            "setMyCommands", commands=[{"command": c, "description": d} for c, d in commands]
        )
