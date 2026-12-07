# Sprint 02 — AI Harness, Correção do Parser e Conformidade Total

## Objetivo
Centralizar as chamadas ao Gemini em `ai_harness.py` com loop de autocorreção Pydantic, corrigir a separação de `data_abertura` e `data_credito` em `conciliar_demonstrativos.py`, re-conciliar a base e consolidar a governança agnóstica em `AGENTS.md`.

## Entregas
- `ai_harness.py`: `MODELOS_GEMINI`, `preparar_partes_gemini(...)` (com limpeza de Files API no `finally`), `eh_erro_temporario()`, `eh_erro_cota()` e `executar_extracao_validada(...)` com loop de autocorreção (`max_retries_validacao=2`), retry `503` e fast-fail `429`.
- `indexar_historico.py` e `processar_caixa_entrada.py`: refatorados para consumir `ai_harness.py`, preservando fallback `PENDENTE_EXTRACAO_AGENTE`.
- `conciliar_demonstrativos.py`: calibragem das fronteiras X pela primeira linha de dados + proteção determinística para separar `data_abertura` e `data_credito`.
- `schemas.py`: hardening para `None`/`""` explícitos em `quantidade`, `quantidade_ch` e `ano_calendario`.
- `test_ai_harness.py` + `test_schemas.py`: 4 testes unitários com mocks (`@patch("ai_harness.time.sleep")`, zero chamadas reais à API) + teste `test_h_valores_none_explicitos_usam_defaults`.
- Governança e documentação: `AGENTS.md`, ponteiros enxutos (`gemini.md`, `CLAUDE.md`), `README.md`, `CHANGELOG.md`, `docs/arquitetura.md`, `docs/workflow_sdd.md`, `docs/adr/` e `docs/sprints/`.

## Evidências Limpas
- **Testes unitários (`unittest discover`):** `12/12` passaram (`OK`).
- **Checksums dos demonstrativos (`pdfplumber`):** `7/7` PDFs com checksum `[OK]` (`diff = R$ 0,00`, 50 linhas, 0 datas inválidas).
- **Auditoria read-only (`dados_reembolso/`):**
  - Total de `manifest.json` lidos: **34**
  - Total válido (`ManifestCaso`): **34**
  - Total com divergência: **0** (100% conformes).
