"""Serviço de agendamento — calendar do Breno no GHL."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from loguru import logger
from pydantic import BaseModel

from app.config import get_settings
from services.ghl_client import GHLClient

# Loja Rafael Veículos
TIMEZONE = "America/Sao_Paulo"
SLOT_DURATION_MIN = 30

# Loja FAQ: 8:30 - 18:30 (sábados até 12:30)
HORARIO_INICIO = (8, 30)
HORARIO_FIM = (18, 30)
HORARIO_FIM_SABADO = (12, 30)
ENDERECO_LOJA = "Av. Antônio Labeca, nº 11, Bairro Leva Tapas, Paraguaçu/MG"


class FreeSlot(BaseModel):
    inicio_iso: str   # ex: "2026-05-22T09:00:00-03:00"
    label: str        # ex: "quinta-feira (22/05) às 09:00"


def _parse_date_input(value: str) -> datetime | None:
    """Aceita 'amanhã', 'sexta', '22/05', '2026-05-22'."""
    v = (value or "").strip().lower()
    tz = ZoneInfo(TIMEZONE)
    now = datetime.now(tz)

    if v in {"hoje"}:
        return now.replace(hour=0, minute=0, second=0, microsecond=0)
    if v in {"amanha", "amanhã"}:
        return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

    dias_semana = {
        "segunda": 0, "terça": 1, "terca": 1, "quarta": 2, "quinta": 3,
        "sexta": 4, "sábado": 5, "sabado": 5, "domingo": 6,
    }
    if v in dias_semana:
        target = dias_semana[v]
        days_ahead = (target - now.weekday()) % 7 or 7
        return (now + timedelta(days=days_ahead)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

    # dd/mm[/aaaa]
    for fmt in ("%d/%m/%Y", "%d/%m", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(v, fmt)
            if dt.year == 1900:
                dt = dt.replace(year=now.year)
            return dt.replace(tzinfo=tz)
        except ValueError:
            continue
    return None


async def listar_horarios(data_pedido: str = "amanhã") -> list[FreeSlot]:
    """Lista horários livres no calendar do Breno para a data pedida."""
    s = get_settings()
    if not s.CALENDAR_ID_BRENO:
        logger.warning("[calendar] CALENDAR_ID_BRENO não configurado")
        return []

    base = _parse_date_input(data_pedido) or datetime.now(ZoneInfo(TIMEZONE))
    if base.weekday() == 6:  # domingo
        base += timedelta(days=1)  # pula pra segunda

    inicio_dia = base.replace(hour=HORARIO_INICIO[0], minute=HORARIO_INICIO[1])
    fim_dia = base.replace(
        hour=(HORARIO_FIM_SABADO if base.weekday() == 5 else HORARIO_FIM)[0],
        minute=(HORARIO_FIM_SABADO if base.weekday() == 5 else HORARIO_FIM)[1],
    )

    start_ms = int(inicio_dia.astimezone(timezone.utc).timestamp() * 1000)
    end_ms = int(fim_dia.astimezone(timezone.utc).timestamp() * 1000)

    async with GHLClient() as ghl:
        try:
            data = await ghl.get_free_slots(
                s.CALENDAR_ID_BRENO,
                start_date_ms=start_ms,
                end_date_ms=end_ms,
                timezone=TIMEZONE,
            )
        except Exception as e:
            logger.error(f"[calendar] free-slots falhou: {e}")
            return []

    slots: list[FreeSlot] = []
    # GHL responde {"YYYY-MM-DD": {"slots": ["ISO", ...]}} ou variante "_dates_"
    if isinstance(data, dict):
        for key, val in data.items():
            if key.startswith("_"):
                continue
            if not isinstance(val, dict):
                continue
            for iso in val.get("slots") or []:
                try:
                    dt = datetime.fromisoformat(iso)
                    label = _format_label(dt)
                    slots.append(FreeSlot(inicio_iso=iso, label=label))
                except ValueError:
                    continue

    logger.info(f"[calendar] {len(slots)} slot(s) em {base.date().isoformat()}")
    return slots[:6]


def _format_label(dt: datetime) -> str:
    dias = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]
    return f"{dias[dt.weekday()]} ({dt.strftime('%d/%m')}) às {dt.strftime('%H:%M')}"


async def criar_agendamento(
    *,
    contact_id: str,
    nome: str,
    inicio_iso: str,
    veiculo_interesse: str | None = None,
) -> dict:
    """Cria appointment no calendar do Breno."""
    s = get_settings()
    if not s.CALENDAR_ID_BRENO:
        return {"ok": False, "erro": "CALENDAR_ID_BRENO não configurado"}

    try:
        inicio_dt = datetime.fromisoformat(inicio_iso)
    except ValueError:
        return {"ok": False, "erro": f"data inválida: {inicio_iso}"}

    fim_dt = inicio_dt + timedelta(minutes=SLOT_DURATION_MIN)
    titulo = f"Visita {nome}"
    if veiculo_interesse:
        titulo += f" — interesse: {veiculo_interesse}"

    async with GHLClient() as ghl:
        try:
            resp = await ghl.create_appointment(
                calendar_id=s.CALENDAR_ID_BRENO,
                contact_id=contact_id,
                start_time_iso=inicio_dt.isoformat(),
                end_time_iso=fim_dt.isoformat(),
                title=titulo,
                location_text=ENDERECO_LOJA,
                assigned_user_id=s.DEFAULT_SELLER_USER_ID,
            )
        except Exception as e:
            logger.error(f"[calendar] create_appointment falhou: {e}")
            return {"ok": False, "erro": str(e)}

    appt = resp.get("appointment", resp)
    appt_id = appt.get("id") if isinstance(appt, dict) else None
    label = _format_label(inicio_dt)
    logger.info(f"[calendar] agendamento OK contact={contact_id} id={appt_id} label={label}")
    return {
        "ok": True,
        "appointment_id": appt_id,
        "inicio_iso": inicio_iso,
        "label": label,
        "endereco": ENDERECO_LOJA,
    }
