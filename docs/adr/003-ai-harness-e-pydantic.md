# ADR 003 — AI Harness + Contrato Executável Pydantic v2

## Contexto
Chamadas diretas a LLMs em scripts individuais dificultam o tratamento uniforme de erros transitórios (`503`), limites de cota (`429`) e desvios de formato no JSON retornado. Além disso, o schema do `manifest.json` existia apenas como texto em Markdown.

## Decisão
Adotar `schemas.py` (Pydantic v2 com `ConfigDict(extra="allow")`) como contrato executável único e criar `ai_harness.py` com:
- `MODELOS_GEMINI` + retry automático em `500/502/503/504`;
- fast-fail em `429` para acionar fallback controlado (`PENDENTE_EXTRACAO_AGENTE`);
- loop de autocorreção reenviando `ValidationError` ao modelo antes de falhar.

## Consequências
- **Positivas:** garantia de integridade na escrita (`reembolso_service._salvar_manifest`), detecção precoce de inconsistências na base (`gerar_pacote_revisao.py`) e fundação pronta para futuras integrações assistidas (HITL).
- **Negativas:** adiciona uma camada extra de indireção e requer manutenção conjunta de testes unitários com mocks (`test_schemas.py`, `test_ai_harness.py`).
