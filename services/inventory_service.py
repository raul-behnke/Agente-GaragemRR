"""Serviço de estoque — Custom Value AutoCerto do GHL.

Schema confirmado (32 veículos hoje, fonte AutoCerto):
{
  "vehicles": [
    {
      "external_id": "4724303",
      "titulo": "CHEVROLET CELTA 1.0 MPFI LIFE 8V FLEX 2P MANUAL",
      "marca": "CHEVROLET", "modelo": "CELTA", "versao": "1.0 ...",
      "ano": 2011, "ano_fabricacao": 2010,
      "preco": 25900, "quilometragem": 199000,
      "combustivel": "Flex", "cambio": "Manual",
      "tipo_veiculo": "Carro", "carroceria": "Hatch",
      "carroceria_fonte": "dicionario",
      "cor": "Prata", "placa": "HOG-8D74", "portas": 2,
      "opcionais": ["Ar quente", ...],
      "imagens": ["https://..."],
      "status": "active"
    }
  ],
  "total": 32,
  "updated_at": "..."
}

Nota: `placa` é info sensível; service expõe mas validator/agente NÃO devem citar pro lead.
"""
from __future__ import annotations

import json
import time
import unicodedata
from typing import Iterable

from loguru import logger
from pydantic import BaseModel, Field

from app.config import get_settings
from services.ghl_client import GHLClient

CACHE_TTL_SECONDS = 300  # 5min


class Vehicle(BaseModel):
    external_id: str
    titulo: str
    marca: str
    modelo: str
    versao: str = ""
    ano: int
    ano_fabricacao: int | None = None
    preco: float
    quilometragem: int
    combustivel: str | None = None
    cambio: str
    tipo_veiculo: str | None = None        # "Carro", "Moto", etc.
    carroceria: str | None = None          # "Hatch", "Picape", "SUV", "Sedan", "Crossover"...
    carroceria_fonte: str | None = None
    cor: str | None = None
    placa: str | None = None               # SENSÍVEL — não expor ao lead
    portas: int | None = None
    opcionais: list[str] = Field(default_factory=list)
    imagens: list[str] = Field(default_factory=list)
    status: str = "active"


class VehicleFilters(BaseModel):
    marca: str | None = None
    modelo: str | None = None
    ano_minimo: int | None = None
    ano_maximo: int | None = None
    preco_minimo: float | None = None
    preco_maximo: float | None = None
    km_maximo: int | None = None
    cambio: str | None = None
    combustivel: str | None = None
    tipo_veiculo: str | None = None        # filtra Carro vs Moto
    carroceria: str | None = None          # Hatch/Picape/SUV/Sedan/etc.
    cor: str | None = None
    portas_minimas: int | None = None
    opcional: str | None = None            # match em opcionais[]
    texto_livre: str | None = None
    incluir_inativos: bool = False


class SearchResult(BaseModel):
    encontrou_exato: bool
    encontrou_alternativas: bool
    resumo_busca: str
    veiculos: list[Vehicle]
    alternativas: list[Vehicle] = Field(default_factory=list)
    total_estoque_ativo: int


class InventoryService:
    """Singleton — use via `get_inventory()`."""

    def __init__(self) -> None:
        self._settings = get_settings()
        self._vehicles: list[Vehicle] = []
        self._fetched_at: float = 0.0
        self._updated_at_source: str | None = None
        self._total_source: int | None = None

    async def reload(self) -> int:
        async with GHLClient() as ghl:
            cv = await ghl.get_custom_value(self._settings.CV_ESTOQUE_ID)
        raw_value = cv.get("value", "")
        if not raw_value:
            logger.warning("[inventory] custom value vazio")
            self._vehicles = []
            self._fetched_at = time.time()
            return 0

        try:
            parsed = json.loads(raw_value)
        except json.JSONDecodeError as e:
            logger.error(f"[inventory] JSON inválido: {e}")
            self._vehicles = []
            self._fetched_at = time.time()
            return 0

        self._total_source = parsed.get("total")
        self._updated_at_source = parsed.get("updated_at")

        items = parsed.get("vehicles") or []
        vehicles: list[Vehicle] = []
        for raw in items:
            try:
                vehicles.append(Vehicle.model_validate(raw))
            except Exception as e:
                logger.warning(f"[inventory] item inválido: {e} — raw={raw}")

        self._vehicles = vehicles
        self._fetched_at = time.time()
        actives = sum(1 for v in vehicles if v.status == "active")
        logger.info(
            f"[inventory] reload OK total={len(vehicles)} active={actives} "
            f"source_total={self._total_source} source_updated={self._updated_at_source}"
        )
        return len(vehicles)

    async def _ensure_fresh(self) -> None:
        if not self._vehicles or (time.time() - self._fetched_at) > CACHE_TTL_SECONDS:
            await self.reload()

    async def list_all(self, *, incluir_inativos: bool = False) -> list[Vehicle]:
        await self._ensure_fresh()
        if incluir_inativos:
            return list(self._vehicles)
        return [v for v in self._vehicles if v.status == "active"]

    async def get_by_external_id(self, external_id: str) -> Vehicle | None:
        await self._ensure_fresh()
        return next((v for v in self._vehicles if v.external_id == external_id), None)

    async def snapshot_ativo(self) -> tuple[str, int]:
        """Retorna (snapshot_formatado, n_ativos) do estoque ativo pro prompt."""
        ativos = await self.list_all(incluir_inativos=False)
        return format_inventory_snapshot(ativos), len(ativos)

    async def search(self, filters: VehicleFilters) -> SearchResult:
        await self._ensure_fresh()

        pool = self._vehicles if filters.incluir_inativos else [
            v for v in self._vehicles if v.status == "active"
        ]
        total_ativo = len([v for v in self._vehicles if v.status == "active"])

        matches = list(_apply_filters(pool, filters))
        alternativas: list[Vehicle] = []
        if not matches:
            for relaxed in _relax_filters(filters):
                alt = list(_apply_filters(pool, relaxed))
                if alt:
                    alternativas = alt
                    break

        # Ordena: preço asc, depois ano desc
        matches.sort(key=lambda v: (v.preco, -v.ano))
        alternativas.sort(key=lambda v: (v.preco, -v.ano))

        resumo = _summarize(filters, len(matches), len(alternativas))
        logger.info(
            f"[inventory] search filtros={filters.model_dump(exclude_none=True, exclude_defaults=True)} "
            f"exato={len(matches)} alt={len(alternativas)}"
        )

        return SearchResult(
            encontrou_exato=bool(matches),
            encontrou_alternativas=bool(alternativas),
            resumo_busca=resumo,
            veiculos=matches[:5],
            alternativas=alternativas[:3],
            total_estoque_ativo=total_ativo,
        )


def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)
    )


def _norm(s: str | None) -> str:
    return _strip_accents((s or "").strip().lower())


def _fmt_km(km: int | None) -> str:
    try:
        v = int(km)
    except (TypeError, ValueError):
        return "? km"
    return f"{v // 1000}k km" if v >= 1000 else f"{v} km"


def format_inventory_snapshot(vehicles: list[Vehicle]) -> str:
    """Lista compacta do estoque pro system prompt do agente (~90-120 chars/veículo).

    Formato:
      [external_id] Marca Modelo Versão | ano | km | câmbio | combustível |
      R$preço | carroceria | cor | top-3 opcionais

    O agente raciocina sobre ESTA lista inteira — não há busca determinística.
    Casar modelo ignorando sufixo de versão/geração é responsabilidade do LLM.
    """
    lines: list[str] = []
    for v in vehicles:
        nome = " ".join(p for p in [v.marca, v.modelo, v.versao] if p).strip()
        cat = v.carroceria or v.tipo_veiculo or "?"
        opc = ", ".join(str(o) for o in v.opcionais[:3])
        lines.append(
            f"- [{v.external_id}] {nome} | {v.ano} | {_fmt_km(v.quilometragem)} "
            f"| {v.cambio} | {v.combustivel or '?'} | R${int(v.preco)} "
            f"| {cat} | {v.cor or '?'} | {opc}"
        )
    return "\n".join(lines)


def _apply_filters(vehicles: Iterable[Vehicle], f: VehicleFilters) -> Iterable[Vehicle]:
    for v in vehicles:
        if f.marca and _norm(v.marca) != _norm(f.marca):
            continue
        if f.modelo and _norm(f.modelo) not in _norm(v.modelo):
            continue
        if f.ano_minimo and v.ano < f.ano_minimo:
            continue
        if f.ano_maximo and v.ano > f.ano_maximo:
            continue
        if f.preco_minimo and v.preco < f.preco_minimo:
            continue
        if f.preco_maximo and v.preco > f.preco_maximo:
            continue
        if f.km_maximo and v.quilometragem > f.km_maximo:
            continue
        if f.cambio and _norm(v.cambio) != _norm(f.cambio):
            continue
        if f.combustivel and _norm(v.combustivel) != _norm(f.combustivel):
            continue
        if f.tipo_veiculo and _norm(v.tipo_veiculo) != _norm(f.tipo_veiculo):
            continue
        if f.carroceria and _norm(v.carroceria) != _norm(f.carroceria):
            continue
        if f.cor and _norm(v.cor) != _norm(f.cor):
            continue
        if f.portas_minimas and (v.portas or 0) < f.portas_minimas:
            continue
        if f.opcional:
            alvo = _norm(f.opcional)
            if not any(alvo in _norm(o) for o in v.opcionais):
                continue
        if f.texto_livre:
            t = _norm(f.texto_livre)
            hay = _norm(f"{v.titulo} {v.marca} {v.modelo} {v.versao} {v.carroceria or ''} {v.cor or ''}")
            if t not in hay:
                continue
        yield v


def _relax_filters(f: VehicleFilters) -> Iterable[VehicleFilters]:
    """Variações com filtros relaxados, em ordem de prioridade."""
    if f.cor:
        yield f.model_copy(update={"cor": None})
    if f.opcional:
        yield f.model_copy(update={"opcional": None})
    if f.portas_minimas:
        yield f.model_copy(update={"portas_minimas": None})
    if f.preco_maximo:
        yield f.model_copy(update={"preco_maximo": f.preco_maximo * 1.20})
    if f.km_maximo:
        yield f.model_copy(update={"km_maximo": None})
    if f.cambio:
        yield f.model_copy(update={"cambio": None})
    if f.combustivel:
        yield f.model_copy(update={"combustivel": None})
    if f.ano_minimo:
        yield f.model_copy(update={"ano_minimo": max(2000, f.ano_minimo - 3)})
    # Carroceria relaxa ANTES de modelo: lead que nomeou um modelo específico
    # (ex.: "Etios sedan") se importa mais com o modelo do que com a carroceria.
    # carroceria_fonte costuma ser "dicionario" (baixa confiança) — manter o
    # modelo e devolver o carro real (ainda que outra carroceria) é melhor do
    # que descartar o modelo e oferecer um veículo aleatório de mesma carroceria.
    if f.carroceria:
        yield f.model_copy(update={"carroceria": None})
    if f.modelo:
        yield f.model_copy(update={"modelo": None})
    if f.marca:
        # mantém só marca + tipo_veiculo se houver
        yield VehicleFilters(marca=f.marca, tipo_veiculo=f.tipo_veiculo)


def _summarize(f: VehicleFilters, n_exato: int, n_alt: int) -> str:
    bits: list[str] = []
    if f.tipo_veiculo:
        bits.append(f.tipo_veiculo.lower())
    if f.marca:
        bits.append(f.marca)
    if f.modelo:
        bits.append(f.modelo)
    if f.carroceria:
        bits.append(f.carroceria.lower())
    if f.preco_maximo:
        bits.append(f"até R$ {int(f.preco_maximo):,}".replace(",", "."))
    if f.cambio:
        bits.append(f.cambio.lower())
    if f.combustivel:
        bits.append(f.combustivel.lower())
    if f.cor:
        bits.append(f"cor {f.cor.lower()}")
    if f.ano_minimo:
        bits.append(f"a partir de {f.ano_minimo}")
    if f.opcional:
        bits.append(f"com {f.opcional.lower()}")
    if f.portas_minimas:
        bits.append(f"{f.portas_minimas}+ portas")
    desc = " ".join(bits) or "estoque geral"
    if n_exato:
        return f"{n_exato} opção(ões) para {desc}."
    if n_alt:
        return f"Não há opção exata para {desc}. Encontrei {n_alt} alternativa(s) próxima(s)."
    return f"Não encontrei nada para {desc}."


_singleton: InventoryService | None = None


def get_inventory() -> InventoryService:
    global _singleton
    if _singleton is None:
        _singleton = InventoryService()
    return _singleton


async def resolve_vehicle_for_photos(
    *,
    vehicle_query: str | None,
    ultimo_apresentado_id: str | None = None,
    apresentados_ids: list[str] | None = None,
    veiculo_interesse_texto: str | None = None,
) -> Vehicle | None:
    """Resolve qual veículo o lead quer ver fotos.

    Prioridade (espelha amc-agno::resolve_vehicle_target):
    1. Texto explícito na mensagem (vehicle_query) → match no estoque
    2. Último apresentado pelo bot
    3. Algum dos apresentados na conversa
    4. veiculo_interesse declarado no LeadState
    """
    inv = get_inventory()
    await inv._ensure_fresh()

    if vehicle_query:
        match = _match_by_text(inv._vehicles, vehicle_query)
        if match:
            return match

    if ultimo_apresentado_id:
        v = await inv.get_by_external_id(ultimo_apresentado_id)
        if v:
            return v

    if apresentados_ids:
        for vid in reversed(apresentados_ids):
            v = await inv.get_by_external_id(vid)
            if v:
                return v

    if veiculo_interesse_texto:
        match = _match_by_text(inv._vehicles, veiculo_interesse_texto)
        if match:
            return match

    return None


def _match_by_text(vehicles: list[Vehicle], query: str) -> Vehicle | None:
    q = _norm(query)
    if not q:
        return None
    # Match por nome de modelo contido no título
    candidates = [v for v in vehicles if q in _norm(v.modelo) or _norm(v.modelo) in q]
    if not candidates:
        # Tenta match no título completo
        candidates = [v for v in vehicles if q in _norm(v.titulo)]
    if not candidates:
        return None
    # Prefere mais novo, depois mais barato
    candidates.sort(key=lambda v: (-v.ano, v.preco))
    return candidates[0]


async def get_vehicle_photo_urls_by_id(external_id: str, limit: int = 5) -> list[str]:
    """Retorna URLs de fotos de um veículo pelo external_id (máx 5)."""
    inv = get_inventory()
    v = await inv.get_by_external_id(external_id)
    if not v:
        return []
    return [u for u in v.imagens[:limit] if isinstance(u, str) and u.startswith("http")]
