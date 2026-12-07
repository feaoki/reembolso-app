# ADR 002 — Camada de Serviço Desacoplada (`reembolso_service.py`)

## Contexto
Na evolução da `v0.1.0` (scripts CLI) para a `v0.2.0` (painel web em Streamlit), havia o risco de acoplar regras de movimentação de pastas, atualização de `manifest.json` e geração de planilhas diretamente aos callbacks de interface.

## Decisão
Centralizar toda a lógica operacional e de persistência em `reembolso_service.py` (Python puro, sem qualquer import de `streamlit`), fazendo `app.py` consumir exclusivamente essa camada de serviço.

## Consequências
- **Positivas:** facilita testes isolados, permite reutilização direta por scripts CLI ou por uma futura API **FastAPI + React** sem reescrever regras de domínio.
- **Negativas:** exige disciplina para não colocar lógica de negócio ou escrita em disco dentro de `app.py`.
