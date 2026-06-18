"""FastAPI app — webhook produtivo do Workflow 'Mensagem Recebida' (GHL).

Schema do payload confirmado em data/webhook_dumps/20260520T002602_*.json
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy import insert

from app.config import get_settings
from app.logging_setup import setup_logging
from app.orchestrator import schedule_processing
from services.abandonment import scan_abandoned
from services.export_feed import export_events, verify_secret
from services.faq_service import get_faq
from services.followup import run_followups
from services.hub_sync import sync_once
from services.inventory_service import VehicleFilters, get_inventory
from services.revenue_reconcile import reconcile_revenue
from storage.db import SessionLocal, init_db
from storage.models import WebhookEvent

_BG_TASKS: list[asyncio.Task] = []


async def _periodic(name: str, interval: int, coro_fn):
    """Loop periódico genérico para jobs de telemetria (interval<=0 desativa)."""
    if interval <= 0:
        return
    while True:
        try:
            await asyncio.sleep(interval)
            await coro_fn()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"[bg:{name}] erro: {e}")

setup_logging()
settings = get_settings()
DUMP_DIR = settings.DATA_DIR / "webhook_dumps"

# Dedup curto p/ webhooks reenviados (hash(contact_id+body) com TTL 8s)
_RECENT_WEBHOOKS: dict[str, float] = {}
_DEDUP_TTL = 8.0


def _is_duplicate(contact_id: str, body: str) -> bool:
    key = hashlib.sha1(f"{contact_id}::{body}".encode()).hexdigest()
    now = time.monotonic()
    for k, ts in list(_RECENT_WEBHOOKS.items()):
        if now - ts > _DEDUP_TTL:
            _RECENT_WEBHOOKS.pop(k, None)
    last = _RECENT_WEBHOOKS.get(key)
    _RECENT_WEBHOOKS[key] = now
    return last is not None and (now - last) <= _DEDUP_TTL


def _tags_from_payload(payload: dict) -> set[str]:
    raw = payload.get("tags")
    if not raw:
        return set()
    if isinstance(raw, str):
        return {t.strip().lower() for t in raw.split(",") if t.strip()}
    if isinstance(raw, list):
        out = set()
        for t in raw:
            if isinstance(t, str):
                out.add(t.strip().lower())
            elif isinstance(t, dict):
                name = (t.get("name") or "").strip().lower()
                if name:
                    out.add(name)
        return out
    return set()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db()
    logger.info(
        f"[startup] location={settings.LOCATION_ID} "
        f"provider={settings.CONVERSATION_PROVIDER_ID} "
        f"send_type={settings.DEFAULT_MESSAGE_TYPE} model={settings.OPENAI_MODEL}"
    )
    # Jobs de telemetria (cada um só liga se o intervalo > 0).
    # Transporte oficial = PULL via GET /export/events (CONTRATO §5).
    # hub_sync (PUSH) fica como fallback manual em POST /admin/hub/sync — sem loop.
    _BG_TASKS.append(asyncio.create_task(
        _periodic("revenue", settings.REVENUE_RECONCILE_INTERVAL_SECONDS, reconcile_revenue)))
    _BG_TASKS.append(asyncio.create_task(
        _periodic("abandon", settings.ABANDON_SCAN_INTERVAL_SECONDS, scan_abandoned)))
    yield
    for t in _BG_TASKS:
        t.cancel()
    logger.info("[shutdown]")


app = FastAPI(title="Rafael Veículos — Agente Breno", lifespan=lifespan)


@app.get("/healthz")
async def healthz():
    return {
        "ok": True,
        "service": "rafael-veiculos-agent",
        "location_id": settings.LOCATION_ID,
        "send_type": settings.DEFAULT_MESSAGE_TYPE,
        "model": settings.OPENAI_MODEL,
    }


@app.post("/webhook/inbound")
async def webhook_inbound(request: Request):
    raw = await request.body()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(400, "invalid json")

    # Validação básica do payload (formato confirmado)
    location = payload.get("location") or {}
    if location.get("id") != settings.LOCATION_ID:
        logger.warning(
            f"[webhook] location mismatch got={location.get('id')} expected={settings.LOCATION_ID}"
        )
        raise HTTPException(403, "wrong location")

    contact_id = payload.get("contact_id")
    if not contact_id:
        raise HTTPException(400, "missing contact_id")

    message = payload.get("message") or {}
    body_text = (message.get("body") or "").strip()
    workflow_id = (payload.get("workflow") or {}).get("id")

    logger.info(
        f"[webhook] inbound contact={contact_id} "
        f"name={payload.get('full_name')!r} body={body_text!r}"
    )

    # Tag obrigatória — se configurada, contato precisa tê-la
    if settings.GHL_REQUIRED_TAG:
        tags = _tags_from_payload(payload)
        if settings.GHL_REQUIRED_TAG.lower() not in tags:
            logger.info(
                f"[webhook] ignorado por tag ausente contact={contact_id} "
                f"required={settings.GHL_REQUIRED_TAG!r} tags={tags}"
            )
            return {"ok": True, "ignored": "tag_missing"}

    # Dedup curto (mesmo body em <8s)
    if _is_duplicate(contact_id, body_text):
        logger.info(f"[webhook] dedup descartado contact={contact_id}")
        return {"ok": True, "ignored": "duplicate"}

    # Auditoria
    async with SessionLocal() as session:
        await session.execute(
            insert(WebhookEvent).values(
                contact_id=contact_id,
                workflow_id=workflow_id,
                message_body=body_text,
                payload_json=json.dumps(payload, ensure_ascii=False),
                action="accepted",
            )
        )
        await session.commit()

    # Dump opcional p/ debug
    if settings.DATA_DIR:
        dump = DUMP_DIR / f"{datetime.utcnow().strftime('%Y%m%dT%H%M%S_%f')}__inbound.json"
        dump.write_text(json.dumps(payload, indent=2, ensure_ascii=False))

    contact_meta = {
        "full_name": payload.get("full_name"),
        "first_name": payload.get("first_name"),
        "last_name": payload.get("last_name"),
        "phone": payload.get("phone"),
        "tags": payload.get("tags"),
    }
    schedule_processing(contact_id, contact_meta=contact_meta)

    return {"ok": True, "contact_id": contact_id}


@app.post("/webhook/saudacao")
async def webhook_saudacao(request: Request):
    """Saudação proativa — workflow do GHL dispara quando lead novo entra.

    Payload esperado:
    {
      "contact_id": "...",
      "full_name": "...", "first_name": "...",
      "phone": "...",
      "Veículo de Interesse": "Renault Duster 2020"  // opcional
    }
    """
    from agent.breno_agent import _create_agent  # local import p/ evitar ciclo
    from datetime import datetime as _dt
    from services.ghl_client import GHLClient
    from state.lead_state import LeadState
    from storage.repositories.lead_state import save_state

    raw = await request.body()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(400, "invalid json")

    location = payload.get("location") or {}
    if location.get("id") and location["id"] != settings.LOCATION_ID:
        raise HTTPException(403, "wrong location")

    contact_id = payload.get("contact_id") or payload.get("contactId")
    if not contact_id:
        raise HTTPException(400, "missing contact_id")

    nome = (payload.get("first_name") or payload.get("full_name") or "").strip() or None
    full_name = payload.get("full_name")
    telefone = payload.get("phone")
    veiculo = (
        payload.get("Veículo de Interesse")
        or payload.get("veiculo_interesse")
        or (payload.get("customData") or {}).get("veiculo_interesse")
    )

    saudacao = _build_saudacao(nome=nome, veiculo=veiculo)
    logger.info(f"[saudacao] contact={contact_id} veiculo={veiculo!r} chars={len(saudacao)}")

    async def _send_saudacao():
        try:
            async with GHLClient() as ghl:
                await ghl.send_message(contact_id=contact_id, message=saudacao)
            # registra estado inicial + saudação como pergunta feita
            async with SessionLocal() as session:
                state = LeadState(
                    contact_id=contact_id,
                    nome=full_name or nome,
                    telefone=telefone,
                    veiculo_interesse=veiculo,
                    perguntas_feitas=[saudacao],
                )
                await save_state(session, state)
                from storage.repositories.messages import log_message as _log
                try:
                    await _log(
                        session,
                        contact_id=contact_id,
                        conversation_id=None,
                        direction="outbound",
                        body=saudacao,
                    )
                except Exception as e:
                    logger.warning(f"[saudacao] log falhou: {e}")
            logger.info(f"[saudacao] enviada contact={contact_id}")
        except Exception as e:
            logger.exception(f"[saudacao] falhou contact={contact_id}: {e}")

    import asyncio
    asyncio.create_task(_send_saudacao())
    return {"ok": True, "contact_id": contact_id, "preview": saudacao[:120]}


def _build_saudacao(*, nome: str | None, veiculo: str | None) -> str:
    """Saudação determinística (sem LLM) — UX consistente, rápida, controlada."""
    primeiro_nome = (nome or "").split(" ")[0] if nome else None
    olá = f"Olá, {primeiro_nome}! 👋" if primeiro_nome else "Olá! 👋"

    if veiculo:
        return (
            f"{olá} Bem-vindo à Rafael Veículos. "
            f"Vi que você demonstrou interesse no {veiculo} 🚗.\n\n"
            f"Posso te passar as informações sobre ele?"
        )
    return (
        f"{olá} Bem-vindo à Rafael Veículos.\n\n"
        f"Pra começar, me conta: tem algum veículo específico em mente "
        f"ou prefere uma sugestão da nossa parte?"
    )


# Mantém endpoint de captura aberto p/ debug em qualquer subpath
@app.api_route(
    "/webhook/capture/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
async def webhook_capture(path: str, request: Request):
    ts = datetime.utcnow().strftime("%Y%m%dT%H%M%S_%f")
    safe_path = path.replace("/", "_") or "root"
    filename = f"{ts}__capture__{request.method}__{safe_path}.json"
    raw = await request.body()
    try:
        body_json = json.loads(raw) if raw else None
        body_text = None
    except json.JSONDecodeError:
        body_json = None
        body_text = raw.decode("utf-8", errors="replace")
    record = {
        "received_at_utc": datetime.utcnow().isoformat() + "Z",
        "method": request.method,
        "path": f"/webhook/capture/{path}",
        "headers": dict(request.headers),
        "body_json": body_json,
        "body_text": body_text,
    }
    (DUMP_DIR / filename).write_text(json.dumps(record, indent=2, ensure_ascii=False))
    return JSONResponse({"ok": True, "captured_as": filename})


@app.get("/dumps")
async def list_dumps():
    files = sorted([p.name for p in DUMP_DIR.glob("*.json")], reverse=True)
    return {"count": len(files), "files": files[:50]}


# -------- Export PULL (CONTRATO §5 — transporte oficial) --------


@app.get("/export/events")
async def export_events_endpoint(
    since: int = Query(0, ge=0),
    secret: str | None = Query(None),
    limit: int = Query(1000, ge=1),
):
    """Feed incremental no envelope canônico. Hub PUXA com HMAC(secret, since)."""
    if not settings.EXPORT_SECRET:
        raise HTTPException(status_code=503, detail="EXPORT_SECRET não configurado")
    if not verify_secret(since, secret):
        raise HTTPException(status_code=401, detail="secret inválido")
    return await export_events(since=since, limit=limit)


# -------- Admin: telemetria / Hub (Fase 2/3) --------


@app.post("/admin/hub/sync")
async def admin_hub_sync():
    """[FALLBACK PUSH] sync incremental. Oficial agora é PULL /export/events."""
    return await sync_once()


@app.post("/admin/revenue/reconcile")
async def admin_revenue_reconcile():
    """Reconcilia oportunidades VENDA_CONCLUIDA → receita atribuível."""
    return await reconcile_revenue()


@app.post("/admin/conversations/scan-abandoned")
async def admin_scan_abandoned():
    """Marca conversas inativas como abandonadas."""
    return await scan_abandoned()


@app.post("/admin/followups/run")
async def admin_run_followups():
    """Roda follow-up de leads abandonados (envio só se FOLLOWUP_ENABLED)."""
    return await run_followups()


# -------- Admin: inventory (debug) --------

@app.post("/admin/inventory/reload")
async def admin_inventory_reload():
    total = await get_inventory().reload()
    return {"ok": True, "total": total}


@app.get("/admin/inventory")
async def admin_inventory_list(
    marca: str | None = None,
    modelo: str | None = None,
    preco_maximo: float | None = None,
    preco_minimo: float | None = None,
    ano_minimo: int | None = None,
    ano_maximo: int | None = None,
    km_maximo: int | None = None,
    cambio: str | None = None,
    combustivel: str | None = None,
    tipo_veiculo: str | None = None,
    carroceria: str | None = None,
    cor: str | None = None,
    portas_minimas: int | None = None,
    opcional: str | None = None,
    texto: str | None = None,
):
    inv = get_inventory()
    any_filter = any([
        marca, modelo, preco_maximo, preco_minimo, ano_minimo, ano_maximo,
        km_maximo, cambio, combustivel, tipo_veiculo, carroceria, cor,
        portas_minimas, opcional, texto,
    ])
    if any_filter:
        result = await inv.search(
            VehicleFilters(
                marca=marca,
                modelo=modelo,
                preco_maximo=preco_maximo,
                preco_minimo=preco_minimo,
                ano_minimo=ano_minimo,
                ano_maximo=ano_maximo,
                km_maximo=km_maximo,
                cambio=cambio,
                combustivel=combustivel,
                tipo_veiculo=tipo_veiculo,
                carroceria=carroceria,
                cor=cor,
                portas_minimas=portas_minimas,
                opcional=opcional,
                texto_livre=texto,
            )
        )
        return result.model_dump()
    vehicles = await inv.list_all()
    return {"total": len(vehicles), "vehicles": [v.model_dump() for v in vehicles]}


# -------- Admin: FAQ (debug) --------

@app.post("/admin/faq/reload")
async def admin_faq_reload():
    total = await get_faq().reload()
    return {"ok": True, "total": total}


@app.get("/admin/faq")
async def admin_faq_search(q: str | None = None):
    faq = get_faq()
    if q:
        return (await faq.search(q)).model_dump()
    items = await faq.list_all()
    return {"total": len(items), "items": [i.model_dump() for i in items]}


# -------- Admin: conversations log --------

@app.get("/admin/conversations")
async def admin_conversations_list(limit: int = 100):
    from storage.repositories.messages import list_contacts

    async with SessionLocal() as session:
        items = await list_contacts(session, limit=limit)
    return {"total": len(items), "contacts": items}


@app.get("/admin/conversations/{contact_id}")
async def admin_conversation_detail(contact_id: str, limit: int = 500):
    from storage.repositories.messages import get_conversation

    async with SessionLocal() as session:
        msgs = await get_conversation(session, contact_id, limit=limit)
    return {"contact_id": contact_id, "total": len(msgs), "messages": msgs}


@app.get("/admin/conversations/{contact_id}/transcript", response_class=JSONResponse)
async def admin_conversation_transcript(contact_id: str, limit: int = 500):
    """Transcript em texto plano para leitura rápida."""
    from storage.repositories.messages import get_conversation
    from fastapi.responses import PlainTextResponse

    async with SessionLocal() as session:
        msgs = await get_conversation(session, contact_id, limit=limit)
    lines = []
    for m in msgs:
        who = "CLIENTE" if m["direction"] == "inbound" else "AGENTE"
        ts = m["created_at"]
        body = m["body"] or ""
        att = m.get("attachments") or []
        suffix = f"  [fotos: {len(att)}]" if att else ""
        lines.append(f"[{ts}] {who}: {body}{suffix}")
    return PlainTextResponse("\n".join(lines) or "(sem mensagens)")
