# Controle e Automação de Reembolsos Médicos & IRPF

Plataforma local em Python para **gestão documental de reembolsos médicos, auditoria determinística contra tabela referencial (TRFSI), conciliação financeira com checksum 100% e consolidação fiscal para IRPF**.

Combina um **AI Harness** resiliente (`ai_harness.py`) para extração multimodal via Google Gemini com um **núcleo determinístico** validado por Pydantic v2 (`schemas.py`) e desacoplado de interface (`reembolso_service.py` + `app.py`).

> **Privacidade por padrão:** Todos os documentos médicos, comprovantes, tabelas da operadora (`dados_referencia/`), pastas processadas (`dados_reembolso/`), `.env` e `revisao_sprint.md` estão isolados no `.gitignore` e nunca são versionados.

---

## 1. Problema Real e Solução

Gerenciar dezenas de reembolsos médicos por ano envolve cruzar notas fiscais, comprovantes de pagamento, pedidos médicos, múltiplos de tabela referencial da operadora (CH × múltiplo + teto de consulta), protocolos parciais, glosas e o informe anual de Imposto de Renda (código `10` PF vs. `21` PJ).

Este projeto automatiza o ciclo ponta a ponta:
1. **Extração inteligente com fallback:** lê PDFs e imagens via Gemini com autocorreção de schema e fallback automático para revisão assistida (`PENDENTE_EXTRACAO_AGENTE`).
2. **Auditoria TRFSI:** estima o reembolso esperado por procedimento usando regras dinâmicas extraídas do PDF da operadora (`plano_ativo.json` + `trfsi_2026.csv`).
3. **Conciliação mensal com checksum:** extrai demonstrativos oficiais com `pdfplumber`, valida a soma contra o total do PDF e detalha valores reembolsados e glosados por sessão/evento.
4. **Painel & Relatórios:** interface Streamlit para operação diária + planilha `controle_reembolsos.xlsx` (`Controle_Geral`, `Auditoria_TRFSI` e `IRPF_2026`).

---

## 2. Arquitetura (AI Harness + Domínio Determinístico)

```mermaid
flowchart LR
    A["Caixa de Entrada<br/>(PDFs, Imagens, Subpastas)"] --> B{"Tipo de Fluxo"}

    B -->|"Novos Atendimentos"| C["AI Harness (ai_harness.py)<br/>Gemini + Retry 503 +<br/>Loop Autocorreção Pydantic +<br/>Fast-Fail 429"]
    C --> D["Domínio Determinístico<br/>schemas.py (ManifestCaso) +<br/>reembolso_service.py"]

    B -->|"Demonstrativos Oficiais"| E["conciliar_demonstrativos.py<br/>pdfplumber (coordenadas) +<br/>Checksum 100% (diff = R$ 0,00)"]
    E --> D

    D --> F["Painel Interativo<br/>app.py (Streamlit)"]
    D --> G["Relatórios Fiscais<br/>gerar_relatorios.py -> Excel"]
```

### Por que AI Harness (Arquitetura Hexagonal + Motor Probabilístico)
LLMs são excelentes para interpretar documentos não estruturados (notas fiscais, pedidos médicos, recibos), mas **não devem calcular dinheiro, aplicar tetos contratuais ou validar integridade contábil**.

Seguindo princípios de **Arquitetura Hexagonal (Ports & Adapters)**:
- **O motor probabilístico (`ai_harness.py`) fica isolado na borda:** ele extrai fatos estruturados, sofre retry automático em indisponibilidade (`503`), passa por um **loop de autocorreção** quando o JSON viola o contrato `Pydantic v2` e falha rápido (`429`) para acionar fallback controlado.
- **O domínio determinístico (`schemas.py`, `reembolso_service.py`, `conciliar_demonstrativos.py`) detém as regras de negócio:** derivação de `codigo_irpf` (`10`/`21`) pelo tamanho do CPF/CNPJ, aplicação de teto `valor_reembolso_estimado_total <= valor_pago`, validação estrita de datas `DD/MM/AAAA` e checksum financeiro exato.

---

## 3. Casos Reais de Engenharia (Anonimizados)

1. **Tabelas sem bordas e perda silenciosa de sessões (`v0.1.0`):**
   - *Problema:* Na primeira versão do parser de demonstrativos, linhas próximas a quebras de página sem bordas inferiores eram ignoradas pelo `extract_tables()` padrão, fazendo protocolos de múltiplas sessões perderem 2 itens por arquivo.
   - *Solução:* Reescrita para agrupamento por coordenadas de palavras (`extract_words()`) calibrado pelo cabeçalho + **validação determinística de checksum** comparando a soma das linhas com o `VALOR TOTAL DO REEMBOLSO (R$)` do PDF (`diff = R$ 0,00` nos 7/7 PDFs).

2. **Contrato executável detectando bug oculto de calibragem (`Sprint 1 -> Sprint 2`):**
   - *Problema:* Ao introduzir o contrato `ManifestCaso` (Pydantic v2) e rodar a auditoria *read-only* anonimizada no Sprint 1, **19 de 34** registros falharam em `data_reembolso` porque o parser havia concatenado `data_abertura` + `data_credito` na mesma coluna.
   - *Solução:* No Sprint 2, a fronteira entre as colunas de data foi recalibrada pela primeira linha de dados e protegida por regra determinística de separação, elevando a base para **34/34 válidos (0 divergências)** e **7/7 PDFs com checksum OK**.

---

## 4. Como Executar Localmente

### Instalação
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Preencha GEMINI_API_KEY no arquivo .env (opcional; fallback funciona sem chave)
```

### Testes Automatizados (sem chamadas reais à API)
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -v
```

### Painel Interativo (Streamlit)
```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

### Esteira de Revisão Local
```powershell
.\.venv\Scripts\python.exe gerar_pacote_revisao.py
```

---

## 5. Roadmap Aberto
- **Sprint 3 (Planejado):** Classificação híbrida determinística + `eval_harness.py` (métricas de precisão/regressão em extração documental).
- **Evoluções Futuras:**
  - Fallback para LLM local via endpoint OpenAI-compatible antes de cair em revisão manual.
  - Coleta automatizada no Gmail com idempotência por `message_id` e lembretes no Calendar.
  - Migração da camada de apresentação para **FastAPI + React** reutilizando `reembolso_service.py` sem alterações de domínio.
  - Automação assistida no portal da operadora com *Human-in-the-Loop* (HITL).

---

## 6. Documentação Técnica
- [AGENTS.md](AGENTS.md) — Fonte única da verdade para governança de agentes e invariantes.
- [CHANGELOG.md](CHANGELOG.md) — Histórico de versões (`v0.1.0` a `v0.4.0`).
- [docs/arquitetura.md](docs/arquitetura.md) — Arquitetura Hexagonal, cascata de fallback e trade-offs.
- [docs/workflow_sdd.md](docs/workflow_sdd.md) — Fluxo *Spec-Driven Development* e revisão anonimizada.
- [docs/adr/](docs/adr/) — *Architecture Decision Records* (`001` a `004`).
- [docs/sprints/](docs/sprints/) — Histórico e evidências limpas dos sprints (`sprint_00` a `sprint_02`).
