# Projeto: Controle e Automação de Reembolsos Médicos e IRPF

## Objetivo
Organizar pastas de reembolsos médicos, indexar o histórico existente, controlar protocolos, monitorar pendências e gerar relatórios fiscais para o Imposto de Renda (IRPF).

## Regras de Segurança
1. Nunca apagar ou sobrescrever arquivos originais (PDFs, imagens, comprovantes).
2. Ao organizar pastas históricas existentes, sempre copiar os arquivos para a nova estrutura, mantendo a origem intacta até validação.
3. Apresentar o plano de execução antes de rodar qualquer script que manipule arquivos em lote.

## Estrutura de Pastas (`./dados_reembolso/`)
- `00_Caixa_de_Entrada/` -> Documentos soltos aguardando triagem (processados por `processar_caixa_entrada.py`).
- `01_Prontos_para_Envio/` -> Novos atendimentos completos (NF/recibo + comprovante + pedido médico quando aplicável), prontos para envio à operadora.
- `02_Pendentes_Docs/` -> Novos atendimentos com documentos faltantes ou em `PENDENTE_EXTRACAO_AGENTE`.
- `01_Pendentes/` -> Legado / aguardando documentos ou envio ao plano de saúde.
- `02_Em_Analise/` -> Enviados ao plano de saúde (com protocolo).
- `03_Historico_Arquivado/` -> Concluídos e histórico catalogado (por ano `AAAA/`), `Demonstrativos/` com `DemonstrativoReembolso_*.pdf` já conciliados e `Simulacoes/` para orçamentos e cálculos avulsos (`SIMULACAO`).
- `04_Relatorios_e_Controles/` -> Planilha `controle_reembolsos.xlsx` e relatórios Markdown (pendências e IRPF).

## Arquitetura do Painel (`reembolso_service.py` + `app.py`)
- `reembolso_service.py`: camada de serviço em Python puro (desacoplada de UI, pronta para futura migração FastAPI + React) com operações de listagem, mudança de status/movimentação física, registro de protocolo, anexo de documentos com revalidação, criação de novo atendimento e conciliação de demonstrativos.
- `app.py`: painel interativo em Streamlit consumindo exclusivamente `reembolso_service.py` (KPIs, upload de novos atendimentos e demonstrativos, abas operacionais, auditoria TRFSI, IRPF 2026 e gestão por caso).

## Fluxo Diário (`processar_caixa_entrada.py`)
1. `DemonstrativoReembolso_*.pdf` em `00_Caixa_de_Entrada/` -> executa `conciliar_demonstrativos.py`; com checksum 100% OK, move os PDFs para `03_Historico_Arquivado/Demonstrativos/`.
2. Novas notas fiscais, recibos, comprovantes ou subpastas -> extrai via `GEMINI_API_KEY` (`.env`) com fallback `PENDENTE_EXTRACAO_AGENTE`, cruza com `trfsi_2026.csv` + `plano_ativo.json` e roteia para `01_Prontos_para_Envio/` ou `02_Pendentes_Docs/`.
3. Ao final, executa `gerar_relatorios.py` para atualizar `04_Relatorios_e_Controles/controle_reembolsos.xlsx`.

## Arquivos de Referência (`./dados_referencia/`)
- `dados-plano.json` -> Configuração das operadoras/planos e definição do `plano_padrao`.
- `trfsi_2026.csv` -> Tabela de procedimentos TRFSI extraída do PDF da operadora ativa.
- `regras_planos_trfsi.json` -> Regras de vigência, CH, múltiplos e tetos por plano.
- `plano_ativo.json` -> Regras consolidadas do `plano_padrao` ativo, carregadas dinamicamente pelos scripts.

## Padrão do `manifest.json` (em cada pasta de caso)
- `case_id`: `AAAA-MM-DD_Tipo_Prestador_Valor`
- `ano_calendario`: int (ex: `2026`)
- `operadora`: identificador da operadora ativa (ex: `"itau_saude"`)
- `data_atendimento`: `DD/MM/AAAA`
- `data_pagamento`: `DD/MM/AAAA`
- `data_abertura`: `DD/MM/AAAA` ou `null` (data de abertura do protocolo na operadora)
- `data_reembolso`: `DD/MM/AAAA` ou `null` (Data Crédito no demonstrativo)
- `beneficiario`: nome do paciente (Titular ou Dependente)
- `prestador_nome`: razão social ou nome do profissional
- `prestador_documento`: CNPJ ou CPF (apenas números)
- `medico_responsavel`: nome e registro profissional (CRM/CRO/CREFITO) quando constar, ou `null`
- `codigo_irpf`: `"10"` (Médicos/Dentistas PF) ou `"21"` (Hospitais/Clínicas/Laboratórios PJ)
- `numero_nota_fiscal`: string
- `valor_pago`: float
- `valor_reembolsado`: float (0.0 se ainda não reembolsado)
- `valor_glosado`: float (0.0 se não houver glosa)
- `motivo_glosa`: string ou `null` (coluna Informações Glosa do demonstrativo)
- `valor_reembolso_estimado_total`: float (soma das estimativas TRFSI, limitada a `valor_pago`)
- `protocolo`: string ou `null`
- `status`: `PENDENTE_DOCS` | `PRONTO_ENVIO` | `EM_ANALISE` | `PENDENCIA_OPERADORA` | `CONCLUIDO` | `LEGADO_SEM_PROTOCOLO` | `PENDENTE_EXTRACAO_AGENTE` | `SIMULACAO` (orçamentos/cálculos avulsos excluídos de totais, IRPF e filas ativas)
- `procedimentos`: lista de objetos com `tipo_servico` (cobertura TRFSI), `codigo_trfsi`, `descricao_trfsi`, `quantidade_ch`, `valor_reembolso_estimado`, e após conciliação: `evento_pago_operadora`, `valor_reembolsado`, `valor_glosado`, `motivo_glosa` (preservando detalhamento por evento/sessão quando um protocolo agrupar múltiplos procedimentos)
- `documentos_encontrados`: lista de arquivos na pasta
- `documentos_faltantes`: lista (`nota_fiscal`, `comprovante_pagamento`, `pedido_medico`)