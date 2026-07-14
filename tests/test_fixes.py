from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.orchestrator import _preflight_handoff_reason
from qualification.intent_extractor import TurnIntent, _is_human_request
from services import handoff_service as hs
from services.inventory_service import InventoryService, Vehicle, VehicleFilters, _relax_filters


def _vehicle(*, status: str = "active", marca: str = "CHEVROLET", modelo: str = "CELTA") -> Vehicle:
    return Vehicle(
        external_id="v1",
        titulo=f"{marca} {modelo}",
        marca=marca,
        modelo=modelo,
        ano=2011,
        preco=25900,
        quilometragem=199000,
        cambio="Manual",
        status=status,
    )


@pytest.mark.asyncio
async def test_aluguel_fora_do_faq_gera_handoff(monkeypatch):
    async def no_faq(_query: str) -> bool:
        return False

    monkeypatch.setattr("app.orchestrator._faq_has_answer", no_faq)
    reason = await _preflight_handoff_reason(
        "Quero alugar um carro",
        TurnIntent(),
    )
    assert reason == (
        "Lead solicitou aluguel de veículo. Assunto fora do FAQ/escopo do agente. "
        "Atendimento humano necessário."
    )


@pytest.mark.asyncio
async def test_test_drive_sem_faq_nao_faz_nova_pergunta(monkeypatch):
    async def no_faq(_query: str) -> bool:
        return False

    monkeypatch.setattr("app.orchestrator._faq_has_answer", no_faq)
    reason = await _preflight_handoff_reason(
        "Queria fazer um test drive",
        TurnIntent(),
    )
    assert reason and "test drive" in reason


@pytest.mark.asyncio
async def test_duvida_operacional_com_faq_segue_fluxo(monkeypatch):
    async def has_faq(_query: str) -> bool:
        return True

    monkeypatch.setattr("app.orchestrator._faq_has_answer", has_faq)
    reason = await _preflight_handoff_reason(
        "Vocês financiam esse veículo?",
        TurnIntent(is_operational_question=True),
    )
    assert reason is None


def test_faq_tool_result_can_signal_human():
    from agent.tools import last_faq_result

    token = last_faq_result.set({"encontrou": False, "precisa_humano": True})
    try:
        assert last_faq_result.get()["precisa_humano"] is True
    finally:
        last_faq_result.reset(token)


def test_pedido_humano_tem_fallback_deterministico():
    assert _is_human_request("Pode passar para o vendedor, por favor?")
    assert _is_human_request("Podem me ligar?")


@pytest.mark.asyncio
async def test_handoff_ordena_nota_oportunidade_e_remocao_da_tag(monkeypatch):
    calls: list[str] = []

    async def fake_note(_contact_id: str, _body: str) -> str:
        calls.append("note")
        return "note-1"

    async def fake_tags(_contact_id: str, _tags: list[str]) -> None:
        calls.append("tags")

    class FakeGHL:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def upsert_opportunity(self, _payload):
            calls.append("opportunity")
            return {"opportunity": {"id": "opp-1"}}

        async def remove_tags(self, _contact_id, _tags):
            calls.append("remove-tag")
            return {}

    monkeypatch.setattr(hs, "registrar_nota", fake_note)
    monkeypatch.setattr(hs, "aplicar_tags", fake_tags)
    monkeypatch.setattr(hs, "GHLClient", FakeGHL)
    monkeypatch.setattr(
        hs,
        "get_settings",
        lambda: SimpleNamespace(
            LOCATION_ID="loc",
            PIPELINE_ID_VENDAS="pipe",
            STAGE_EM_NEGOCIACAO="stage",
            DEFAULT_SELLER_USER_ID="seller",
        ),
    )

    result = await hs.escalar_para_vendedor(
        contact_id="c1",
        contact_name="Lead",
        motivo="fora do FAQ",
        intencao=None,
        nota_resumo="nota",
    )

    assert calls == ["note", "tags", "opportunity", "remove-tag"]
    assert result.tag_removed is True


@pytest.mark.asyncio
async def test_estoque_normaliza_status_ativo_e_nao_relaxa_filtros():
    service = InventoryService()
    service._vehicles = [_vehicle(), _vehicle(status="inactive", modelo="ONIX")]
    service._fetched_at = 10**12

    ativos = await service.list_all()
    assert [v.modelo for v in ativos] == ["CELTA"]
    assert list(_relax_filters(VehicleFilters(marca="FORD", modelo="KA"))) == []
