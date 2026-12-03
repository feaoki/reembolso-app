# Controle e Automação de Reembolsos Médicos & IRPF

Sistema local em Python para organização documental, extração inteligente via **Google Gemini**, cálculo de estimativa pela tabela **TRFSI**, conciliação automática de demonstrativos mensais (com validação de checksum), controle operacional via painel **Streamlit** e geração de relatórios fiscais (**IRPF**) em Excel.

> **Privacidade por padrão:** Todos os documentos médicos, comprovantes, tabelas/regras do plano de saúde (`dados_referencia/`), pastas processadas (`dados_reembolso/`) e segredos (`.env`) estão isolados no `.gitignore` e nunca são enviados ao repositório.

---

## 1. Arquitetura do Projeto

O projeto segue uma **arquitetura desacoplada em camadas**, separando a regra de negócio da interface de usuário para permitir futura migração para **FastAPI + React** sem reescrever a lógica principal:

```text
reembolso-app/
├── GEMINI.md                     # Contrato de regras, segurança e schema do manifest.json
├── README.md                     # Documentação técnica e guia para humanos e IAs
├── requirements.txt              # Dependências Python
├── .env.example                  # Modelo de variáveis de ambiente
├── .gitignore                    # Bloqueia .env, dados_reembolso/, dados_referencia/, .venv/
│
├── extrair_referencias.py        # Extrai TRFSI (CSV) e regras de planos (JSON) do PDF da operadora
├── indexar_historico.py          # Indexação em lote de pastas históricas (Default Gemini + Fallback)
├── processar_caixa_entrada.py    # Orquestrador diário da 00_Caixa_de_Entrada/
├── conciliar_demonstrativos.py   # Parser de DemonstrativoReembolso_*.pdf + checksum + conciliação
├── gerar_relatorios.py           # Gera controle_reembolsos.xlsx (3 abas formatadas)
│
├── reembolso_service.py          # Camada de serviço pura (sem dependência de UI)
└── app.py                        # Painel interativo Streamlit (consome apenas reembolso_service.py)
```

### Camadas
1. **Camada de Referência (`dados_referencia/`)**:
   - `dados-plano.json`: define `plano_padrao` (ex.: `itau_saude`) e planos ativos/inativos.
   - `extrair_referencias.py` gera `trfsi_2026.csv`, `regras_planos_trfsi.json` e `plano_ativo.json` a partir do PDF oficial da operadora.
2. **Camada de Serviço (`reembolso_service.py`)**:
   - Python puro, sem imports de Streamlit. Expõe `listar_casos()`, `alterar_status()`, `registrar_protocolo()`, `anexar_documento_caso()`, `criar_novo_atendimento()`, `processar_demonstrativo()`, `executar_caixa_entrada()`, `obter_kpis()`, `obter_auditoria_trfsi()` e `obter_resumo_irpf_2026()`.
3. **Camada de Apresentação (`app.py`)**:
   - Interface web local em Streamlit com KPIs, barra lateral de uploads/ações, 7 abas operacionais e gestão detalhada por caso.

---

## 2. Fluxo de Trabalho (Workflow)

```mermaid
flowchart TD
    A["00_Caixa_de_Entrada/"] --> B{"Tipo de Arquivo?"}
    B -->|"DemonstrativoReembolso_*.pdf"| C["conciliar_demonstrativos.py"]
    C --> D{"Checksum 100% OK?"}
    D -->|"Sim"| E["Atualiza manifests para CONCLUIDO / Auto-cria sem match"]
    E --> F["Move PDF para 03_Historico_Arquivado/Demonstrativos/"]
    D -->|"Não"| G["Mantém na Caixa de Entrada e alerta"]

    B -->|"NF / Recibo / Comprovante / Subpasta"| H["Extração: Gemini (.env) ou Fallback"]
    H --> I["Cruza com trfsi_2026.csv + plano_ativo.json"]
    I --> J{"Documentação Completa?"}
    J -->|"Sim"| K["01_Prontos_para_Envio/<case_id>/"]
    J -->|"Não / Fallback"| L["02_Pendentes_Docs/<case_id>/"]

    E --> M["gerar_relatorios.py -> controle_reembolsos.xlsx"]
    K --> M
    L --> M
```

### Ciclo Operacional
1. **Triagem diária (`processar_caixa_entrada.py` ou Painel)**:
   - Novos atendimentos são classificados em `01_Prontos_para_Envio/` (completos) ou `02_Pendentes_Docs/` (faltando documento ou em `PENDENTE_EXTRACAO_AGENTE`).
2. **Envio ao Plano**:
   - No painel, informe o `Protocolo` e a `Data de Abertura`; o caso muda automaticamente para `EM_ANALISE`.
   - Orçamentos ou cálculos avulsos podem ser marcados como `SIMULACAO` (movidos para `03_Historico_Arquivado/Simulacoes/` e excluídos dos totais, auditoria e IRPF).
3. **Conciliação Mensal**:
   - Ao subir `DemonstrativoReembolso_*.pdf`, o parser por coordenadas de palavras (`pdfplumber`) extrai todas as linhas, valida a soma contra `VALOR TOTAL DO REEMBOLSO (R$)`, concilia sessões/protocolos e atualiza os casos para `CONCLUIDO` em `03_Historico_Arquivado/<ANO>/`.
4. **Relatórios (`controle_reembolsos.xlsx`)**:
   - Aba **`Controle_Geral`**: visão completa de todos os casos (exceto `SIMULACAO`), prazos e documentos faltantes.
   - Aba **`Auditoria_TRFSI`**: casos concluídos com valor pago abaixo da estimativa TRFSI ou com restrição manual (`PEG / Evento com Restrição Manual`).
   - Aba **`IRPF_2026`**: agrupamento por beneficiário, código IRPF (`10` PF / `21` PJ), CPF/CNPJ e prestador, com valor pago, reembolsado e dedutível.

---

## 3. Como Subir e Executar

### Pré-requisitos
- Python 3.11+ (testado em Python 3.13)
- Chave da API Gemini (`GEMINI_API_KEY`) opcional — o sistema opera com fallback automático se ausente ou em cota excedida (`429`).

### Instalação
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edite o arquivo .env e preencha sua GEMINI_API_KEY
```

### Configuração Inicial de Referências (quando houver novo PDF da operadora)
1. Coloque em `dados_referencia/` o arquivo `dados-plano.json` e o PDF da tabela da operadora.
2. Execute:
```powershell
.\.venv\Scripts\python.exe extrair_referencias.py
```

### Abrir o Painel Interativo (Streamlit)
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

### Comandos CLI Úteis
```powershell
# Processar Caixa de Entrada (modo padrão com Gemini + fallback automático)
.\.venv\Scripts\python.exe processar_caixa_entrada.py

# Processar Caixa de Entrada forçando modo fallback (sem chamar API)
.\.venv\Scripts\python.exe processar_caixa_entrada.py --fallback

# Conciliar demonstrativos manualmente
.\.venv\Scripts\python.exe conciliar_demonstrativos.py

# Regenerar planilha Excel manualmente
.\.venv\Scripts\python.exe gerar_relatorios.py

# Indexar pastas históricas (suporta --dry-run, --limit N e --fallback)
.\.venv\Scripts\python.exe indexar_historico.py --dry-run
```

---

## 4. Guia de Contexto para Agentes de IA (AI-Ready)

Se você é um agente de IA atuando neste repositório, siga estas diretrizes:

1. **Fonte de Verdade de Regras e Schema**: leia [GEMINI.md](file:///GEMINI.md) antes de qualquer alteração no formato de `manifest.json` ou na estrutura de `dados_reembolso/`.
2. **Invariantes de Segurança**:
   - Nunca apague ou sobrescreva arquivos originais em pastas históricas externas.
   - Nunca hardcode regras ou valores de plano (CH, múltiplos, tetos); leia sempre de `dados_referencia/plano_ativo.json` e `dados_referencia/trfsi_2026.csv`.
   - Todo caso em `01_Prontos_para_Envio/` ou `02_Pendentes_Docs/` deve residir em sua própria subpasta `<AAAA-MM-DD_Tipo_Prestador_Valor>/`, nunca na raiz.
3. **Arquitetura Desacoplada**:
   - Toda nova lógica de negócio, movimentação de pastas ou cálculo deve entrar em `reembolso_service.py` (Python puro, sem depender de `streamlit`).
   - `app.py` deve atuar apenas como camada de apresentação consumindo `reembolso_service.py`.
4. **Resiliência (Default + Fallback)**:
   - O motor padrão usa `google-genai` com `GEMINI_API_KEY` do `.env`. Caso ocorra erro `429` ou ausência de chave, o fluxo gera `manifest.json` parcial com `"status": "PENDENTE_EXTRACAO_AGENTE"` para leitura direta pelo agente via ferramentas multimodais.
5. **Exclusão de Simulações**:
   - Casos com `"status": "SIMULACAO"` ficam em `03_Historico_Arquivado/Simulacoes/` e devem ser excluídos de KPIs, `Controle_Geral`, `Auditoria_TRFSI` e `IRPF_2026`.
