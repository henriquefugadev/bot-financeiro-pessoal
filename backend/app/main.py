from fastapi import FastAPI, Request, HTTPException
from datetime import datetime, timezone
import httpx, os, json

from app.services.logger import get_logger
from app.services.database import upsert_store, create_receipt_with_items
from app.services.storage import download_telegram_file, upload_receipt_image
from app.services.compression import compress_image
from app.services.receipt_extractor import extract_receipt

app = FastAPI(title="Sistema Financeiro Pessoal - Backend")
logger = get_logger(__name__)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_SECRET_TOKEN = os.getenv("TELEGRAM_SECRET_TOKEN")

# Validation tolerance: R$0.05 (5 cents) to account for rounding
SUM_TOLERANCE = 0.05


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/cron/keep-alive")
def keep_alive():
    return {"status": "alive", "note": "ping anti-pausa"}


@app.post("/receipts")
def persist_receipt(data: dict):
    """
    Direct API endpoint for receiving receipt data (without Telegram).
    Used by dashboard or external integrations.
    """
    logger.info("Receiving receipt via API endpoint")

    store_name = data.get("store_name")
    cnpj = data.get("cnpj")
    purchased_at = data.get("purchased_at")
    total_amount = data.get("total_amount")
    items = data.get("items", [])

    try:
        # Parse date or use current time
        try:
            purchase_datetime = datetime.fromisoformat(purchased_at.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            logger.warning(f"Could not parse date '{purchased_at}', using current time")
            purchase_datetime = datetime.now(timezone.utc)

        # Upsert store
        store = upsert_store(cnpj=cnpj, name=store_name)
        logger.info(f"Store upserted: {store.id if store else 'None'}")

        # Create receipt and items in a single transaction
        receipt = create_receipt_with_items(
            store_id=store.id if store else None,
            purchased_at=purchase_datetime,
            total_amount=total_amount,
            extraction_confirmed=True,
            raw_extraction=json.dumps(data),
            image_path=None,
            items=items
        )

        logger.info(f"Receipt created: {receipt.id}")
        return {"status": "ok", "receipt_id": receipt.id}

    except Exception as e:
        logger.error(f"Error saving receipt: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/webhook/telegram")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str = None):
    """
    Webhook endpoint for Telegram bot.
    Receives updates from Telegram and processes receipt photos.
    """
    # Validate secret token
    if TELEGRAM_SECRET_TOKEN and x_telegram_bot_api_secret_token != TELEGRAM_SECRET_TOKEN:
        raise HTTPException(status_code=403, detail="Forbidden")

    try:
        body = await request.json()
    except Exception:
        logger.error("Failed to parse webhook payload")
        return {"status": "error", "message": "Invalid JSON"}

    # Extract message
    message = body.get("message", {})
    chat = message.get("chat", {})
    chat_id = chat.get("id")

    if not chat_id:
        return {"status": "ok"}

    # Handle /start command
    if message.get("text") == "/start":
        await send_telegram_message_async(
            chat_id,
            "Olá! Envie uma foto de nota fiscal para começar.\n\n"
            "Posso extrair automaticamente os itens e valores da sua compra."
        )
        return {"status": "ok"}

    # Handle photo messages (receipt processing)
    if "photo" in message:
        photo = message.get("photo", [])
        if not photo:
            return {"status": "ok"}

        file_id = photo[-1].get("file_id")  # Get highest resolution photo
        logger.info(f"Received photo from chat_id: {chat_id}, file_id: {file_id}")

        try:
            # Step 1: Download image from Telegram
            logger.info(f"Step 1: Downloading image from Telegram...")
            image_bytes = download_telegram_file(file_id, TELEGRAM_TOKEN)
            logger.info(f"Downloaded {len(image_bytes)} bytes from Telegram")

            # Step 2: Compress image
            logger.info(f"Step 2: Compressing image...")
            compressed_bytes = compress_image(image_bytes)
            logger.info(f"Compressed to {len(compressed_bytes)} bytes")

            # Step 3: Upload to Supabase Storage
            logger.info(f"Step 3: Uploading to storage...")
            image_url = upload_receipt_image(compressed_bytes, file_id)
            logger.info(f"Image uploaded: {image_url}")

            # Step 4: Extract receipt data with Gemini
            logger.info(f"Step 4: Extracting receipt data...")
            receipt_data = extract_receipt(compressed_bytes)
            logger.info(f"Extraction result: {json.dumps(receipt_data)}")

            if not receipt_data:
                await send_telegram_message_async(
                    chat_id,
                    "❌ Não foi possível extrair dados da nota fiscal. "
                    "Por favor, tente enviar uma foto mais clara."
                )
                return {"status": "error", "message": "Extraction failed"}

            # Validate extraction
            extraction_valid, validation_message = validate_extraction(receipt_data)

            if not extraction_valid:
                # Send validation failure message to user
                await send_telegram_message_async(chat_id, validation_message)
                return {"status": "ok", "message": "Validation failed - user notified"}

            # Extract data from extraction result
            store_name = receipt_data.get("store_name", "Loja desconhecida")
            cnpj = receipt_data.get("cnpj")
            purchased_at = receipt_data.get("purchase_date")
            total_amount = receipt_data.get("total_amount")
            items = receipt_data.get("items", [])

            # Parse date or use current time
            try:
                purchase_datetime = datetime.fromisoformat(purchased_at.replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                logger.warning(f"Could not parse date '{purchased_at}', using current time")
                purchase_datetime = datetime.now(timezone.utc)

            # Step 5: Upsert store
            logger.info(f"Step 5: Upserting store...")
            store = upsert_store(cnpj=cnpj, name=store_name)
            logger.info(f"Store upserted: {store.id if store else 'None'}")

            # Step 6: Create receipt and items in a single transaction
            logger.info(f"Step 6: Creating receipt and items...")
            receipt = create_receipt_with_items(
                store_id=store.id if store else None,
                purchased_at=purchase_datetime,
                total_amount=total_amount,
                extraction_confirmed=True,
                raw_extraction=json.dumps(receipt_data),
                image_path=image_url,
                items=items
            )
            logger.info(f"Receipt created: {receipt.id}")

            # Step 7: Send success message to Telegram
            success_text = (
                f"✅ *Nota salva com sucesso!*\n\n"
                f"🛒 {store_name}\n"
                f"💰 Total: R$ {total_amount:.2f}\n"
                f"📦 {len(items)} itens\n"
                f"🗓️ {purchased_at[:10] if purchased_at else 'Data não identificada'}"
            )
            await send_telegram_message_async(chat_id, success_text)
            logger.info(f"Success message sent to chat_id: {chat_id}")

            return {"status": "ok", "receipt_id": receipt.id}

        except (KeyError, json.JSONDecodeError) as e:
            logger.error(f"Failed to parse Gemini response: {e}")
            await send_telegram_message_async(
                chat_id,
                "❌ Erro ao processar a resposta da extração. Tente novamente."
            )
            return {"status": "error", "message": "Failed to parse extraction result"}
        except (ValueError, AttributeError) as e:
            logger.error(f"Invalid extraction data: {e}")
            await send_telegram_message_async(
                chat_id,
                "❌ Dados inválidos na extração. Tente enviar outra foto."
            )
            return {"status": "error", "message": "Invalid extraction data"}
        except Exception as e:
            logger.error(f"Error processing receipt: {str(e)}", exc_info=True)
            await send_telegram_message_async(
                chat_id,
                f"❌ Erro no processamento: {str(e)}"
            )
            return {"status": "error", "message": str(e)}

    return {"status": "ok"}


def validate_extraction(receipt_data: dict) -> tuple[bool, str]:
    """
    Validate that the extracted data is consistent.
    Returns (is_valid, message).
    """
    items = receipt_data.get("items", [])
    total_amount = receipt_data.get("total_amount", 0)

    if not items:
        return False, "❌ Nenhum item encontrado na nota fiscal. Tente enviar outra foto mais clara."

    # Sum item totals
    calculated_total = sum(item.get("total_price", 0) for item in items)

    # Check if total matches
    difference = abs(calculated_total - total_amount)

    if difference > SUM_TOLERANCE:
        items_list = "\n".join(
            f"- {item.get('product_name', 'Unknown')}: R$ {item.get('total_price', 0):.2f}"
            for item in items[:10]  # Show first 10 items
        )
        message = (
            f"⚠️ *Atenção - Soma não confere*\n\n"
            f"Total da nota: R$ {total_amount:.2f}\n"
            f"Soma dos itens: R$ {calculated_total:.2f}\n"
            f"Diferença: R$ {difference:.2f}\n\n"
            f"Itens extraídos:\n{items_list}"
            f"{'...' if len(items) > 10 else ''}"
        )
        return False, message

    return True, "Valid"


async def send_telegram_message_async(chat_id: int, text: str):
    """Send a message via Telegram Bot API using async HTTP client."""
    if not TELEGRAM_TOKEN:
        logger.warning("TELEGRAM_TOKEN not set, cannot send message")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                json={"chat_id": chat_id, "text": text},
                timeout=10.0
            )
            response.raise_for_status()
            logger.debug(f"Message sent to {chat_id}")
    except httpx.HTTPError as e:
        logger.error(f"Failed to send Telegram message: {e}")


def send_telegram_message(chat_id: int, text: str):
    """Send a message via Telegram Bot API (sync version for backwards compatibility)."""
    if not TELEGRAM_TOKEN:
        logger.warning("TELEGRAM_TOKEN not set, cannot send message")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        import requests as req
        response = req.post(url, json={"chat_id": chat_id, "text": text}, timeout=10)
        response.raise_for_status()
        logger.debug(f"Message sent to {chat_id}")
    except req.RequestException as e:
        logger.error(f"Failed to send Telegram message: {e}")
