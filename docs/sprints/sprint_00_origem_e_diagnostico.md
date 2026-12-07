# Sprint 00 — Origem (v0.1.0 / v0.2.0) e Diagnóstico Arquitetural

## 1. Resumo Histórico (v0.1.0 -> v0.2.0)
- **v0.1.0 (Gênese CLI):** Construção da base orientada a arquivos de referência (`extrair_referencias.py` -> `trfsi_2026.csv`, `regras_planos_trfsi.json`, `plano_ativo.json`), indexador histórico com motor Gemini + fallback (`indexar_historico.py`), conciliador `pdfplumber` com validação de checksum 100% (`conciliar_demonstrativos.py`), gerador de relatórios Excel (`gerar_relatorios.py`) e orquestrador diário (`processar_caixa_entrada.py`).
- **v0.2.0 (Desacoplamento e Painel):** Criação da camada de serviço pura (`reembolso_service.py`), painel interativo em Streamlit (`app.py`), introdução do status `SIMULACAO` e isolamento obrigatório de casos em subpastas `<case_id>/`.
- **Papel do `gemini.md` nas fases iniciais:** Cumpriu um **duplo papel** fundamental — serviu como guia de desenvolvimento *Spec-Driven Development* (regras de segurança, estrutura de pastas e padrão de metadados) e como manual operacional para resolução de casos que caíam no fallback `PENDENTE_EXTRACAO_AGENTE`. A evolução posterior para `AGENTS.md` + `schemas.py` visou tornar a governança agnóstica a ferramentas de IA e eliminar *context drift*.

## 2. Diagnóstico Pré-Sprint 1
### O que já seguia princípios de Harness
- Separação entre extração probabilística (Gemini) e cálculos determinísticos (TRFSI/checksum/IRPF).
- Arquitetura desacoplada (`reembolso_service.py` vs. `app.py`).
- Fallback resiliente (`PENDENTE_EXTRACAO_AGENTE`).

### 5 Lacunas Identificadas
1. **Contrato não executável:** o schema do `manifest.json` existia apenas em texto no `gemini.md`.
2. **Escrita sem validação:** `_salvar_manifest()` gravava dicionários diretamente sem validar tipos, datas ou tetos.
3. **Chamadas Gemini acopladas:** lógica de retry, upload multimodal e validação ficava dentro de `indexar_historico.py` sem loop de autocorreção.
4. **Cobertura de testes automatizados:** ausência de suíte unitária com mocks para schema e harness.
5. **Governança acoplada e risco de context drift:** instruções presas a `gemini.md` com duplicação do schema.

## 3. Roadmap de 3 Sprints Derivado do Diagnóstico
- **Sprint 1:** Fundação do Harness — `schemas.py` (Pydantic v2), validação na escrita em `reembolso_service.py`, `test_schemas.py` e esteira de revisão anonimizada (`gerar_pacote_revisao.py`).
- **Sprint 2:** AI Harness (`ai_harness.py`) com loop de autocorreção + correção de bugs descobertos pela auditoria do Sprint 1 + governança agnóstica (`AGENTS.md`).
- **Sprint 3 (Planejado):** Classificação híbrida determinística e `eval_harness.py` para métricas de regressão.
