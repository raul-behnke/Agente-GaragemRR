"""LeadState — estado de qualificação por contato, espelhando fluxo-qualificacao.md."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Intencao = Literal[
    "compra",
    "troca",
    "financiamento",
    "cartao",
    "consorcio",
    "troco_na_troca",
]
MetodoNegociacao = Literal["a_vista", "financiamento", "cartao", "consorcio", "troca"]
StatusTroca = Literal["quitado", "financiado"]
PreferenciaAtendimento = Literal["loja", "whatsapp"]
ConversationStatus = Literal["active", "completed", "handed_off", "abandoned"]


class LeadState(BaseModel):
    contact_id: str
    nome: str | None = None
    telefone: str | None = None
    telefone_confirmado: bool = False

    veiculo_interesse: str | None = None
    intencao: Intencao | None = None

    # 5.1 Compra
    metodo_negociacao: MetodoNegociacao | None = None
    motivacao: str | None = None
    preferencia_atendimento: PreferenciaAtendimento | None = None

    # 5.2 Troca
    troca_modelo: str | None = None
    troca_ano: int | None = None
    troca_km: int | None = None
    troca_status: StatusTroca | None = None
    troca_motivacao: str | None = None

    # 5.3 Financiamento
    fin_possui_cnh: bool | None = None
    fin_nome_completo: str | None = None
    fin_cpf: str | None = None
    fin_data_nascimento: str | None = None
    fin_email: str | None = None
    fin_local_trabalho: str | None = None
    fin_profissao: str | None = None
    fin_endereco: str | None = None
    fin_nome_mae: str | None = None
    fin_entrada: float | None = None
    fin_parcela_pretendida: float | None = None

    # 5.5 Consórcio
    consorcio_contemplado: bool | None = None

    # Visita
    visita_dia: str | None = None
    visita_horario: str | None = None
    appointment_id: str | None = None
    appointment_inicio_iso: str | None = None

    # Handoff
    handoff_done: bool = False
    handoff_motivo: str | None = None

    # Ciclo de vida da conversa (Fase 2)
    status: ConversationStatus = "active"
    started_at: str | None = None        # ISO 8601
    last_activity_at: str | None = None  # ISO 8601
    closed_at: str | None = None         # ISO 8601

    # Comercial — oportunidade GHL persistida localmente (Fase 2/3)
    opportunity_id: str | None = None
    opportunity_stage: str | None = None
    opportunity_value: float | None = None  # valor da oportunidade (BRL)
    sale_value: float | None = None         # receita atribuível à IA quando VENDA_CONCLUIDA

    # Histórico das perguntas feitas pelo bot
    perguntas_feitas: list[str] = Field(default_factory=list)

    # Anti-loop: rolling window dos CAMPOS perguntados (não o texto). Espelha
    # amc question_planner.last_asked_fields. Se um campo aparece >=2x sem ser
    # respondido, o fluxo o pula → evita loop "intencao=None" e escala.
    campos_perguntados: list[str] = Field(default_factory=list)

    # Foco de veículo (último(s) apresentado(s) pelo bot — usado p/ resolver "tem fotos?")
    ultimo_veiculo_apresentado_id: str | None = None
    veiculos_apresentados_ids: list[str] = Field(default_factory=list)

    def is_dado_sensivel_field(self, field: str) -> bool:
        return field.startswith("fin_") and field not in {
            "fin_possui_cnh",
            "fin_entrada",
            "fin_parcela_pretendida",
        }
