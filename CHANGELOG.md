# Changelog

Todas as mudanças relevantes deste projeto são documentadas neste arquivo.

## [v0.4.0] — Sprint 2: AI Harness, Correção do Parser e Governança Agnóstica
- Criado `ai_harness.py` centralizando chamadas `google-genai`, preparação multimodal (inline/Files API), retry `500/502/503/504`, fast-fail `429` e loop de autocorreção via Pydantic `ValidationError`.
- Refatorados `indexar_historico.py` e `processar_caixa_entrada.py` para consumir `ai_harness.py`.
- Corrigida a calibragem de fronteiras X e adicionada separação determinística de `data_abertura` e `data_credito` em `conciliar_demonstrativos.py`, levando a base de `15/34` para **34/34 manifests válidos** e **7/7 PDFs com checksum OK (`diff = R$ 0,00`)**.
- Hardening em `schemas.py` para aceitar `None`/`""` explícitos em `quantidade`, `quantidade_ch` e `ano_calendario`.
- Criados testes unitários com mocks em `test_ai_harness.py` (12/12 testes passando).
- Instituída governança agnóstica em `AGENTS.md` com ponteiros enxutos (`gemini.md`, `CLAUDE.md`) e documentação completa (`README.md`, `docs/arquitetura.md`, `docs/workflow_sdd.md`, `docs/adr/`, `docs/sprints/`).

## [v0.3.0] — Sprint 1: Contrato Executável e Esteira de Revisão
- Criado `schemas.py` com Pydantic v2 (`ManifestCaso`, `Procedimento`, `STATUS_VALIDOS`), `ConfigDict(extra="allow")`, sanitização de CPF/CNPJ, derivação automática de `codigo_irpf`, validação estrita de datas `DD/MM/AAAA` e teto determinístico `valor_reembolso_estimado_total <= valor_pago`.
- Integrada validação obrigatória na escrita em `reembolso_service.py` (`_salvar_manifest`).
- Criados `test_schemas.py` (7/7 testes) e `gerar_pacote_revisao.py` (auditoria read-only 100% anonimizada em `revisao_sprint.md`).
- Sincronizada a estrutura de pastas na documentação, removendo referências legadas.

## [v0.2.0] — Desacoplamento e Painel Interativo
- Criada camada de serviço pura em `reembolso_service.py` (pronta para futura migração FastAPI + React).
- Criado painel interativo em Streamlit (`app.py`) com KPIs, uploads, 7 abas operacionais e gestão por caso.
- Adicionado status `SIMULACAO` (excluído de totais, auditoria e IRPF).
- Garantido isolamento obrigatório em subpastas `<case_id>/` e sincronia física Pasta <-> Status.

## [v0.1.0] — Gênese CLI e Arquitetura Orientada a Referências
- Especificação inicial de governança e contrato em `gemini.md`.
- Criado `extrair_referencias.py` gerando `trfsi_2026.csv`, `regras_planos_trfsi.json` e `plano_ativo.json`.
- Criado `indexar_historico.py` com motor Gemini + fallback `PENDENTE_EXTRACAO_AGENTE`.
- Criado `conciliar_demonstrativos.py` (`pdfplumber` por coordenadas de palavras, checksum 100% e auto-criação de casos sem match).
- Criados `gerar_relatorios.py` (`controle_reembolsos.xlsx` com 3 abas) e `processar_caixa_entrada.py`.
