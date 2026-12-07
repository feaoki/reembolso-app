# Sprint 01 — Contrato Executável Pydantic v2 e Esteira de Revisão

## Objetivo
Transformar a especificação textual do `manifest.json` em contrato executável (`schemas.py`), acoplar a validação na escrita em `reembolso_service.py` e criar a esteira local de revisão anonimizada (`gerar_pacote_revisao.py`).

## Entregas
- `schemas.py`: `ManifestCaso`, `Procedimento` e `STATUS_VALIDOS` com `ConfigDict(extra="allow")`, remoção de chaves `_` no `model_validator(mode="before")`, limpeza de `prestador_documento`, derivação de `codigo_irpf` (`"10"`/`"21"`), validação estrita `DD/MM/AAAA` e teto `valor_reembolso_estimado_total <= valor_pago`.
- `reembolso_service.py`: validação e serialização via `ManifestCaso` em `_salvar_manifest()`, mantendo `listar_casos()` tolerante.
- `test_schemas.py`: 7 testes unitários cobrindo casos válidos, sanitização, derivação de `codigo_irpf`, teto, rejeição de datas/status inválidos, fallback parcial e preservação de extras.
- `gerar_pacote_revisao.py`: execução automática de testes, auditoria *read-only* anonimizada e diff Git em `revisao_sprint.md` (ignorado pelo Git).

## Evidências Limpas
- **Testes unitários:** `7/7` passaram (`OK`).
- **Achado crítico da auditoria read-only (`dados_reembolso/`):**
  - Total lido: **34** `manifest.json`
  - Válidos (`ManifestCaso`): **15**
  - Com divergência: **19** (`data_reembolso` -> `value_error`: 19 ocorrências com padrão `'DD/DD/DDDD DD/DD/DDDD'`, indicando concatenação de `data_abertura` + `data_credito` no parser de demonstrativos).
