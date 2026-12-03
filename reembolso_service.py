#!/usr/bin/env python3
"""
Camada de serviço desacoplada (Python puro, sem dependência de UI/Streamlit).

Fornece operações de leitura, movimentação, registro de protocolo, anexo de
documentos, triagem de novos atendimentos e conciliação de demonstrativos,
pronta para ser consumida tanto por app.py (Streamlit) quanto por uma futura
API FastAPI + React.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import conciliar_demonstrativos as cd
import gerar_relatorios as gr
import indexar_historico as ih
import processar_caixa_entrada as pce

DIR_DADOS = Path("dados_reembolso")
DIR_CAIXA = DIR_DADOS / "00_Caixa_de_Entrada"
DIR_PRONTOS = DIR_DADOS / "01_Prontos_para_Envio"
DIR_PENDENTES = DIR_DADOS / "02_Pendentes_Docs"
DIR_HISTORICO = DIR_DADOS / "03_Historico_Arquivado"
DIR_SIMULACOES = DIR_HISTORICO / "Simulacoes"
DIR_DEMONSTRATIVOS = DIR_HISTORICO / "Demonstrativos"
ARQUIVO_EXCEL = DIR_DADOS / "04_Relatorios_e_Controles" / "controle_reembolsos.xlsx"

STATUS_VALIDOS = [
    "PENDENTE_DOCS",
    "PRONTO_ENVIO",
    "EM_ANALISE",
    "PENDENCIA_OPERADORA",
    "CONCLUIDO",
    "LEGADO_SEM_PROTOCOLO",
    "PENDENTE_EXTRACAO_AGENTE",
    "SIMULACAO",
]

PASTAS_BUSCA = [DIR_PRONTOS, DIR_PENDENTES, DIR_HISTORICO]


def _normalizar_texto(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in norm if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", sem_acento.lower()).strip()


def _parse_data_br(texto: Optional[str]) -> Optional[datetime]:
    if not texto:
        return None
    try:
        return datetime.strptime(texto.strip(), "%d/%m/%Y")
    except ValueError:
        return None


def listar_casos() -> list[dict[str, Any]]:
    """
    Lê todos os manifest.json de 01_Prontos_para_Envio/, 02_Pendentes_Docs/
    e 03_Historico_Arquivado/ (incluindo Simulacoes/).
    """
    casos: list[dict[str, Any]] = []
    vistos: set[Path] = set()

    for raiz in PASTAS_BUSCA:
        if not raiz.is_dir():
            continue
        for mf in sorted(raiz.rglob("manifest.json")):
            res = mf.resolve()
            if res in vistos:
                continue
            vistos.add(res)
            data = json.loads(mf.read_text(encoding="utf-8"))
            data.setdefault("data_abertura", None)
            data.setdefault("valor_glosado", 0.0)
            data.setdefault("motivo_glosa", None)
            data.setdefault("documentos_encontrados", [])
            data.setdefault("documentos_faltantes", [])
            data["_pasta_caso"] = str(mf.parent)
            data["_caminho_manifest"] = str(mf)
            data["_pasta_origem_raiz"] = raiz.name
            casos.append(data)

    casos.sort(
        key=lambda c: _parse_data_br(c.get("data_atendimento")) or datetime.min,
        reverse=True,
    )
    return casos


def _encontrar_caso(case_id: str) -> dict[str, Any]:
    for c in listar_casos():
        if c.get("case_id") == case_id:
            return c
    raise KeyError(f"Caso não encontrado: {case_id}")


def _salvar_manifest(manifest_path: Path, data: dict[str, Any]) -> dict[str, Any]:
    limpo = {k: v for k, v in data.items() if not k.startswith("_")}
    ih.caminho_seguro(manifest_path).write_text(
        json.dumps(limpo, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return limpo


def _destino_para_status(novo_status: str, ano_calendario: int) -> Path:
    if novo_status in ("PRONTO_ENVIO", "EM_ANALISE", "PENDENCIA_OPERADORA"):
        return DIR_PRONTOS
    if novo_status in ("PENDENTE_DOCS", "PENDENTE_EXTRACAO_AGENTE"):
        return DIR_PENDENTES
    if novo_status == "SIMULACAO":
        return DIR_SIMULACOES
    ano = str(ano_calendario) if ano_calendario and int(ano_calendario) > 0 else "2026"
    return DIR_HISTORICO / ano


def _mover_pasta_caso(pasta_atual: Path, base_destino: Path, case_id: str) -> Path:
    base_destino.mkdir(parents=True, exist_ok=True)
    if pasta_atual.parent.resolve() == base_destino.resolve():
        return pasta_atual

    destino = base_destino / case_id
    if destino.exists():
        destino, _ = ih.resolver_destino_unico(base_destino, case_id)

    shutil.move(str(ih.caminho_seguro(pasta_atual)), str(ih.caminho_seguro(destino)))
    return destino


def alterar_status(
    case_id: str,
    novo_status: str,
    documentos_faltantes: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Atualiza o manifest.json, move fisicamente a subpasta do caso para o diretório
    correspondente ao novo status e regenera controle_reembolsos.xlsx.
    """
    if novo_status not in STATUS_VALIDOS:
        raise ValueError(f"Status inválido: {novo_status}")

    caso = _encontrar_caso(case_id)
    pasta_atual = Path(caso["_pasta_caso"])
    ano_cal = int(caso.get("ano_calendario") or 2026)

    caso["status"] = novo_status
    if documentos_faltantes is not None:
        caso["documentos_faltantes"] = list(documentos_faltantes)

    base_dest = _destino_para_status(novo_status, ano_cal)
    pasta_nova = _mover_pasta_caso(pasta_atual, base_dest, caso["case_id"])
    caso["case_id"] = pasta_nova.name

    salvo = _salvar_manifest(pasta_nova / "manifest.json", caso)
    gr.main()
    return salvo


def registrar_protocolo(
    case_id: str, protocolo: str, data_abertura: str
) -> dict[str, Any]:
    """
    Grava protocolo e data_abertura no manifest.json, altera status para EM_ANALISE
    (movendo para 01_Prontos_para_Envio/ se necessário) e atualiza o Excel.
    """
    prot = (protocolo or "").strip()
    dt_ab = (data_abertura or "").strip()
    if not prot:
        raise ValueError("Número de protocolo é obrigatório.")
    if not re.match(r"^\d{2}/\d{2}/\d{4}$", dt_ab):
        raise ValueError("Data de abertura deve estar no formato DD/MM/AAAA.")

    caso = _encontrar_caso(case_id)
    pasta_atual = Path(caso["_pasta_caso"])

    caso["protocolo"] = prot
    caso["data_abertura"] = dt_ab
    caso["status"] = "EM_ANALISE"

    pasta_nova = _mover_pasta_caso(pasta_atual, DIR_PRONTOS, caso["case_id"])
    caso["case_id"] = pasta_nova.name

    salvo = _salvar_manifest(pasta_nova / "manifest.json", caso)
    gr.main()
    return salvo


def _inferir_tipo_documento(nome_arquivo: str) -> Optional[str]:
    norm = _normalizar_texto(nome_arquivo)
    if any(k in norm for k in ("nota", "nf", "nfse", "recibo", "rps")):
        return "nota_fiscal"
    if any(k in norm for k in ("comprovante", "pix", "extrato", "fatura", "pagamento", "cartao")):
        return "comprovante_pagamento"
    if any(k in norm for k in ("pedido", "solicitacao", "encaminhamento", "relatorio", "receita")):
        return "pedido_medico"
    return None


def anexar_documento_caso(
    case_id: str,
    nome_arquivo: str,
    conteudo_bytes: bytes,
    revalidar: bool = True,
) -> dict[str, Any]:
    """
    Salva o novo arquivo dentro da subpasta do caso e, se revalidar=True,
    atualiza documentos_faltantes e move para 01_Prontos_para_Envio/ se completo.
    """
    caso = _encontrar_caso(case_id)
    pasta_atual = Path(caso["_pasta_caso"])
    nome_limpo = Path(nome_arquivo).name
    arq_destino = pasta_atual / nome_limpo

    ih.caminho_seguro(arq_destino).write_bytes(conteudo_bytes)

    encontrados = list(caso.get("documentos_encontrados") or [])
    if nome_limpo not in encontrados:
        encontrados.append(nome_limpo)
    caso["documentos_encontrados"] = encontrados

    if revalidar:
        faltantes = list(caso.get("documentos_faltantes") or [])
        tipo_inf = _inferir_tipo_documento(nome_limpo)
        if tipo_inf and tipo_inf in faltantes:
            faltantes = [f for f in faltantes if f != tipo_inf]
        caso["documentos_faltantes"] = faltantes

        if not faltantes and caso.get("status") == "PENDENTE_DOCS":
            caso["status"] = "PRONTO_ENVIO"
            pasta_atual = _mover_pasta_caso(pasta_atual, DIR_PRONTOS, caso["case_id"])
            caso["case_id"] = pasta_atual.name

    salvo = _salvar_manifest(pasta_atual / "manifest.json", caso)
    gr.main()
    return salvo


def criar_novo_atendimento(
    arquivos: list[tuple[str, bytes]], forcar_fallback: bool = False
) -> dict[str, Any]:
    """
    Salva os arquivos enviados em uma subpasta temporária na 00_Caixa_de_Entrada/
    e executa processar_caixa_entrada.py.
    """
    if not arquivos:
        raise ValueError("Nenhum arquivo enviado.")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    subpasta = DIR_CAIXA / f"upload_{stamp}"
    subpasta.mkdir(parents=True, exist_ok=True)

    for nome, conteudo in arquivos:
        nome_limpo = Path(nome).name
        ih.caminho_seguro(subpasta / nome_limpo).write_bytes(conteudo)

    return executar_caixa_entrada(forcar_fallback=forcar_fallback)


def processar_demonstrativo(nome_arquivo: str, conteudo_bytes: bytes) -> dict[str, Any]:
    """
    Salva o PDF na 00_Caixa_de_Entrada/, executa a conciliação e validação de checksum,
    arquiva os PDFs válidos em 03_Historico_Arquivado/Demonstrativos/ e atualiza o Excel.
    """
    DIR_CAIXA.mkdir(parents=True, exist_ok=True)
    nome_limpo = Path(nome_arquivo).name
    destino = DIR_CAIXA / nome_limpo
    ih.caminho_seguro(destino).write_bytes(conteudo_bytes)

    _, checksums = cd.extrair_linhas_demonstrativos(DIR_CAIXA)
    movidos, alertas = pce.processar_demonstrativos(DIR_CAIXA, DIR_DEMONSTRATIVOS)
    gr.main()

    return {
        "arquivo": nome_limpo,
        "checksums": checksums,
        "movidos": movidos,
        "alertas": alertas,
    }


def executar_caixa_entrada(forcar_fallback: bool = False) -> dict[str, Any]:
    """Executa o processamento completo de 00_Caixa_de_Entrada/ e retorna resumo estruturado."""
    DIR_CAIXA.mkdir(parents=True, exist_ok=True)
    pce.organizar_soltos_em_roteamento(DIR_PRONTOS)
    pce.organizar_soltos_em_roteamento(DIR_PENDENTES)
    movidos, alertas = pce.processar_demonstrativos(DIR_CAIXA, DIR_DEMONSTRATIVOS)
    resumo_novos = pce.processar_novos_atendimentos(DIR_CAIXA, forcar_fallback=forcar_fallback)
    gr.main()
    return {
        "demonstrativos_arquivados": movidos,
        "demonstrativos_alerta": alertas,
        **resumo_novos,
    }


def obter_kpis(casos: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    """Calcula KPIs consolidados desconsiderando casos com status SIMULACAO."""
    if casos is None:
        casos = listar_casos()

    validos = [c for c in casos if c.get("status") != "SIMULACAO"]
    validos_2026 = [c for c in validos if int(c.get("ano_calendario") or 0) == 2026]

    total_pago_2026 = round(sum(float(c.get("valor_pago") or 0.0) for c in validos_2026), 2)
    total_reembolsado = round(sum(float(c.get("valor_reembolsado") or 0.0) for c in validos), 2)
    estimativa_a_receber = round(
        sum(
            float(c.get("valor_reembolso_estimado_total") or 0.0)
            for c in validos
            if c.get("status") in ("PRONTO_ENVIO", "EM_ANALISE", "PENDENTE_DOCS", "PENDENCIA_OPERADORA")
        ),
        2,
    )
    qtd_prontos = sum(1 for c in validos if c.get("status") == "PRONTO_ENVIO")
    qtd_pendentes = sum(
        1 for c in validos if c.get("status") in ("PENDENTE_DOCS", "PENDENTE_EXTRACAO_AGENTE")
    )

    return {
        "total_pago_2026": total_pago_2026,
        "total_reembolsado": total_reembolsado,
        "estimativa_a_receber": estimativa_a_receber,
        "qtd_prontos": qtd_prontos,
        "qtd_pendentes": qtd_pendentes,
    }


def obter_auditoria_trfsi(casos: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
    """Retorna linhas de auditoria TRFSI (previsto vs. pago) excluindo SIMULACAO."""
    if casos is None:
        casos = listar_casos()

    linhas: list[dict[str, Any]] = []
    for c in casos:
        if c.get("status") != "CONCLUIDO":
            continue
        est_caso = float(c.get("valor_reembolso_estimado_total") or 0.0)
        reemb_caso = float(c.get("valor_reembolsado") or 0.0)
        motivo_caso = c.get("motivo_glosa") or ""
        tem_restricao = "restr" in motivo_caso.lower() or "manual" in motivo_caso.lower()
        abaixo_estimativa = est_caso > 0 and (reemb_caso + 0.01) < est_caso
        if not (abaixo_estimativa or tem_restricao):
            continue

        for p in c.get("procedimentos") or []:
            est_p = float(p.get("valor_reembolso_estimado") or 0.0)
            pago_p = float(p.get("valor_reembolsado") or 0.0)
            linhas.append(
                {
                    "Case ID": c.get("case_id"),
                    "Data": p.get("data_atendimento") or c.get("data_atendimento"),
                    "Beneficiário": c.get("beneficiario"),
                    "Protocolo": c.get("protocolo"),
                    "Prestador": c.get("prestador_nome"),
                    "Previsto (TRFSI)": p.get("descricao_trfsi") or "-",
                    "Pago (Operadora)": p.get("evento_pago_operadora") or "-",
                    "Motivo Glosa": p.get("motivo_glosa") or motivo_caso or "-",
                    "Estimativa TRFSI": est_p,
                    "Valor Reembolsado": pago_p,
                    "Diferença": round(est_p - pago_p, 2),
                }
            )
    return linhas


def obter_resumo_irpf_2026(casos: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
    """Retorna agrupamento IRPF 2026 excluindo SIMULACAO."""
    if casos is None:
        casos = listar_casos()

    grupos: dict[tuple[str, str, str, str], dict[str, float]] = defaultdict(
        lambda: {"pago": 0.0, "reembolsado": 0.0}
    )
    for c in casos:
        if c.get("status") == "SIMULACAO":
            continue
        if int(c.get("ano_calendario") or 0) != 2026:
            continue
        vp = float(c.get("valor_pago") or 0.0)
        vr = float(c.get("valor_reembolsado") or 0.0)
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

    linhas: list[dict[str, Any]] = []
    for (ben, cod, doc, nome), vals in sorted(grupos.items()):
        pago = round(vals["pago"], 2)
        reemb = round(vals["reembolsado"], 2)
        linhas.append(
            {
                "Beneficiário": ben,
                "Código IRPF": cod,
                "CPF/CNPJ": doc,
                "Prestador": nome,
                "Valor Pago": pago,
                "Valor Reembolsado": reemb,
                "Dedutível (Não Reembolsado)": round(max(0.0, pago - reemb), 2),
            }
        )
    return linhas
