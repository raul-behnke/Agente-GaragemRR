"""Máquina de campos pendentes — espelha fluxo-qualificacao.md §3-5."""
from __future__ import annotations

from dataclasses import dataclass

from state.lead_state import LeadState


@dataclass
class CampoPendente:
    campo: str
    pergunta_permitida: str
    eh_dado_sensivel: bool = False


# Perguntas padronizadas (tom cordial, sem CAPS)
PERGUNTAS = {
    "nome": "Pra começar, com quem eu falo? Qual o seu nome?",
    "telefone_confirmado": "Pra registro: o telefone {telefone} é o melhor pra contato?",
    "veiculo_interesse": "Tem algum veículo específico em mente ou gostaria de uma sugestão?",
    "intencao": "Você está pensando em comprar à vista, fazer troca, financiar, usar cartão ou consórcio?",
    # 5.1 Compra
    "metodo_negociacao": "Como você pretende fechar a compra: à vista, financiamento, cartão, consórcio ou troca?",
    "motivacao": "O que motivou a escolha desse veículo?",
    "preferencia_atendimento": "Você prefere vir até a loja ou continuar pelo WhatsApp?",
    # 5.2 Troca
    "troca_modelo": "Sobre o veículo da troca, qual o modelo e a marca?",
    "troca_ano": "E o ano do seu veículo?",
    "troca_km": "Mais ou menos quantos quilômetros ele tem?",
    "troca_status": "Esse veículo está quitado ou ainda financiado?",
    "troca_motivacao": "O que está motivando a troca?",
    # 5.3 Financiamento
    "fin_possui_cnh": "Você possui CNH?",
    "fin_nome_completo": "Pra simulação preciso de alguns dados. Qual o seu nome completo?",
    "fin_cpf": "E o seu CPF, por favor?",
    "fin_data_nascimento": "Qual sua data de nascimento?",
    "fin_email": "Qual o seu e-mail?",
    "fin_local_trabalho": "Onde você trabalha?",
    "fin_profissao": "Qual sua profissão?",
    "fin_endereco": "Qual o seu endereço (rua, número, cidade)?",
    "fin_nome_mae": "Nome completo da sua mãe, por favor.",
    "fin_entrada": "Qual o valor de entrada que você pretende dar?",
    "fin_parcela_pretendida": "E qual o valor de parcela que cabe no seu bolso?",
    # 5.5 Consórcio
    "consorcio_contemplado": "Seu consórcio já está contemplado?",
    # Visita
    "visita_dia": "Qual o melhor dia pra você vir até a loja?",
    "visita_horario": "E qual horário fica melhor? Atendemos de 08:30 às 18:30.",
    # Diretiva (não é pergunta) — instrui agente a chamar tools de agendamento
    "agendamento_pendente": (
        "AGORA: chame `buscar_horarios_livres(data=...)` usando o dia/horário que o lead "
        "indicou. Em seguida, chame `agendar_visita(inicio_iso, contact_id, nome, "
        "veiculo_interesse)` com o slot mais próximo do que ele pediu. Só confirme a "
        "visita ao lead se a tool retornar ok=true. NÃO faça pergunta nova; "
        "NÃO escale ainda — o agendamento precede o handoff."
    ),
}


def proximo_campo(state: LeadState) -> CampoPendente | None:
    """Calcula o próximo campo pendente conforme o fluxo Breno.

    Retorna None se a qualificação está completa (deve ir pra handoff).
    Caso especial: intencao=troco_na_troca → handoff imediato (None).
    """
    # Etapas iniciais (§3) — comum a todos
    if not state.nome:
        return CampoPendente("nome", PERGUNTAS["nome"])
    # confirmação de telefone removida (vem do payload, não precisa pedir)
    if not state.veiculo_interesse:
        return CampoPendente("veiculo_interesse", PERGUNTAS["veiculo_interesse"])
    if not state.intencao:
        return CampoPendente("intencao", PERGUNTAS["intencao"])

    # ATALHO PRIORITÁRIO (§5.6): troco na troca = handoff imediato, sem coletar mais nada
    if state.intencao == "troco_na_troca":
        return None

    # 5.1 Compra
    if state.intencao == "compra":
        if not state.metodo_negociacao:
            return CampoPendente("metodo_negociacao", PERGUNTAS["metodo_negociacao"])
        if not state.motivacao:
            return CampoPendente("motivacao", PERGUNTAS["motivacao"])
        if not state.preferencia_atendimento:
            return CampoPendente(
                "preferencia_atendimento", PERGUNTAS["preferencia_atendimento"]
            )
        # Se prefere loja, coleta agenda
        if state.preferencia_atendimento == "loja":
            if not state.visita_dia:
                return CampoPendente("visita_dia", PERGUNTAS["visita_dia"])
            if not state.visita_horario:
                return CampoPendente("visita_horario", PERGUNTAS["visita_horario"])
            if not state.appointment_id:
                return CampoPendente("agendamento_pendente", PERGUNTAS["agendamento_pendente"])
        return None

    # 5.2 Troca
    if state.intencao == "troca":
        if not state.troca_modelo:
            return CampoPendente("troca_modelo", PERGUNTAS["troca_modelo"])
        if state.troca_ano is None:
            return CampoPendente("troca_ano", PERGUNTAS["troca_ano"])
        if state.troca_km is None:
            return CampoPendente("troca_km", PERGUNTAS["troca_km"])
        if not state.troca_status:
            return CampoPendente("troca_status", PERGUNTAS["troca_status"])
        if not state.troca_motivacao:
            return CampoPendente("troca_motivacao", PERGUNTAS["troca_motivacao"])
        if not state.preferencia_atendimento:
            return CampoPendente(
                "preferencia_atendimento", PERGUNTAS["preferencia_atendimento"]
            )
        if state.preferencia_atendimento == "loja":
            if not state.visita_dia:
                return CampoPendente("visita_dia", PERGUNTAS["visita_dia"])
            if not state.visita_horario:
                return CampoPendente("visita_horario", PERGUNTAS["visita_horario"])
            if not state.appointment_id:
                return CampoPendente("agendamento_pendente", PERGUNTAS["agendamento_pendente"])
        return None

    # 5.3 Financiamento (ordem exata do doc §5.3)
    if state.intencao == "financiamento":
        seq = [
            ("fin_possui_cnh", lambda s: s.fin_possui_cnh is None),
            ("fin_nome_completo", lambda s: not s.fin_nome_completo),
            ("fin_cpf", lambda s: not s.fin_cpf),
            ("fin_data_nascimento", lambda s: not s.fin_data_nascimento),
            ("fin_email", lambda s: not s.fin_email),
            ("fin_local_trabalho", lambda s: not s.fin_local_trabalho),
            ("fin_profissao", lambda s: not s.fin_profissao),
            ("fin_endereco", lambda s: not s.fin_endereco),
            ("fin_nome_mae", lambda s: not s.fin_nome_mae),
            ("fin_entrada", lambda s: s.fin_entrada is None),
            ("fin_parcela_pretendida", lambda s: s.fin_parcela_pretendida is None),
        ]
        for campo, pendente in seq:
            if pendente(state):
                return CampoPendente(
                    campo,
                    PERGUNTAS[campo],
                    eh_dado_sensivel=state.is_dado_sensivel_field(campo),
                )
        return None

    # 5.4 Cartão: só informa e escala (§5.4) — sem campos extras
    if state.intencao == "cartao":
        return None

    # 5.5 Consórcio
    if state.intencao == "consorcio":
        if state.consorcio_contemplado is None:
            return CampoPendente("consorcio_contemplado", PERGUNTAS["consorcio_contemplado"])
        return None

    return None


def qualificacao_completa(state: LeadState) -> bool:
    return proximo_campo(state) is None


def deve_escalar_imediato(state: LeadState) -> tuple[bool, str | None]:
    """Atalhos prioritários: handoff imediato sem mais coleta."""
    if state.intencao == "troco_na_troca":
        return True, "troco_na_troca prioritário (§5.6)"
    if state.metodo_negociacao == "cartao" and state.veiculo_interesse:
        return True, "cartão — apenas informar e escalar (§5.4)"
    return False, None
