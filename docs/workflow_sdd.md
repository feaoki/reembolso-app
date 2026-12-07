# Workflow Spec-Driven Development (SDD)

Este repositório adota um fluxo de **Spec-Driven Development (SDD)** com separação clara de papéis, governança centralizada e revisão anonimizada.

## 1. Separação de Papéis
- **Arquiteto / Validador:** define os contratos (ex.: `schemas.py`, escopo de sprint, critérios de aceitação) e revisa o pacote de evidências antes de aprovar o próximo passo.
- **Executor Local:** apresenta o plano de execução antes de tocar em arquivos, implementa seguindo as restrições do `AGENTS.md`, roda os testes automatizados e gera o pacote de revisão.

## 2. Governança Agnóstica (`AGENTS.md` + Ponteiros)
- Toda instrução de engenharia, segurança e fluxo operacional reside em [AGENTS.md](../AGENTS.md).
- Arquivos específicos de ferramenta ([gemini.md](../gemini.md), [CLAUDE.md](../CLAUDE.md)) funcionam apenas como ponteiros curtos (~5 linhas) para `AGENTS.md`.
- O contrato de dados não é duplicado em Markdown; a referência oficial é o código executável em [schemas.py](../schemas.py).

## 3. Esteira Local de Revisão Anonimizada
O script `gerar_pacote_revisao.py` automatiza a entrega de evidências sem risco de vazamento de dados pessoais (PII):
1. Executa `unittest discover -s . -p "test_*.py" -v` (com mocks, sem chamadas reais à API).
2. Audita todos os `manifest.json` em `dados_reembolso/` em modo *read-only*, imprimindo **apenas contagens agregadas por campo e tipo de erro** (nunca nomes, CPFs, CNPJs, `case_id`s ou caminhos locais).
3. Anexa `git status --short` e `git diff --stat`.
4. Gera `revisao_sprint.md` (ignorado pelo Git) para revisão completa local ou gera um resumo enxuto versionável em `docs/sprints/` via `--salvar-sprint <caminho>`.
