# ADR 001 — Processamento Determinístico vs. LLM

## Contexto
O projeto lida com documentos não estruturados (notas fiscais, recibos, pedidos médicos) e com dados tabulares financeiros críticos (demonstrativos oficiais da operadora, cálculos pela tabela TRFSI e apuração dedutível para IRPF).

## Decisão
- Usar **LLM multimodal (`ai_harness.py`)** apenas para extração semântica de documentos não estruturados.
- Manter **100% determinísticos em Python puro** a extração da tabela TRFSI (`pypdf`), o parsing dos demonstrativos (`pdfplumber` por coordenadas + checksum contra o total do PDF), os cálculos de teto/CH, a derivação de `codigo_irpf` (`10`/`21`) e a consolidação fiscal em Excel.

## Consequências
- **Positivas:** zero alucinação em valores monetários, checksum verificável (`diff = R$ 0,00`), custo de API reduzido e execução instantânea/reprodutível na conciliação.
- **Negativas:** parsers de PDF exigem calibragem quando o layout da operadora muda (mitigado pelo alerta de checksum).
