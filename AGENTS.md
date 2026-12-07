# AGENTS.md — Governança e Contrato Operacional do Repositório

Este arquivo é a **fonte única da verdade** para qualquer agente de IA ou desenvolvedor atuando em `reembolso-app`.

## 1. Regras Críticas de Segurança
1. **Nunca apagar ou sobrescrever arquivos originais** (PDFs, imagens, comprovantes em pastas de origem externas).
2. Ao organizar pastas históricas existentes, **sempre copiar** os arquivos para a nova estrutura, mantendo a origem intacta até validação.
3. **Apresentar o plano de execução** antes de rodar qualquer script ou operação que manipule arquivos em lote.
4. **Privacidade obrigatória:** nunca commitar ou expor em documentação nomes reais, CPFs, CNPJs, protocolos, valores individuais ou caminhos locais absolutos. `dados_reembolso/`, `dados_referencia/`, `.env` e `revisao_sprint.md` são ignorados no `.gitignore`.

## 2. Contrato de Dados (Sem Context Drift)
- O contrato executável oficial do `manifest.json` reside exclusivamente em **`schemas.py`**:
  - `ManifestCaso`
  - `Procedimento`
  - `STATUS_VALIDOS`
- Toda escrita de `manifest.json` em `reembolso_service.py` passa obrigatoriamente por `ManifestCaso.model_validate(...).model_dump(mode="json")`.

## 3. Mapa de Responsabilidades dos Módulos
- `schemas.py`: contrato Pydantic v2 (`ManifestCaso`, `Procedimento`, `STATUS_VALIDOS`), limpeza de documentos, derivação de `codigo_irpf`, validação estrita de datas `DD/MM/AAAA` e teto determinístico `valor_reembolso_estimado_total <= valor_pago`.
- `ai_harness.py`: cliente `google-genai`, `MODELOS_GEMINI`, preparação multimodal (inline até 4 MB / Files API acima de 4 MB com limpeza garantida), retry em `500/502/503/504`, fast-fail em `429` e loop de autocorreção via `ValidationError`.
- `reembolso_service.py`: camada de serviço pura (sem dependência de UI) para listagem tolerante, mudança de status com movimentação física, registro de protocolo, anexo de documentos com revalidação, criação de atendimentos e conciliação.
- `app.py`: painel interativo em Streamlit consumindo exclusivamente `reembolso_service.py`.
- `conciliar_demonstrativos.py`: parser `pdfplumber` por coordenadas de palavras, validação de checksum contra `VALOR TOTAL DO REEMBOLSO (R$)`, conciliação por protocolo/data/prestador e auto-criação de casos sem match.
- `processar_caixa_entrada.py`: orquestrador diário da `00_Caixa_de_Entrada/` (roteamento de demonstrativos e novos atendimentos + atualização de relatórios).
- `indexar_historico.py`: indexação em lote de pastas históricas com motor padrão (`ai_harness.py`) + fallback (`PENDENTE_EXTRACAO_AGENTE`).
- `gerar_relatorios.py`: gera `dados_reembolso/04_Relatorios_e_Controles/controle_reembolsos.xlsx` com as abas `Controle_Geral`, `Auditoria_TRFSI` e `IRPF_2026` (excluindo `SIMULACAO`).
- `extrair_referencias.py`: extrai `trfsi_2026.csv`, `regras_planos_trfsi.json` e `plano_ativo.json` a partir do PDF oficial da operadora em `dados_referencia/`.
- `gerar_pacote_revisao.py`: esteira local de revisão (testes + auditoria read-only anonimizada + diff Git) com suporte a `--salvar-sprint <caminho>`.

## 4. Estrutura de Pastas
- `dados_reembolso/`
  - `00_Caixa_de_Entrada/` -> Documentos e demonstrativos aguardando triagem.
  - `01_Prontos_para_Envio/` -> Subpastas `<case_id>/` completas (`PRONTO_ENVIO`, `EM_ANALISE`, `PENDENCIA_OPERADORA`).
  - `02_Pendentes_Docs/` -> Subpastas `<case_id>/` com pendências (`PENDENTE_DOCS`, `PENDENTE_EXTRACAO_AGENTE`).
  - `03_Historico_Arquivado/` -> Casos `CONCLUIDO` por ano (`AAAA/`), `Demonstrativos/` conciliados e `Simulacoes/` (`SIMULACAO`).
  - `04_Relatorios_e_Controles/` -> `controle_reembolsos.xlsx`.
- `dados_referencia/` -> `dados-plano.json`, PDF da operadora, `trfsi_2026.csv`, `regras_planos_trfsi.json` e `plano_ativo.json`.

## 5. Fluxo Operacional do Fallback (`PENDENTE_EXTRACAO_AGENTE`)
Quando a chave `GEMINI_API_KEY` estiver ausente ou ocorrer erro de cota (`429`), os casos são copiados para `02_Pendentes_Docs/<case_id>/` com `status = "PENDENTE_EXTRACAO_AGENTE"`. Para resolvê-los:
1. Ler os documentos (PDFs/imagens/textos) presentes na pasta do caso.
2. Cruzar os procedimentos identificados com `dados_referencia/trfsi_2026.csv` e `dados_referencia/plano_ativo.json`.
3. Preencher os dados extraídos e validar contra `ManifestCaso` (`schemas.py`).
4. Persistir e rotear o caso via `reembolso_service.py` (atualizando status e movendo para a pasta correspondente).
5. Executar `gerar_relatorios.py` para atualizar `controle_reembolsos.xlsx`.

## 6. Comandos Padrão de Validação
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
.\.venv\Scripts\python.exe gerar_pacote_revisao.py
```
