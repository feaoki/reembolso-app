#!/usr/bin/env python3
"""
Conciliador de Demonstrativos de Reembolso (PDF) com os manifest.json arquivados.

- Extrai todas as linhas de DemonstrativoReembolso_*.pdf usando coordenadas de palavras
  do pdfplumber (recuperando linhas sem bordas em quebras de página).
- Valida checksum: soma de Valor Pago das linhas vs. VALOR TOTAL DO REEMBOLSO (R$).
- Cruza com os manifests em dados_reembolso/03_Historico_Arquivado/ e atualiza
  status, protocolo, datas, valores reembolsados/glosados e procedimentos[].
- Auto-cria pasta e manifest.json em 03_Historico_Arquivado/<ano_credito>/ para
  linhas do demonstrativo sem pasta correspondente (herdando CNPJ/CPF e codigo_irpf).
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Optional

import pdfplumber

sys.path.insert(0, str(Path.cwd()))
import indexar_historico as ih

DIR_CAIXA_ENTRADA = Path("dados_reembolso") / "00_Caixa_de_Entrada"
DIR_HISTORICO = Path("dados_reembolso") / "03_Historico_Arquivado"


def normalizar(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in norm if not unicodedata.combining(c))
    return re.sub(r"[^A-Z0-9\s]+", " ", sem_acento.upper()).strip()


def parse_valor_moeda(texto: str) -> float:
    if not texto:
        return 0.0
    m = re.search(r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})", texto)
    if not m:
        return 0.0
    return round(float(m.group(1).replace(".", "").replace(",", ".")), 2)


def parse_data_br(texto: Optional[str]) -> Optional[datetime]:
    if not texto:
        return None
    try:
        return datetime.strptime(texto.strip(), "%d/%m/%Y")
    except ValueError:
        return None


def agrupar_palavras_em_linhas(words: list[dict], tol_y: float = 3.5) -> list[list[dict]]:
    """Agrupa palavras extraídas do pdfplumber em linhas visuais ordenadas por Y e X."""
    if not words:
        return []
    ordenadas = sorted(words, key=lambda w: (w["top"], w["x0"]))
    linhas: list[list[dict]] = []
    atual: list[dict] = [ordenadas[0]]
    y_ref = ordenadas[0]["top"]

    for w in ordenadas[1:]:
        if abs(w["top"] - y_ref) <= tol_y:
            atual.append(w)
        else:
            linhas.append(sorted(atual, key=lambda x: x["x0"]))
            atual = [w]
            y_ref = w["top"]
    if atual:
        linhas.append(sorted(atual, key=lambda x: x["x0"]))
    return linhas


def detectar_limites_colunas(page) -> list[tuple[str, float, float]]:
    """Detecta os intervalos X das 11 colunas a partir do cabeçalho da página 1."""
    words = page.extract_words()
    linhas = agrupar_palavras_em_linhas(words)
    header_line = None
    for l in linhas:
        txt = " ".join(w["text"] for w in l)
        if "Beneficiário" in txt and "Protocolo" in txt and "Prestador" in txt:
            header_line = l
            break

    if not header_line:
        raise RuntimeError("Cabeçalho da tabela não encontrado na página 1 do demonstrativo.")

    def x_de(termo: str, minimo_x: float = 0.0) -> float:
        for w in header_line:
            if w["text"] == termo and w["x0"] >= minimo_x:
                return float(w["x0"]) - 3.0
        raise RuntimeError(f"Coluna '{termo}' não encontrada no cabeçalho.")

    x_ben = x_de("Beneficiário")
    x_ev = x_de("Evento", x_ben + 10)
    x_dt_at = x_de("Data", x_ev + 10) - 12.0
    x_prot = x_de("Protocolo", x_dt_at + 10) - 5.0
    x_dt_ab = x_de("Data", x_prot + 10) - 12.0
    x_dt_cr = x_de("Data", x_dt_ab + 10) - 12.0
    x_prest = x_de("Prestador", x_dt_cr + 10) - 5.0

    # Calibra colunas de datas, protocolo, prestador e valores pela primeira linha de dados
    x_rs: list[float] = []
    for l in linhas:
        rs_line = [w["x0"] for w in l if w["text"] == "R$" and w["x0"] > x_prot]
        datas_line = [w for w in l if re.match(r"^\d{2}/\d{2}/\d{4}$", w["text"])]
        if len(rs_line) >= 3 and len(datas_line) >= 3:
            x_rs = sorted(rs_line[:3])
            x_dt_at = float(datas_line[0]["x0"]) - 3.0
            x_prot = float(datas_line[0]["x1"]) + 3.0
            x_dt_ab = float(datas_line[1]["x0"]) - 3.0
            x_dt_cr = float(datas_line[2]["x0"]) - 3.0
            x_prest = float(datas_line[2]["x1"]) + 3.0
            break

    if len(x_rs) == 3:
        x_vap = float(x_rs[0]) - 3.0
        x_vpg = float(x_rs[1]) - 3.0
        x_vgl = float(x_rs[2]) - 3.0
    else:
        x_vap = x_de("Valor", x_prest + 10) - 25.0
        x_vpg = x_de("Valor", x_vap + 25) - 25.0
        x_vgl = x_de("Valor", x_vpg + 25) - 25.0
    x_glosa = x_de("Informações", x_vgl + 10) - 5.0

    limites = [
        ("beneficiario", 0.0, x_ev),
        ("evento", x_ev, x_dt_at),
        ("data_atendimento", x_dt_at, x_prot),
        ("protocolo", x_prot, x_dt_ab),
        ("data_abertura", x_dt_ab, x_dt_cr),
        ("data_credito", x_dt_cr, x_prest),
        ("prestador", x_prest, x_vap),
        ("valor_apresentado", x_vap, x_vpg),
        ("valor_pago", x_vpg, x_vgl),
        ("valor_glosado", x_vgl, x_glosa),
        ("motivo_glosa", x_glosa, 9999.0),
    ]
    return limites


def atribuir_coluna(x0: float, limites: list[tuple[str, float, float]]) -> str:
    for nome, ini, fim in limites:
        if ini <= x0 < fim:
            return nome
    return limites[-1][0]


def extrair_linhas_demonstrativos(
    dir_entrada: Path = DIR_CAIXA_ENTRADA,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extrai todas as linhas de DemonstrativoReembolso_*.pdf e valida checksum por arquivo."""
    pdfs = sorted(dir_entrada.glob("DemonstrativoReembolso_*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"Nenhum DemonstrativoReembolso_*.pdf encontrado em {dir_entrada}")

    todos_registros: list[dict[str, Any]] = []
    checksums: list[dict[str, Any]] = []

    for pdf_path in pdfs:
        registros_pdf: list[dict[str, Any]] = []
        texto_completo = ""

        with pdfplumber.open(pdf_path) as pdf:
            limites = detectar_limites_colunas(pdf.pages[0])

            for page_idx, page in enumerate(pdf.pages, 1):
                txt_pg = page.extract_text() or ""
                texto_completo += "\n" + txt_pg
                words = page.extract_words()
                if not words:
                    continue

                linhas = agrupar_palavras_em_linhas(words)
                em_dados = False
                for l in linhas:
                    linha_txt = " ".join(w["text"] for w in l)

                    if "DADOS DO CÁLCULO" in linha_txt:
                        em_dados = True
                        continue
                    if not em_dados:
                        continue
                    if (
                        "Beneficiário" in linha_txt and "Protocolo" in linha_txt
                    ) or "Atendimento Abertura Crédito" in linha_txt or "Apresentado Pago Glosado" in linha_txt:
                        continue
                    if (
                        "www.itausaude.com.br" in linha_txt
                        or "Central de Atendimento" in linha_txt
                        or "POR079" in linha_txt
                        or linha_txt.startswith("VALOR TOTAL DO REEMBOLSO")
                    ):
                        break

                    cols: dict[str, list[str]] = defaultdict(list)
                    for w in l:
                        col = atribuir_coluna(w["x0"], limites)
                        cols[col].append(w["text"])

                    dt_atend = " ".join(cols["data_atendimento"]).strip()
                    prot = " ".join(cols["protocolo"]).strip()

                    if re.match(r"^\d{2}/\d{2}/\d{4}$", dt_atend) and prot.isdigit():
                        dt_abertura_val = " ".join(cols["data_abertura"]).strip() or None
                        dt_credito_val = " ".join(cols["data_credito"]).strip() or None
                        if not dt_abertura_val and dt_credito_val:
                            m_duas = re.match(
                                r"^(\d{2}/\d{2}/\d{4})\s+(\d{2}/\d{2}/\d{4})$",
                                dt_credito_val,
                            )
                            if m_duas:
                                dt_abertura_val, dt_credito_val = m_duas.groups()

                        registros_pdf.append(
                            {
                                "arquivo_origem": pdf_path.name,
                                "pagina": page_idx,
                                "beneficiario": " ".join(cols["beneficiario"]).strip(),
                                "evento": " ".join(cols["evento"]).strip(),
                                "data_atendimento": dt_atend,
                                "protocolo": prot,
                                "data_abertura": dt_abertura_val,
                                "data_credito": dt_credito_val,
                                "prestador": " ".join(cols["prestador"]).strip(),
                                "valor_apresentado": parse_valor_moeda(" ".join(cols["valor_apresentado"])),
                                "valor_pago": parse_valor_moeda(" ".join(cols["valor_pago"])),
                                "valor_glosado": parse_valor_moeda(" ".join(cols["valor_glosado"])),
                                "motivo_glosa": " ".join(cols["motivo_glosa"]).strip(),
                            }
                        )
                    elif registros_pdf:
                        # Linha de continuação (quebra de texto em Beneficiário, Evento, Prestador ou Glosa)
                        ult = registros_pdf[-1]
                        for campo in ("beneficiario", "evento", "prestador", "motivo_glosa"):
                            extra = " ".join(cols[campo]).strip()
                            if extra:
                                ult[campo] = f"{ult[campo]} {extra}".strip() if ult[campo] else extra

        # Limpa espaços e motivo_glosa vazio
        for r in registros_pdf:
            for k in ("beneficiario", "evento", "prestador", "motivo_glosa"):
                r[k] = re.sub(r"\s+", " ", r[k]).strip()
            if not r["motivo_glosa"]:
                r["motivo_glosa"] = None

        m_tot = re.search(r"VALOR TOTAL DO REEMBOLSO\s*\(R\$\)\s*([\d.,]+)", texto_completo)
        total_pdf = parse_valor_moeda(m_tot.group(1)) if m_tot else 0.0
        soma_extraida = round(sum(r["valor_pago"] for r in registros_pdf), 2)
        diff = round(soma_extraida - total_pdf, 2)
        checksums.append(
            {
                "arquivo": pdf_path.name,
                "linhas": len(registros_pdf),
                "soma_extraida": soma_extraida,
                "total_pdf": total_pdf,
                "diferenca": diff,
                "ok": abs(diff) < 0.01,
            }
        )
        todos_registros.extend(registros_pdf)

    return todos_registros, checksums


def carregar_manifests(dir_hist: Path = DIR_HISTORICO) -> list[dict[str, Any]]:
    casos: list[dict[str, Any]] = []
    for mf in sorted(dir_hist.rglob("manifest.json")):
        data = json.loads(mf.read_text(encoding="utf-8"))
        data.setdefault("data_abertura", None)
        data.setdefault("valor_glosado", 0.0)
        data.setdefault("motivo_glosa", None)
        casos.append({"path": mf, "data": data})
    return casos


def score_match_caso(row: dict[str, Any], manifest: dict[str, Any]) -> float:
    vp_man = float(manifest.get("valor_pago", 0.0))
    vp_row = float(row["valor_apresentado"])
    if vp_man <= 0 and vp_row > 0:
        return 0.0

    dt_row = parse_data_br(row["data_atendimento"])
    dt_atend = parse_data_br(manifest.get("data_atendimento"))
    dt_pag = parse_data_br(manifest.get("data_pagamento"))
    if dt_row and manifest.get("ano_calendario"):
        if dt_row.year != int(manifest["ano_calendario"]):
            return 0.0

    diffs = [abs((dt_row - d).days) for d in (dt_atend, dt_pag) if dt_row and d]
    min_diff = min(diffs) if diffs else 999
    if min_diff > 45:
        return 0.0

    score = 0.0
    if min_diff == 0:
        score += 0.45
    elif min_diff <= 5:
        score += 0.35
    elif min_diff <= 15:
        score += 0.20

    prest_row = normalizar(row["prestador"])
    prest_man = normalizar(manifest.get("prestador_nome", ""))
    med_man = normalizar(manifest.get("medico_responsavel") or "")
    sim_prest = max(
        SequenceMatcher(None, prest_row, prest_man).ratio(),
        SequenceMatcher(None, prest_row, med_man).ratio() if med_man else 0.0,
    )
    if prest_row and (prest_row in prest_man or prest_row in med_man):
        sim_prest = max(sim_prest, 0.90)
    score += 0.35 * sim_prest

    valor_bate = vp_man > 0 and abs(vp_man - vp_row) < 0.05
    if valor_bate:
        score += 0.25

    ben_row = normalizar(row["beneficiario"])
    ben_man = normalizar(manifest.get("beneficiario", ""))
    if ben_row and ben_man:
        if ben_row.split()[0] == ben_man.split()[0]:
            score += 0.10
        elif not (valor_bate and sim_prest >= 0.70 and min_diff <= 5):
            return 0.0

    return score


def atualizar_procedimentos_manifest(
    manifest: dict[str, Any], rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Atualiza procedimentos[] preservando o detalhamento por evento/sessão."""
    orig_procs = manifest.get("procedimentos", []) or []

    # Caso 1: protocolo de múltiplas sessões (ex: 10 sessões de fisio)
    if len(rows) > 1 and (
        len(orig_procs) == 1 or len({p.get("codigo_trfsi") for p in orig_procs}) == 1
    ):
        base = orig_procs[0]
        est_total_caso = float(manifest.get("valor_reembolso_estimado_total", 0.0))
        if est_total_caso <= 0:
            est_total_caso = float(base.get("valor_reembolso_estimado", 0.0))
        est_unit = round(est_total_caso / len(rows), 2)

        novos: list[dict[str, Any]] = []
        for idx, r in enumerate(rows):
            est_item = (
                round(est_total_caso - est_unit * (len(rows) - 1), 2)
                if idx == len(rows) - 1
                else est_unit
            )
            novos.append(
                {
                    "tipo_servico": base.get("tipo_servico"),
                    "codigo_trfsi": base.get("codigo_trfsi"),
                    "descricao_trfsi": base.get("descricao_trfsi"),
                    "quantidade": 1,
                    "quantidade_ch": base.get("quantidade_ch", 0),
                    "valor_reembolso_estimado": est_item,
                    "data_atendimento": r["data_atendimento"],
                    "evento_pago_operadora": r["evento"],
                    "valor_reembolsado": r["valor_pago"],
                    "valor_glosado": r["valor_glosado"],
                    "motivo_glosa": r["motivo_glosa"],
                }
            )
        return novos

    if len(rows) == 1 and len(orig_procs) == 1:
        r = rows[0]
        p = dict(orig_procs[0])
        p["evento_pago_operadora"] = r["evento"]
        p["valor_reembolsado"] = r["valor_pago"]
        p["valor_glosado"] = r["valor_glosado"]
        p["motivo_glosa"] = r["motivo_glosa"]
        return [p]

    novos = []
    for r in rows:
        ev_norm = normalizar(r["evento"])
        melhor_p: Optional[dict[str, Any]] = None
        melhor_sim = 0.0
        for p in orig_procs:
            desc_norm = normalizar(p.get("descricao_trfsi") or "")
            sim = SequenceMatcher(None, ev_norm, desc_norm).ratio()
            if sim > melhor_sim:
                melhor_sim = sim
                melhor_p = p

        base_p = melhor_p if (melhor_p and melhor_sim >= 0.45) else {}
        novos.append(
            {
                "tipo_servico": base_p.get("tipo_servico"),
                "codigo_trfsi": base_p.get("codigo_trfsi"),
                "descricao_trfsi": base_p.get("descricao_trfsi"),
                "quantidade": 1,
                "quantidade_ch": base_p.get("quantidade_ch", 0),
                "valor_reembolso_estimado": float(base_p.get("valor_reembolso_estimado", 0.0)),
                "data_atendimento": r["data_atendimento"],
                "evento_pago_operadora": r["evento"],
                "valor_reembolsado": r["valor_pago"],
                "valor_glosado": r["valor_glosado"],
                "motivo_glosa": r["motivo_glosa"],
            }
        )
    return novos


def inferir_doc_e_irpf_prestador(
    prestador_nome: str, casos: list[dict[str, Any]]
) -> tuple[str, str]:
    """Herda prestador_documento e codigo_irpf de outros manifests do mesmo prestador."""
    alvo = normalizar(prestador_nome)
    melhor_doc = ""
    melhor_irpf = "21"
    melhor_sim = 0.0

    for c in casos:
        d = c["data"]
        doc = str(d.get("prestador_documento") or "").strip()
        if not doc:
            continue
        nome_c = normalizar(d.get("prestador_nome") or "")
        sim = SequenceMatcher(None, alvo, nome_c).ratio()
        if alvo in nome_c or nome_c in alvo:
            sim = max(sim, 0.90)
        if sim > melhor_sim and sim >= 0.65:
            melhor_sim = sim
            melhor_doc = doc
            melhor_irpf = str(d.get("codigo_irpf") or "21")

    return melhor_doc, melhor_irpf


def criar_caso_via_demonstrativo(
    row: dict[str, Any],
    casos_existentes: list[dict[str, Any]],
    tabela_trfsi: list[dict[str, Any]],
    plano_ativo: dict[str, Any],
) -> tuple[Path, dict[str, Any]]:
    """Cria pasta e manifest.json para linha do demonstrativo sem pasta prévia."""
    dt_cred = parse_data_br(row.get("data_credito")) or parse_data_br(row["data_atendimento"])
    ano_cal = dt_cred.year if dt_cred else 2026

    ev_norm = normalizar(row["evento"])
    if "CONSULTA" in ev_norm:
        tipo_atend = "Consulta"
        tipo_trfsi = "CONSULTA MEDICA"
    elif "TERAPIA" in ev_norm or "FISIATR" in ev_norm or "FONO" in ev_norm:
        tipo_atend = "Terapia"
        tipo_trfsi = "TERAPIA"
    else:
        tipo_atend = "Exame"
        tipo_trfsi = "EXAME"

    procs_est, est_total = ih.casar_procedimentos_trfsi(
        [
            ih.ProcedimentoIdentificado(
                tipo_servico=tipo_trfsi,
                descricao_busca=row["evento"],
                quantidade=1,
            )
        ],
        tabela_trfsi,
        plano_ativo,
        row["valor_apresentado"],
    )
    proc_item = procs_est[0] if procs_est else {}
    proc_item["evento_pago_operadora"] = row["evento"]
    proc_item["valor_reembolsado"] = row["valor_pago"]
    proc_item["valor_glosado"] = row["valor_glosado"]
    proc_item["motivo_glosa"] = row["motivo_glosa"]

    doc_prest, cod_irpf = inferir_doc_e_irpf_prestador(row["prestador"], casos_existentes)

    data_iso = ih.formatar_data_iso(row["data_atendimento"], "")
    prest_slug = ih.sanitizar_slug(row["prestador"], max_len=32)
    case_id_base = f"{data_iso}_{tipo_atend}_{prest_slug}_{row['valor_apresentado']:.2f}"
    pasta_ano = DIR_HISTORICO / str(ano_cal)
    pasta_destino, case_id_final = ih.resolver_destino_unico(pasta_ano, case_id_base)
    pasta_destino.mkdir(parents=True, exist_ok=True)

    manifest = {
        "case_id": case_id_final,
        "ano_calendario": ano_cal,
        "operadora": plano_ativo["operadora"],
        "data_atendimento": row["data_atendimento"],
        "data_pagamento": row["data_atendimento"],
        "data_abertura": row["data_abertura"],
        "data_reembolso": row["data_credito"],
        "beneficiario": row["beneficiario"].title(),
        "prestador_nome": row["prestador"],
        "prestador_documento": doc_prest,
        "medico_responsavel": None,
        "codigo_irpf": cod_irpf,
        "numero_nota_fiscal": "",
        "valor_pago": round(float(row["valor_apresentado"]), 2),
        "valor_reembolsado": round(float(row["valor_pago"]), 2),
        "valor_glosado": round(float(row["valor_glosado"]), 2),
        "motivo_glosa": row["motivo_glosa"],
        "valor_reembolso_estimado_total": est_total,
        "protocolo": row["protocolo"],
        "status": "CONCLUIDO",
        "procedimentos": [proc_item],
        "documentos_encontrados": [],
        "documentos_faltantes": ["Nota Fiscal / Recibo (importado via demonstrativo)"],
        "origem_historica": f"Importado via {row['arquivo_origem']}",
    }

    (pasta_destino / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return pasta_destino, manifest


def main() -> int:
    linhas, checksums = extrair_linhas_demonstrativos()
    print("=== CHECKSUM DOS DEMONSTRATIVOS ===")
    for ck in checksums:
        flag = "OK" if ck["ok"] else f"ALERTA (diff={ck['diferenca']:+.2f})"
        print(
            f"  [{flag}] {ck['arquivo']}: {ck['linhas']} linha(s) | "
            f"Soma Pago=R$ {ck['soma_extraida']:.2f} | Total PDF=R$ {ck['total_pdf']:.2f}"
        )

    casos = carregar_manifests()
    plano_ativo = ih.carregar_plano_ativo()
    tabela_trfsi = ih.carregar_tabela_trfsi()

    por_protocolo: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in casos:
        prot = c["data"].get("protocolo")
        if prot:
            por_protocolo[str(prot).strip()].append(c)

    matches_por_manifest: dict[Path, list[dict[str, Any]]] = defaultdict(list)
    pendente_segundo_passo: list[dict[str, Any]] = []
    prot_prest_para_manifest: dict[tuple[str, str], Path] = {}

    for row in linhas:
        prot = row["protocolo"].strip()
        dt_row = parse_data_br(row["data_atendimento"])
        candidatos_prot = [
            c
            for c in por_protocolo.get(prot, [])
            if not dt_row or dt_row.year == int(c["data"].get("ano_calendario") or dt_row.year)
        ]

        if len(candidatos_prot) == 1:
            c_unico = candidatos_prot[0]
            melhor_geral = None
            melhor_sc = 0.0
            for c in casos:
                sc = score_match_caso(row, c["data"])
                if sc > melhor_sc:
                    melhor_sc = sc
                    melhor_geral = c
            if melhor_geral is not None and melhor_geral["path"] != c_unico["path"] and melhor_sc >= 0.85:
                matches_por_manifest[melhor_geral["path"]].append(row)
                prot_prest_para_manifest[(prot, normalizar(row["prestador"]))] = melhor_geral["path"]
            else:
                matches_por_manifest[c_unico["path"]].append(row)
                prot_prest_para_manifest[(prot, normalizar(row["prestador"]))] = c_unico["path"]
            continue

        pool = candidatos_prot if candidatos_prot else casos
        melhor_caso = None
        melhor_score = 0.0
        for c in pool:
            sc = score_match_caso(row, c["data"])
            if sc > melhor_score:
                melhor_score = sc
                melhor_caso = c

        if melhor_caso is not None and melhor_score >= 0.60:
            matches_por_manifest[melhor_caso["path"]].append(row)
            prot_prest_para_manifest[(prot, normalizar(row["prestador"]))] = melhor_caso["path"]
        else:
            pendente_segundo_passo.append(row)

    sem_match: list[dict[str, Any]] = []
    for row in pendente_segundo_passo:
        chave = (row["protocolo"].strip(), normalizar(row["prestador"]))
        if chave in prot_prest_para_manifest:
            matches_por_manifest[prot_prest_para_manifest[chave]].append(row)
        else:
            sem_match.append(row)

    print("\n=== CONCILIAÇÃO ===")
    conciliados = 0
    for c in casos:
        mf_path: Path = c["path"]
        data: dict[str, Any] = c["data"]
        rows_caso = matches_por_manifest.get(mf_path)

        if rows_caso:
            soma_pago = round(sum(r["valor_pago"] for r in rows_caso), 2)
            soma_glosado = round(sum(r["valor_glosado"] for r in rows_caso), 2)
            motivos = list(dict.fromkeys(r["motivo_glosa"] for r in rows_caso if r["motivo_glosa"]))
            datas_abertura = [r["data_abertura"] for r in rows_caso if r["data_abertura"]]
            datas_credito = [r["data_credito"] for r in rows_caso if r["data_credito"]]

            data["protocolo"] = rows_caso[0]["protocolo"]
            data["data_abertura"] = datas_abertura[0] if datas_abertura else data.get("data_abertura")
            data["data_reembolso"] = datas_credito[-1] if datas_credito else data.get("data_reembolso")
            data["valor_reembolsado"] = soma_pago
            data["valor_glosado"] = soma_glosado
            data["motivo_glosa"] = " | ".join(motivos) if motivos else None
            data["status"] = "CONCLUIDO"
            data["procedimentos"] = atualizar_procedimentos_manifest(data, rows_caso)
            conciliados += 1

            print(
                f"  [CONCILIADO] {data['case_id']} | Prot={data['protocolo']} | "
                f"Itens={len(rows_caso)} | Reembolsado=R$ {soma_pago:.2f} | "
                f"Glosado=R$ {soma_glosado:.2f}"
            )

        mf_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    criados = 0
    if sem_match:
        print("\n=== AUTO-CRIAÇÃO DE CASOS SEM MATCH ===")
        for row in sem_match:
            pasta_nova, man_novo = criar_caso_via_demonstrativo(
                row, casos, tabela_trfsi, plano_ativo
            )
            criados += 1
            print(
                f"  [CRIADO] {pasta_nova} | Prot={man_novo['protocolo']} | "
                f"CNPJ={man_novo['prestador_documento'] or 'N/A'} | "
                f"Pago=R$ {man_novo['valor_pago']:.2f} | Reemb=R$ {man_novo['valor_reembolsado']:.2f}"
            )

    print(
        f"\nResumo final: {conciliados} caso(s) conciliado(s), "
        f"{criados} caso(s) auto-criado(s) via demonstrativo."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
