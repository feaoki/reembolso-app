# ADR 004 — Governança Agnóstica via `AGENTS.md`

## Contexto
Nas fases `v0.1.0` e `v0.2.0`, o arquivo `gemini.md` cumpriu um **duplo papel**: funcionou como guia de desenvolvimento *Spec-Driven Development* (regras de segurança, pastas, fluxo diário) e como manual operacional para o fallback `PENDENTE_EXTRACAO_AGENTE`, além de listar manualmente todos os campos do `manifest.json`. Com a evolução do projeto e o uso de múltiplas ferramentas de IA, esse formato gerava acoplamento de nome (`gemini.md`) e risco de *context drift* entre a documentação e o código Python.

## Decisão
- Promover `AGENTS.md` na raiz como **fonte única da verdade**, agnóstica a ferramenta de IA.
- Manter `gemini.md` e criar `CLAUDE.md` como **ponteiros enxutos (~5 linhas)** direcionando para `AGENTS.md`.
- **Eliminar a duplicação do schema em Markdown:** apontar explicitamente para `schemas.py` (`ManifestCaso`, `Procedimento`, `STATUS_VALIDOS`) como contrato oficial.

## Consequências
- **Positivas:** qualquer agente (Antigravity/Gemini, Claude Code, Codex, etc.) lê o mesmo conjunto de regras e invariantes sem *context drift*.
- **Negativas:** agentes precisam consultar `schemas.py` quando precisarem inspecionar detalhes de tipos/validadores.
