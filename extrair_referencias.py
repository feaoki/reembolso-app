#!/usr/bin/env python3
"""
Extrator de tabelas e regras de referência (TRFSI) para cálculo de reembolso.

Lê dados_referencia/dados-plano.json, identifica o plano ativo padrão,
extrai do PDF da TRFSI:
  - dados_referencia/trfsi_2026.csv
  - dados_referencia/regras_planos_trfsi.json
  - dados_referencia/plano_ativo.json
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

from pypdf import PdfReader

DIR_REFERENCIA = Path("dados_referencia")
ARQUIVO_DADOS_PLANO = DIR_REFERENCIA / "dados-plano.json"
ARQUIVO_CSV_TRFSI = DIR_REFERENCIA / "trfsi_2026.csv"
ARQUIVO_REGRAS_PLANOS = DIR_REFERENCIA / "regras_planos_trfsi.json"
ARQUIVO_PLANO_ATIVO = DIR_REFERENCIA / "plano_ativo.json"

RE_INICIO_REGISTRO = re.compile(r"^(.+?)\s+(\d{2}\.\d{2}\.\d{4})(?:\s+(.*))?$")
RE_FIM_NUMEROS = re.compile(r"^(?:(.*?)\s+)?(\d+(?:[.,]\d+)?)\s+(\d+)\s+(\d+)\s*$")
RE_VIGENCIA = re.compile(
    r"Valores e Múltiplos vigentes no período de\s+(\d{2}/\d{2}/\d{4}\s+a\s+\d{2}/\d{2}/\d{4})",
    re.IGNORECASE,
)
RE_LINHA_PLANO = re.compile(
    r"^([A-Za-zÀ-ÿ0-9 ]+?)\s+R\$\s*([\d.,]+)\s+([\d.,]+)\s+([\d.,]+)\s+R\$\s*([\d.,]+)\s*$"
)


def parse_numero_br(texto: str) -> float:
    """Converte número no formato brasileiro (1.084,73 ou 4,05) para float."""
    limpo = texto.strip()
    if "," in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    return float(limpo)


def carregar_plano_padrao() -> tuple[str, dict[str, Any], Path]:
    """Lê dados-plano.json, valida plano_padrao ativo e localiza o PDF da tabela."""
    if not ARQUIVO_DADOS_PLANO.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {ARQUIVO_DADOS_PLANO}")

    dados = json.loads(ARQUIVO_DADOS_PLANO.read_text(encoding="utf-8"))
    operadora = dados.get("plano_padrao")
    planos = dados.get("planos", {})

    if not operadora or operadora not in planos:
        raise ValueError(f"plano_padrao inválido em {ARQUIVO_DADOS_PLANO}: {operadora}")

    cfg = planos[operadora]
    if not cfg.get("ativo", False):
        raise ValueError(f"O plano padrão '{operadora}' está marcado como ativo=false.")

    arquivo_tabela = cfg.get("arquivo_tabela")
    if not arquivo_tabela:
        raise ValueError(f"arquivo_tabela não definido para '{operadora}'.")

    pdf_path = DIR_REFERENCIA / arquivo_tabela
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF da tabela não encontrado: {pdf_path}")

    return operadora, cfg, pdf_path


def extrair_regras_planos(reader: PdfReader) -> dict[str, Any]:
    """Extrai vigência, teto de consulta, múltiplos e valor do CH por plano (pág. 3)."""
    texto_regras = ""
    for i in range(min(6, len(reader.pages))):
        txt = reader.pages[i].extract_text() or ""
        if "Valores e Múltiplos vigentes" in txt:
            texto_regras = txt
            break

    if not texto_regras:
        raise RuntimeError("Não foi possível localizar a tabela de Valores e Múltiplos no PDF.")

    m_vig = RE_VIGENCIA.search(texto_regras)
    vigencia = m_vig.group(1).strip() if m_vig else ""

    # Junta linhas quebradas como 'Premium R$ 1.084,73 \n 16,19 28,33 R$ 0,67'
    linhas_raw = [l.strip() for l in texto_regras.splitlines() if l.strip()]
    linhas_unidas: list[str] = []
    for l in linhas_raw:
        if RE_LINHA_PLANO.match(l):
            linhas_unidas.append(l)
        elif (
            linhas_unidas
            and "R$" in linhas_unidas[-1]
            and not RE_LINHA_PLANO.match(linhas_unidas[-1])
            and re.match(r"^[\d.,]+\s+[\d.,]+\s+R\$\s*[\d.,]+$", l)
        ):
            linhas_unidas[-1] = f"{linhas_unidas[-1]} {l}"
        else:
            linhas_unidas.append(l)

    planos_extraidos: dict[str, dict[str, Any]] = {}
    for l in linhas_unidas:
        m = RE_LINHA_PLANO.match(l)
        if not m:
            continue
        nome_plano = re.sub(r"\s+", " ", m.group(1)).strip()
        planos_extraidos[nome_plano] = {
            "vigencia": vigencia,
            "teto_consulta_medica": round(parse_numero_br(m.group(2)), 2),
            "multiplo_exame_terapia": round(parse_numero_br(m.group(3)), 2),
            "multiplo_internacao": round(parse_numero_br(m.group(4)), 2),
            "valor_ch": round(parse_numero_br(m.group(5)), 2),
        }

    if not planos_extraidos:
        raise RuntimeError("Nenhum plano extraído da tabela de Valores e Múltiplos.")

    return {
        "vigencia": vigencia,
        "planos": planos_extraidos,
    }


def extrair_tabela_trfsi(reader: PdfReader) -> list[dict[str, Any]]:
    """Extrai todos os procedimentos da TRFSI (páginas de tabela), tratando linhas quebradas."""
    registros: list[dict[str, Any]] = []
    atual: dict[str, Any] | None = None

    def tentar_fechar_registro(texto_cauda: str) -> bool:
        nonlocal atual
        if atual is None:
            return False
        m_fim = RE_FIM_NUMEROS.match(texto_cauda.strip())
        if not m_fim:
            return False
        desc_extra, qtd_ch_str, porte_str, aux_str = m_fim.groups()
        if desc_extra:
            atual["descricao_partes"].append(desc_extra.strip())
        descricao = re.sub(r"\s+", " ", " ".join(atual["descricao_partes"])).strip()
        qtd_ch = parse_numero_br(qtd_ch_str)
        qtd_ch_out: int | float = int(qtd_ch) if qtd_ch.is_integer() else qtd_ch
        registros.append(
            {
                "cobertura": re.sub(r"\s+", " ", atual["cobertura"]).strip(),
                "codigo": atual["codigo"],
                "descricao": descricao,
                "quantidade_ch": qtd_ch_out,
                "porte_anestesico": int(porte_str),
                "auxiliares": int(aux_str),
            }
        )
        atual = None
        return True

    for page_idx in range(6, len(reader.pages)):
        texto = reader.pages[page_idx].extract_text() or ""
        for raw_line in texto.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("COBERTURA ") or line.isdigit():
                continue

            m_ini = RE_INICIO_REGISTRO.match(line)
            if m_ini:
                # Novo procedimento encontrado
                cobertura, codigo, resto = m_ini.groups()
                atual = {
                    "cobertura": cobertura.strip(),
                    "codigo": codigo.strip(),
                    "descricao_partes": [],
                }
                if resto:
                    if not tentar_fechar_registro(resto):
                        atual["descricao_partes"].append(resto.strip())
            elif atual is not None:
                if not tentar_fechar_registro(line):
                    atual["descricao_partes"].append(line)

    return registros


def main() -> int:
    operadora, cfg_plano, pdf_path = carregar_plano_padrao()
    print(f"Operadora padrão ativa: {operadora} ({cfg_plano.get('nome_contrato')})")
    print(f"Lendo PDF: {pdf_path}")

    reader = PdfReader(str(pdf_path))
    regras = extrair_regras_planos(reader)
    registros = extrair_tabela_trfsi(reader)

    # Grava trfsi_2026.csv
    with ARQUIVO_CSV_TRFSI.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "cobertura",
                "codigo",
                "descricao",
                "quantidade_ch",
                "porte_anestesico",
                "auxiliares",
            ],
        )
        writer.writeheader()
        writer.writerows(registros)

    # Grava regras_planos_trfsi.json
    ARQUIVO_REGRAS_PLANOS.write_text(
        json.dumps(regras, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Cruza nome_tabela_referencia com regras_planos_trfsi.json
    nome_ref = cfg_plano["nome_tabela_referencia"]
    regra_plano = regras["planos"].get(nome_ref)
    if not regra_plano:
        # Busca case-insensitive como fallback
        for k, v in regras["planos"].items():
            if k.lower() == nome_ref.lower():
                regra_plano = v
                break
    if not regra_plano:
        raise KeyError(
            f"Tabela de referência '{nome_ref}' não encontrada em regras_planos_trfsi.json. "
            f"Disponíveis: {list(regras['planos'].keys())}"
        )

    plano_ativo = {
        "operadora": operadora,
        "nome_contrato": cfg_plano["nome_contrato"],
        "nome_tabela_referencia": nome_ref,
        "registro_produto": cfg_plano["registro_produto"],
        "vigencia": regra_plano["vigencia"],
        "valor_ch": regra_plano["valor_ch"],
        "multiplo_exame_terapia": regra_plano["multiplo_exame_terapia"],
        "multiplo_internacao": regra_plano["multiplo_internacao"],
        "teto_consulta_medica": regra_plano["teto_consulta_medica"],
    }
    ARQUIVO_PLANO_ATIVO.write_text(
        json.dumps(plano_ativo, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print(f"Extraídos {len(registros)} procedimentos -> {ARQUIVO_CSV_TRFSI}")
    print(f"Extraídos {len(regras['planos'])} planos -> {ARQUIVO_REGRAS_PLANOS}")
    print(f"Gerado plano ativo -> {ARQUIVO_PLANO_ATIVO}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
