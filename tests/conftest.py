from __future__ import annotations

import os


_REQUIRED_TEST_ENV = {
    "PIT_TOKEN": "test-token",
    "LOCATION_ID": "test-location",
    "CV_ESTOQUE_ID": "cv-stock",
    "CV_FAQ_ID": "cv-faq",
    "PIPELINE_ID_VENDAS": "pipeline",
    "STAGE_NOVO_CONTATO": "new",
    "STAGE_EM_NEGOCIACAO": "negotiation",
    "DEFAULT_SELLER_USER_ID": "seller",
    "OPENAI_KEY": "test-openai-key",
}


for _key, _value in _REQUIRED_TEST_ENV.items():
    os.environ.setdefault(_key, _value)
