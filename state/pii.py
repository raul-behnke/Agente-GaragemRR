"""LGPD — mascaramento/criptografia de PII antes de exportar ao Hub.

Bloqueio do PLANO_ADEQUACAO_TELEMETRIA: `lead_state.state_json` guarda
CPF, CNH, data de nascimento, nome da mãe, endereço, e-mail em texto plano.
NADA disso pode sair em claro para o ZOI Performance Hub.

Uso:
    from state.pii import mask_state_for_export
    payload = mask_state_for_export(state.model_dump())

Se `PII_ENCRYPTION_KEY` (Fernet) estiver setada, os campos sensíveis são
criptografados (reversível pelo Hub autorizado); senão, são MASCARADOS
(irreversível — preferível a vazar).
"""
from __future__ import annotations

import hashlib

from app.config import get_settings

# Campos sensíveis em LeadState (espelha LeadState.is_dado_sensivel_field +
# nome/telefone que também são PII). Mantém apenas o necessário para métrica.
SENSITIVE_FIELDS = {
    "fin_nome_completo",
    "fin_cpf",
    "fin_data_nascimento",
    "fin_email",
    "fin_local_trabalho",
    "fin_profissao",
    "fin_endereco",
    "fin_nome_mae",
    "nome",
    "telefone",
}


def _mask_cpf(v: str) -> str:
    digits = "".join(c for c in v if c.isdigit())
    if len(digits) >= 4:
        return f"***.***.***-{digits[-2:]}"
    return "***"


def _mask_generic(v: str) -> str:
    """Mascara mantendo só inicial + hash curto (suficiente p/ correlação, não p/ identificação)."""
    s = str(v).strip()
    if not s:
        return ""
    h = hashlib.sha256(s.encode("utf-8")).hexdigest()[:8]
    return f"{s[0]}***#{h}"


def _encrypt(v: str, key: str) -> str:
    """Criptografa com Fernet se a lib estiver disponível; senão mascara."""
    try:
        from cryptography.fernet import Fernet

        token = Fernet(key.encode() if isinstance(key, str) else key).encrypt(
            str(v).encode("utf-8")
        )
        return f"enc:{token.decode('utf-8')}"
    except Exception:
        return _mask_generic(v)


def mask_value(field: str, value) -> str:
    if value in (None, "", []):
        return value
    s = get_settings()
    if s.PII_ENCRYPTION_KEY:
        return _encrypt(str(value), s.PII_ENCRYPTION_KEY)
    if field == "fin_cpf":
        return _mask_cpf(str(value))
    return _mask_generic(value)


def mask_state_for_export(state_dict: dict) -> dict:
    """Devolve cópia do state com PII sensível mascarada/criptografada.

    Campos não-sensíveis (intencao, veiculo_interesse, handoff_done, etc.)
    passam intactos — são métricas, não PII.
    """
    out = dict(state_dict)
    for field in SENSITIVE_FIELDS:
        if field in out and out[field] not in (None, "", []):
            out[field] = mask_value(field, out[field])
    return out
