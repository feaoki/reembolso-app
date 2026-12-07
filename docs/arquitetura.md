# Arquitetura do Sistema

## 1. Visão em Camadas (Hexagonal / Ports & Adapters)

O `reembolso-app` separa estritamente o **domínio determinístico** (regras de negócio, contratos, cálculos financeiros e persistência) dos **adaptadores externos** (LLM multimodal, parsers de PDF, planilhas e interface web).

| Camada | Módulos | Responsabilidade |
|---|---|---|
| **Domínio & Contrato** | `schemas.py` | Contrato Pydantic v2 (`ManifestCaso`, `Procedimento`, `STATUS_VALIDOS`), invariantes de CPF/CNPJ, `codigo_irpf`, datas e teto TRFSI. |
| **Aplicação / Serviço** | `reembolso_service.py` | Casos de uso puros (listar, alterar status com movimentação física, registrar protocolo, anexar doc, conciliar). Zero dependência de UI. |
| **Adaptador de IA** | `ai_harness.py` | Integração `google-genai`, upload/limpeza multimodal, retry `503`, fast-fail `429` e loop de autocorreção Pydantic. |
| **Adaptadores de Entrada/Saída** | `extrair_referencias.py`, `conciliar_demonstrativos.py`, `gerar_relatorios.py`, `processar_caixa_entrada.py`, `indexar_historico.py` | Extração TRFSI (`pypdf`), conciliação (`pdfplumber` + checksum), triagem da caixa de entrada e exportação Excel (`openpyxl`). |
| **Apresentação (UI)** | `app.py` | Painel Streamlit consumindo exclusivamente `reembolso_service.py`. |

---

## 2. Estratégia de Fallback em Cascata

Para garantir resiliência operacional mesmo sem cota de API ou em falhas transitórias:

1. **Nível 1 — Determinístico:** conciliação de demonstrativos (`pdfplumber` + checksum), cálculos TRFSI e regras de `codigo_irpf`/teto nunca dependem de IA.
2. **Nível 2 — Gemini API (`ai_harness.py`):** tenta `MODELOS_GEMINI` em ordem com retry em erros `500/502/503/504` e autocorreção de schema (`max_retries_validacao=2`).
3. **Nível 3 — Futuro LLM Local (Planejado):** adaptador OpenAI-compatible para rodar extração offline antes do fallback manual.
4. **Nível 4 — Fallback Controlado (`PENDENTE_EXTRACAO_AGENTE`):** em erro `429` ou ausência de `GEMINI_API_KEY`, os documentos são preservados na pasta `02_Pendentes_Docs/<case_id>/` com `manifest.json` parcial válido para extração posterior assistida por agente.

---

## 3. Desacoplamento para Migração de UI

Como `app.py` não contém regra de negócio nem manipula arquivos diretamente, uma futura migração para **FastAPI + React** exige apenas expor as funções de `reembolso_service.py` como endpoints REST, mantendo intactos `schemas.py`, `ai_harness.py` e toda a lógica de pastas e relatórios.

---

## 4. Comparativo: Sem Harness vs. Com Harness

| Aspecto | Sem Harness (Ad-hoc) | Com Harness (`schemas.py` + `ai_harness.py`) |
|---|---|---|
| **Saída do LLM** | JSON aceito às cegas; falhas silenciosas em disco | Validada por `ManifestCaso`; erros disparam loop de autocorreção |
| **Regras Fiscais & Tetos** | Misturadas no prompt | Aplicadas deterministicamente em Python (`codigo_irpf`, teto `valor_pago`) |
| **Indisponibilidade / Cota** | Quebra o lote no meio | Retry `503` entre modelos + fast-fail `429` com estado `PENDENTE_EXTRACAO_AGENTE` |
| **Auditoria de Dados** | Manual | `gerar_pacote_revisao.py` audita 100% da base sem expor PII |

---

## 5. Trade-offs Assumidos
- **Persistência em arquivos (`manifest.json` por pasta):** prioriza transparência, portabilidade e inspeção humana direta junto aos PDFs em vez de um banco SQLite/Postgres; adequado ao volume pessoal (dezenas/centenas de casos/ano).
- **Leitura tolerante vs. escrita estrita:** `listar_casos()` permanece tolerante para nunca travar o painel diante de legados, enquanto `_salvar_manifest()` exige conformidade total com `ManifestCaso`.
