"""Cliente HTTP do GoHighLevel (LeadConnector).

Endpoints e schemas confirmados via auditoria real da API
contra a sub-account Rafael Veículos (location dizaHgJgePGD6QT8yHHj).
"""
from __future__ import annotations

from typing import Any

import httpx
from loguru import logger
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import get_settings


class GHLClientError(RuntimeError):
    def __init__(self, status: int, payload: Any, endpoint: str):
        self.status = status
        self.payload = payload
        self.endpoint = endpoint
        super().__init__(f"GHL {status} on {endpoint}: {payload}")


class GHLClient:
    def __init__(self) -> None:
        s = get_settings()
        self.base_url = s.GHL_BASE_URL.rstrip("/")
        self.token = s.PIT_TOKEN
        self.version = s.GHL_API_VERSION
        self.location_id = s.LOCATION_ID
        self.default_type = s.DEFAULT_MESSAGE_TYPE
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "GHLClient":
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=httpx.Timeout(15.0, connect=5.0),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Version": self.version,
                "Accept": "application/json",
            },
        )
        return self

    async def __aexit__(self, *_exc) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    @property
    def http(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("GHLClient must be used inside async context manager")
        return self._client

    @retry(
        reraise=True,
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=4.0),
        retry=retry_if_exception_type(httpx.TransportError),
    )
    async def _request(self, method: str, url: str, **kwargs) -> Any:
        resp = await self.http.request(method, url, **kwargs)
        if resp.status_code >= 400:
            try:
                payload = resp.json()
            except Exception:
                payload = resp.text
            raise GHLClientError(resp.status_code, payload, url)
        if resp.content:
            return resp.json()
        return None

    # -------- Attachments upload (CRÍTICO p/ WhatsApp Gateway custom) --------

    async def upload_attachment_urls(
        self,
        *,
        conversation_id: str,
        external_urls: list[str],
    ) -> list[str]:
        """Faz upload prévio de URLs externas → retorna URLs internas do ZOI/GHL.

        O WhatsApp Gateway custom da Rafael Veículos NÃO entrega attachments
        com URLs externas (autocerto.com etc) — só aceita URLs hospedadas
        internamente (api.zoitech.com.br/conversations-assets/...).

        Usa POST /conversations/messages/upload (multipart/form-data) que
        baixa cada URL externa e devolve a URL interna correspondente.
        """
        if not external_urls:
            return []

        # multipart fields: locationId, conversationId, attachmentUrls[]
        data: list[tuple[str, tuple[None, str]]] = [
            ("locationId", (None, self.location_id)),
            ("conversationId", (None, conversation_id)),
        ]
        for u in external_urls:
            data.append(("attachmentUrls[]", (None, u)))

        try:
            resp = await self.http.post(
                "/conversations/messages/upload",
                files=data,
            )
            if resp.status_code >= 400:
                logger.error(
                    f"[ghl] upload_attachment_urls falhou status={resp.status_code} "
                    f"body={resp.text[:300]}"
                )
                return []
            payload = resp.json()
        except Exception as e:
            logger.error(f"[ghl] upload_attachment_urls erro: {e}")
            return []

        # Resposta: {"uploadedFiles": {"filename1": "internal_url1", "filename2": ...}}
        uploaded = payload.get("uploadedFiles") or {}
        if not isinstance(uploaded, dict):
            return []
        internal_urls = [v for v in uploaded.values() if isinstance(v, str) and v.startswith("http")]
        logger.info(
            f"[ghl] upload_attachment_urls OK: {len(external_urls)} externas → "
            f"{len(internal_urls)} internas"
        )
        return internal_urls

    # -------- Conversations / Messages --------

    async def search_conversations(self, contact_id: str) -> list[dict]:
        data = await self._request(
            "GET",
            "/conversations/search",
            params={"locationId": self.location_id, "contactId": contact_id},
        )
        return data.get("conversations", [])

    async def get_messages(self, conversation_id: str, limit: int = 50) -> list[dict]:
        data = await self._request(
            "GET",
            f"/conversations/{conversation_id}/messages",
            params={"limit": limit},
        )
        # Schema confirmado: {"messages": {"messages": [...]}}
        return data.get("messages", {}).get("messages", [])

    async def send_message(
        self,
        *,
        contact_id: str,
        message: str,
        type_: str | None = None,
        attachments: list[str] | None = None,
    ) -> dict:
        """Envia mensagem. type=SMS é roteado pelo provider custom WhatsApp Gateway.

        attachments: lista de URLs públicas (até 5). GHL faz o download e
        encaminha como mídia no canal (WhatsApp Gateway = WhatsApp).
        """
        payload: dict = {
            "type": type_ or self.default_type,
            "contactId": contact_id,
            "message": message,
        }
        if attachments:
            payload["attachments"] = attachments[:5]
        logger.info(
            f"GHL send_message contact={contact_id} type={payload['type']} "
            f"len={len(message)} attachments={len(attachments or [])}"
        )
        return await self._request("POST", "/conversations/messages", json=payload)

    # -------- Contacts --------

    async def get_contact(self, contact_id: str) -> dict:
        data = await self._request("GET", f"/contacts/{contact_id}")
        return data.get("contact", data)

    async def add_tags(self, contact_id: str, tags: list[str]) -> dict:
        return await self._request(
            "POST", f"/contacts/{contact_id}/tags", json={"tags": tags}
        )

    async def remove_tags(self, contact_id: str, tags: list[str]) -> dict:
        """Remove tags do contato via DELETE /contacts/{id}/tags."""
        if not tags:
            return {}
        return await self._request(
            "DELETE", f"/contacts/{contact_id}/tags", json={"tags": tags}
        )

    async def create_note(self, contact_id: str, body: str) -> dict:
        return await self._request(
            "POST", f"/contacts/{contact_id}/notes", json={"body": body}
        )

    # -------- Custom Values --------

    async def get_custom_value(self, cv_id: str) -> dict:
        data = await self._request(
            "GET", f"/locations/{self.location_id}/customValues/{cv_id}"
        )
        return data.get("customValue", data)

    # -------- Opportunities --------

    async def search_opportunities(
        self, *, contact_id: str | None = None, pipeline_id: str | None = None
    ) -> list[dict]:
        params: dict[str, str] = {"location_id": self.location_id}
        if contact_id:
            params["contact_id"] = contact_id
        if pipeline_id:
            params["pipeline_id"] = pipeline_id
        data = await self._request("GET", "/opportunities/search", params=params)
        return data.get("opportunities", [])

    async def upsert_opportunity(self, payload: dict) -> dict:
        return await self._request("POST", "/opportunities/upsert", json=payload)

    async def update_opportunity(self, opp_id: str, payload: dict) -> dict:
        return await self._request("PUT", f"/opportunities/{opp_id}", json=payload)

    # -------- Tags catalog --------

    async def list_location_tags(self) -> list[dict]:
        data = await self._request("GET", f"/locations/{self.location_id}/tags")
        return data.get("tags", [])

    async def create_location_tag(self, name: str) -> dict:
        return await self._request(
            "POST", f"/locations/{self.location_id}/tags", json={"name": name}
        )

    # -------- Calendars --------

    async def get_free_slots(
        self,
        calendar_id: str,
        *,
        start_date_ms: int,
        end_date_ms: int,
        timezone: str | None = None,
    ) -> dict:
        """Retorna slots livres do calendário. start/end em ms epoch."""
        params: dict[str, str | int] = {
            "startDate": start_date_ms,
            "endDate": end_date_ms,
        }
        if timezone:
            params["timezone"] = timezone
        return await self._request(
            "GET",
            f"/calendars/{calendar_id}/free-slots",
            params=params,
            headers={"Version": "2021-04-15"},
        )

    async def create_appointment(
        self,
        *,
        calendar_id: str,
        contact_id: str,
        start_time_iso: str,
        end_time_iso: str,
        title: str,
        location_text: str | None = None,
        assigned_user_id: str | None = None,
    ) -> dict:
        payload: dict = {
            "calendarId": calendar_id,
            "locationId": self.location_id,
            "contactId": contact_id,
            "startTime": start_time_iso,
            "endTime": end_time_iso,
            "title": title,
            "appointmentStatus": "confirmed",
        }
        if location_text:
            payload["address"] = location_text
        if assigned_user_id:
            payload["assignedUserId"] = assigned_user_id
        return await self._request(
            "POST",
            "/calendars/events/appointments",
            json=payload,
        )
