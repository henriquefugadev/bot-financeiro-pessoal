# backend/app/services/storage.py
import os, requests
from app.services.logger import get_logger

logger = get_logger("storage")

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")

def download_telegram_file(file_id: str, token: str = None) -> bytes:
    """Download file from Telegram servers using file_id."""
    token = token or TELEGRAM_TOKEN
    url = f"https://api.telegram.org/bot{token}/getFile?file_id={file_id}"
    resp = requests.get(url, timeout=15)
    resp.raise_for_status()

    file_path = resp.json()["result"]["file_path"]
    download_url = f"https://api.telegram.org/bot{token}/file/bot{token}/{file_path}"

    logger.info(f"Baixando arquivo do Telegram: {file_id}")
    file_resp = requests.get(download_url, timeout=30)
    file_resp.raise_for_status()

    return file_resp.content

def upload_receipt_image(file_bytes: bytes, filename: str) -> str:
    """Upload compressed image to Supabase Storage."""
    import hashlib
    file_hash = hashlib.md5(file_bytes).hexdigest()[:8]
    storage_path = f"receipts/{file_hash}_{filename}"

    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "image/jpeg",
        "x-upsert": "true"
    }

    url = f"{SUPABASE_URL}/storage/v1/object/{storage_path}"
    logger.info(f"Fazendo upload para Supabase Storage: {storage_path}")

    resp = requests.post(url, headers=headers, data=file_bytes, timeout=30)
    resp.raise_for_status()

    public_url = f"{SUPABASE_URL}/storage/v1/object/public/{storage_path}"
    logger.info(f"Upload concluído: {public_url}")

    return public_url
