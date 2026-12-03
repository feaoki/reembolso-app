#!/usr/bin/env python3
"""
Gerador de relatórios e controles em Excel (controle_reembolsos.xlsx).

Lê todos os manifest.json em dados_reembolso/03_Historico_Arquivado/ e gera
dados_reembolso/04_Relatorios_e_Controles/controle_reembolsos.xlsx com 3 abas:
  1. Controle_Geral
  2. Auditoria_TRFSI
  3. IRPF_2026
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

DIR_HISTORICO = Path("dados_reembolso") / "03_Historico_Arquivado"
PASTAS_CASOS = [
    Path("dados_reembolso") / "01_Prontos_para_Envio",
    Path("dados_reembolso") / "02_Pendentes_Docs",
    Path("dados_reembolso") / "01_Pendentes",
    Path("dados_reembolso") / "02_Em_Analise",
    DIR_HISTORICO,
]
ARQUIVO_SAIDA = Path("dados_reembolso") / "04_Relatorios_e_Controles" / "controle_reembolsos.xlsx"

FONT_HEADER = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
FILL_HEADER = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
FILL_ZEBRA = PatternFill(start_color="F5F8FC", end_color="F5F8FC", fill_type="solid")
FILL_TOTAL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
FONT_TOTAL = Font(name="Calibri", size=11, bold=True)
FONT_BODY = Font(name="Calibri", size=10)
BORDER_THIN = Border(
    left=Side(style="thin", color="D9D9D9"),
    right=Side(style="thin", color="D9D9D9"),
    top=Side(style="thin", color="D9D9D9"),
    bottom=Side(style="thin", color="D9D9D9"),
)
FMT_MOEDA = 'R$ #,##0.00'


def parse_data_br(texto: Optional[str]) -> Optional[datetime]:
    if not texto:
        return None
    try:
        return datetime.strptime(texto.strip(), "%d/%m/%Y")
    except ValueError:
        return None


def carregar_manifests(pastas: list[Path] = PASTAS_CASOS) -> list[dict[str, Any]]:
    casos: list[dict[str, Any]] = []
    vistos: set[Path] = set()
    for pasta in pastas:
        if not pasta.is_dir():
            continue
        for mf in sorted(pasta.rglob("manifest.json")):
            res = mf.resolve()
            if res in vistos:
                continue
            vistos.add(res)
            casos.append(json.loads(mf.read_text(encoding="utf-8")))
    return casos


def estilizar_aba(ws, headers: list[str], col_moeda: set[int]) -> None:
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.font = FONT_HEADER
        cell.fill = FILL_HEADER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER_THIN
    ws.row_dimensions[1].height = 28
    ws.freeze_panes = "A2"

    for row_idx in range(2, ws.max_row + 1):
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.font = FONT_BODY
            cell.border = BORDER_THIN
            if row_idx % 2 == 1:
                cell.fill = FILL_ZEBRA
            if col_idx in col_moeda:
                cell.number_format = FMT_MOEDA
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(vertical="center", wrap_text=True)

    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{ws.max_row}"


def ajustar_larguras(ws, max_width: int = 48) -> None:
    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        maior = 10
        for row_idx in range(1, ws.max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is None:
                continue
            s = str(val)
            if s.startswith("="):
                s = "R$ 999.999,99"
            maior = max(maior, len(s))
        ws.column_dimensions[col_letter].width = min(maior + 4, max_width)


def adicionar_linha_total(ws, label_col: int, sum_cols: list[int]) -> None:
    ultima = ws.max_row
    total_row = ultima + 1
    ws.cell(row=total_row, column=label_col, value="TOTAL").font = FONT_TOTAL
    for col_idx in range(1, ws.max_column + 1):
        cell = ws.cell(row=total_row, column=col_idx)
        cell.fill = FILL_TOTAL
        cell.font = FONT_TOTAL
        cell.border = BORDER_THIN
        if col_idx in sum_cols:
            col_l = get_column_letter(col_idx)
            cell.value = f"=SUM({col_l}2:{col_l}{ultima})"
            cell.number_format = FMT_MOEDA
            cell.alignment = Alignment(horizontal="right", vertical="center")


def preencher_controle_geral(wb: Workbook, casos: list[dict[str, Any]]) -> None:
    ws = wb.active
    ws.title = "Controle_Geral"
    headers = [
        "Ano",
        "Data Atendimento",
        "Data Abertura",
        "Data Crédito",
        "Prazo (Dias)",
        "Beneficiário",
        "Operadora",
        "Prestador",
        "Médico Responsável",
        "Tipo de Serviço",
        "Status",
        "Protocolo",
        "Valor Pago",
        "Estimativa TRFSI",
        "Valor Reembolsado",
        "Valor Glosado",
        "Diferença (Est. - Reemb.)",
        "Documentos Faltantes",
    ]
    ws.append(headers)

    casos_ord = sorted(
        casos,
        key=lambda c: parse_data_br(c.get("data_atendimento")) or datetime.min,
    )

    for c in casos_ord:
        if c.get("status") == "SIMULACAO":
            continue
        dt_ab = parse_data_br(c.get("data_abertura"))
        dt_cr = parse_data_br(c.get("data_reembolso"))
        prazo = (dt_cr - dt_ab).days if (dt_ab and dt_cr) else None

        procs = c.get("procedimentos") or []
        tipos = sorted({p.get("tipo_servico") for p in procs if p.get("tipo_servico")})
        tipo_str = ", ".join(tipos) if tipos else "-"

        vp = float(c.get("valor_pago", 0.0))
        est = float(c.get("valor_reembolso_estimado_total", 0.0))
        vr = float(c.get("valor_reembolsado", 0.0))
        vg = float(c.get("valor_glosado", 0.0))
        dif = round(est - vr, 2)
        docs_falt = ", ".join(c.get("documentos_faltantes") or [])

        ws.append(
            [
                int(c.get("ano_calendario") or 0),
                c.get("data_atendimento") or "",
                c.get("data_abertura") or "",
                c.get("data_reembolso") or "",
                prazo,
                c.get("beneficiario") or "",
                c.get("operadora") or "",
                c.get("prestador_nome") or "",
                c.get("medico_responsavel") or "",
                tipo_str,
                c.get("status") or "",
                c.get("protocolo") or "",
                vp,
                est,
                vr,
                vg,
                dif,
                docs_falt,
            ]
        )

    estilizar_aba(ws, headers, col_moeda={13, 14, 15, 16, 17})
    adicionar_linha_total(ws, label_col=1, sum_cols=[13, 14, 15, 16, 17])
    ajustar_larguras(ws)


def preencher_auditoria_trfsi(wb: Workbook, casos: list[dict[str, Any]]) -> None:
    ws = wb.create_sheet(title="Auditoria_TRFSI")
    headers = [
        "Case ID",
        "Data Atendimento",
        "Beneficiário",
        "Protocolo",
        "Prestador",
        "Descrição TRFSI (Previsto)",
        "Evento Pago Operadora (Pago)",
        "Motivo Glosa",
        "Estimativa TRFSI",
        "Valor Pago Operadora",
        "Diferença (Previsto - Pago)",
    ]
    ws.append(headers)

    for c in casos:
        if c.get("status") != "CONCLUIDO":
            continue

        est_caso = float(c.get("valor_reembolso_estimado_total", 0.0))
        reemb_caso = float(c.get("valor_reembolsado", 0.0))
        motivo_caso = c.get("motivo_glosa") or ""
        tem_restricao = "restr" in motivo_caso.lower() or "manual" in motivo_caso.lower()
        abaixo_estimativa = est_caso > 0 and (reemb_caso + 0.01) < est_caso

        if not (abaixo_estimativa or tem_restricao):
            continue

        procs = c.get("procedimentos") or []
        if not procs:
            continue

        for p in procs:
            est_p = float(p.get("valor_reembolso_estimado", 0.0))
            pago_p = float(p.get("valor_reembolsado", 0.0))
            dif_p = round(est_p - pago_p, 2)
            ws.append(
                [
                    c.get("case_id") or "",
                    p.get("data_atendimento") or c.get("data_atendimento") or "",
                    c.get("beneficiario") or "",
                    c.get("protocolo") or "",
                    c.get("prestador_nome") or "",
                    p.get("descricao_trfsi") or "-",
                    p.get("evento_pago_operadora") or "-",
                    p.get("motivo_glosa") or motivo_caso or "-",
                    est_p,
                    pago_p,
                    dif_p,
                ]
            )

    estilizar_aba(ws, headers, col_moeda={9, 10, 11})
    if ws.max_row >= 2:
        adicionar_linha_total(ws, label_col=1, sum_cols=[9, 10, 11])
    ajustar_larguras(ws, max_width=52)


def preencher_irpf_2026(wb: Workbook, casos: list[dict[str, Any]]) -> None:
    ws = wb.create_sheet(title="IRPF_2026")
    headers = [
        "Beneficiário",
        "Código IRPF",
        "CPF/CNPJ Prestador",
        "Nome / Razão Social Prestador",
        "Valor Apresentado / Pago",
        "Valor Reembolsado",
        "Valor Não Reembolsado (Dedutível)",
    ]
    ws.append(headers)

    grupos: dict[tuple[str, str, str, str], dict[str, float]] = defaultdict(
        lambda: {"pago": 0.0, "reembolsado": 0.0}
    )

    for c in casos:
        if c.get("status") == "SIMULACAO":
            continue
        if int(c.get("ano_calendario") or 0) != 2026:
            continue
        vp = float(c.get("valor_pago", 0.0))
        vr = float(c.get("valor_reembolsado", 0.0))
        if vp <= 0 and vr <= 0:
            continue

        chave = (
            (c.get("beneficiario") or "").upper(),
            str(c.get("codigo_irpf") or "21"),
            str(c.get("prestador_documento") or ""),
            (c.get("prestador_nome") or "").upper(),
        )
        grupos[chave]["pago"] += vp
        grupos[chave]["reembolsado"] += vr

    for (ben, cod, doc, nome), vals in sorted(grupos.items()):
        pago = round(vals["pago"], 2)
        reemb = round(vals["reembolsado"], 2)
        nao_reemb = round(max(0.0, pago - reemb), 2)
        ws.append([ben, cod, doc, nome, pago, reemb, nao_reemb])

    estilizar_aba(ws, headers, col_moeda={5, 6, 7})
    if ws.max_row >= 2:
        adicionar_linha_total(ws, label_col=1, sum_cols=[5, 6, 7])
    ajustar_larguras(ws, max_width=50)


def main() -> int:
    casos = carregar_manifests()
    if not casos:
        print("Nenhum manifest.json encontrado.")
        return 1

    wb = Workbook()
    preencher_controle_geral(wb, casos)
    preencher_auditoria_trfsi(wb, casos)
    preencher_irpf_2026(wb, casos)

    ARQUIVO_SAIDA.parent.mkdir(parents=True, exist_ok=True)
    wb.save(ARQUIVO_SAIDA)
    print(f"Planilha gerada com sucesso: {ARQUIVO_SAIDA}")
    print(f"  - Controle_Geral: {wb['Controle_Geral'].max_row - 2} caso(s)")
    print(f"  - Auditoria_TRFSI: {max(0, wb['Auditoria_TRFSI'].max_row - 2)} linha(s) de auditoria")
    print(f"  - IRPF_2026: {max(0, wb['IRPF_2026'].max_row - 2)} agrupamento(s) prestador/beneficiário")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
