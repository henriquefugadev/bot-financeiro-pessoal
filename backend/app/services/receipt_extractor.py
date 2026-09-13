"""Service de extração de nota fiscal via Gemini Flash (Etapa 1.3)"""
import os, requests, json

from app.services.logger import get_logger

logger = get_logger(__name__)

GEMINI_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent"

def extract_receipt(image_url: str) -> dict:
    """
    Recebe URL da imagem (no Supabase Storage) e retorna JSON extraído:
    {store_name, cnpj, purchased_at, items:[{name,qty,unit_price,total_price}], total_amount}
    """
    if not GEMINI_KEY:
        raise ValueError("GEMINI_API_KEY not set")

    headers = {"Content-Type": "application/json", "x-goog-api-key": GEMINI_KEY}
    payload = {
        "contents": [{
            "parts": [
                {"text": "Extraia os dados da nota fiscal em JSON estruturado: nome do mercado, CNPJ (se legível), data da compra, lista de itens (nome, quantidade, preço unitário, preço total) e valor total. Responda APENAS em JSON."},
                {"fileData": {"mimeType": "image/jpeg", "fileUri": image_url}}
            ]
        }],
        "generationConfig": {"response_mime_type": "application/json"}
    }

    logger.info(f"Calling Gemini API for receipt extraction: {image_url}")

    try:
        resp = requests.post(f"{GEMINI_URL}?key={GEMINI_KEY}", json=payload, timeout=30)
        resp.raise_for_status()
        logger.info(f"Gemini API response status: {resp.status_code}")
    except requests.RequestException as e:
        logger.error(f"Gemini API request failed: {e}")
        raise

    result = resp.json()
    logger.debug(f"Gemini raw response: {str(result)[:500]}")

    # Validate response structure
    if "candidates" not in result:
        logger.error(f"Invalid Gemini response - no candidates: {result}")
        raise ValueError("Invalid Gemini response structure")

    return result
