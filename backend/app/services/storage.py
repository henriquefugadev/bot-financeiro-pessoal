"""Supabase Storage (bucket privado) para as fotos das notas.

Guardamos no banco só o caminho dentro do bucket (ex.: 2026/09/<uuid>.jpg).
Para exibir a foto, gere uma URL assinada temporária com `signed_url()`.
"""
from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)


class StorageError(Exception):
    pass


class ReceiptStorage:
    def __init__(
        self,
        supabase_url: str,
        service_key: str,
        bucket: str = "receipts",
        client: Optional[httpx.Client] = None,
    ) -> None:
        self.base = supabase_url.rstrip("/")
        self.key = service_key
        self.bucket = bucket
        self.client = client or httpx.Client(timeout=30.0)

    @property
    def configured(self) -> bool:
        return bool(self.base and self.key)

    def _headers(self) -> dict[str, str]:
        return {"apikey": self.key, "Authorization": f"Bearer {self.key}"}

    def upload(self, data: bytes, path: str, content_type: str = "image/jpeg") -> str:
        if not self.configured:
            raise StorageError("SUPABASE_URL/SUPABASE_SERVICE_KEY não configurados")
        url = f"{self.base}/storage/v1/object/{self.bucket}/{quote(path)}"
        headers = {**self._headers(), "Content-Type": content_type, "x-upsert": "true"}
        try:
            resp = self.client.post(url, content=data, headers=headers)
        except httpx.HTTPError as exc:
            raise StorageError(f"falha de rede no upload: {exc}") from exc
        if resp.status_code >= 300:
            raise StorageError(f"upload recusado: HTTP {resp.status_code} {resp.text[:300]}")
        logger.info("Imagem salva no Storage: %s/%s (%d KB)", self.bucket, path, len(data) // 1024)
        return path

    def delete(self, path: str) -> None:
        if not self.configured:
            raise StorageError("SUPABASE_URL/SUPABASE_SERVICE_KEY não configurados")
        url = f"{self.base}/storage/v1/object/{self.bucket}/{quote(path)}"
        try:
            resp = self.client.delete(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise StorageError(f"falha de rede ao apagar: {exc}") from exc
        if resp.status_code >= 300 and resp.status_code != 404:  # 404: já não estava lá
            raise StorageError(f"exclusão recusada: HTTP {resp.status_code} {resp.text[:300]}")
        logger.info("Imagem apagada do Storage: %s/%s", self.bucket, path)

    def signed_url(self, path: str, expires_in: int = 3600) -> str:
        url = f"{self.base}/storage/v1/object/sign/{self.bucket}/{quote(path)}"
        resp = self.client.post(url, json={"expiresIn": expires_in}, headers=self._headers())
        if resp.status_code >= 300:
            raise StorageError(f"não foi possível assinar URL: HTTP {resp.status_code}")
        signed = resp.json().get("signedURL") or resp.json().get("signedUrl")
        return f"{self.base}/storage/v1{signed}"
