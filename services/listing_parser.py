"""Parser de links de anúncios (Mercado Livre / OLX).

Detecta URL na mensagem do lead e extrai o nome do veículo a partir do
slug da própria URL — não faz HTTP fetch (rápido, sem dependência externa).
"""
from __future__ import annotations

import re

ML_PATTERNS = [
    re.compile(r"https?://(?:carro|moto|produto)\.mercadolivre\.com\.br/MLB-\d+-([a-z0-9\-]+)", re.I),
    re.compile(r"https?://(?:www\.)?mercadolivre\.com\.br/[^/\s]+/p/MLB\d+/?", re.I),
]
OLX_PATTERN = re.compile(r"https?://(?:www\.)?olx\.com\.br/(?:vi|autos-e-pecas)/[^\s]+", re.I)


# Stopwords técnicas que poluem o título extraído do slug ML
_NOISE_TOKENS = {
    "mpi", "mpfi", "16v", "8v", "12v", "cs", "cd", "4p", "2p", "3p",
    "manual", "automatico", "automatica", "flex", "gasolina", "diesel",
    "x", "tronic", "jm",
}


def detectar_link_anuncio(texto: str) -> str | None:
    """Retorna a URL do anúncio detectada (ML ou OLX) ou None."""
    if not texto:
        return None
    for pat in ML_PATTERNS:
        m = pat.search(texto)
        if m:
            return m.group(0)
    m = OLX_PATTERN.search(texto)
    if m:
        return m.group(0)
    return None


def extrair_veiculo_do_link(url: str) -> str | None:
    """Extrai marca+modelo+versão do slug da URL.

    Ex: 'https://carro.mercadolivre.com.br/MLB-6911722654-fiat-strada-14-mpi-working-cs-8v-flex-2p-manual-_JM'
        → 'Fiat Strada 1.4 Working'
    """
    if not url:
        return None
    for pat in ML_PATTERNS:
        m = pat.search(url)
        if m and m.groups():
            slug = m.group(1)
            return _limpar_slug(slug)
    # OLX: slug vem após /vi/ até ?, ex: '1496617736-fiat-uno-mille...'
    if "olx.com.br" in url:
        slug_match = re.search(r"/(?:vi|autos-e-pecas)/(?:[^/]+/)*([a-z0-9\-]+)", url, re.I)
        if slug_match:
            return _limpar_slug(slug_match.group(1))
    return None


def _limpar_slug(slug: str) -> str | None:
    """Converte 'fiat-strada-14-mpi-working-cs-8v-flex-2p-manual' → 'Fiat Strada 1.4 Working'."""
    if not slug:
        return None
    tokens = [t for t in slug.lower().split("-") if t and not t.startswith("_")]
    if not tokens:
        return None
    # Remove tokens puramente numéricos longos (IDs) e ruído técnico
    limpos: list[str] = []
    for tok in tokens:
        if tok in _NOISE_TOKENS:
            continue
        if tok.isdigit() and len(tok) > 4:
            continue
        # converte '14' → '1.4' (cilindrada típica)
        if tok.isdigit() and len(tok) == 2 and tok[0] in "123":
            tok = f"{tok[0]}.{tok[1]}"
        limpos.append(tok)
    if not limpos:
        return None
    # Capitaliza primeiras 4-5 palavras (marca + modelo + versão)
    return " ".join(w.capitalize() for w in limpos[:5])


def extrair_veiculo_da_mensagem(texto: str) -> str | None:
    """Atalho: detecta link e extrai veículo numa só chamada."""
    url = detectar_link_anuncio(texto)
    if not url:
        return None
    return extrair_veiculo_do_link(url)
