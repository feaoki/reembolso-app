#!/usr/bin/env python3
"""
Indexador de histórico de reembolsos médicos.

Percorre as pastas históricas configuradas, extrai metadados dos documentos
(PDFs, imagens e textos) usando google-genai (gemini-2.5-flash), copia os
arquivos originais sem alterá-los para ./dados_reembolso/03_Historico_Arquivado/<ANO>/<case_id>/
e gera o arquivo manifest.json conforme o padrão definido em GEMINI.md.
"""

from __future__ import annotations

import argparse
import csv
import json
import mimetypes
import os
import re
import shutil
import sys
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Configurações padrão
# ---------------------------------------------------------------------------

ORIGENS_PADRAO: list[tuple[Path, str]] = [
    (Path(r"C:\Users\user\OneDrive\Documentos\pessoal\Marina\reembolsos"), "Marina"),
    (Path(r"C:\Users\user\OneDrive\Documentos\pessoal\reembolsos"), "Titular"),
]

DESTINO_BASE = Path("dados_reembolso") / "03_Historico_Arquivado"
ARQUIVO_PLANO_ATIVO = Path("dados_referencia") / "plano_ativo.json"
ARQUIVO_CSV_TRFSI = Path("dados_referencia") / "trfsi_2026.csv"
MODELOS_GEMINI = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.7-flash"]

EXTENSOES_MULTIMODAL = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
EXTENSOES_TEXTO = {".txt", ".csv", ".md"}
LIMITE_INLINE_BYTES = 4 * 1024 * 1024  # 4 MB; acima disso usa Files API


# ---------------------------------------------------------------------------
# Schema Pydantic para saída estruturada do Gemini
# ---------------------------------------------------------------------------

StatusCaso = Literal[
    "PENDENTE_DOCS",
    "PRONTO_ENVIO",
    "EM_ANALISE",
    "PENDENCIA_OPERADORA",
    "CONCLUIDO",
    "LEGADO_SEM_PROTOCOLO",
]

DocFaltante = Literal["nota_fiscal", "comprovante_pagamento", "pedido_medico"]

TipoServicoTRFSI = Literal[
    "AMBULATORIAL",
    "CONSULTA MEDICA",
    "CONSULTA NAO MEDICA",
    "DESPESA HOSPITALAR",
    "EXAME",
    "HM (PACIENTE INTERNADO)",
    "REMOÇÃO",
    "TERAPIA",
]


class ProcedimentoIdentificado(BaseModel):
    tipo_servico: TipoServicoTRFSI = Field(
        description=(
            "Cobertura alinhada à TRFSI: CONSULTA MEDICA, CONSULTA NAO MEDICA, "
            "EXAME, TERAPIA, AMBULATORIAL, HM (PACIENTE INTERNADO), DESPESA HOSPITALAR ou REMOÇÃO."
        )
    )
    descricao_busca: str = Field(
        description=(
            "Nome padronizado do procedimento/consulta/exame em português para busca na TRFSI "
            "(ex: 'CONSULTA EM PEDIATRIA', 'SESSAO DE FISIOTERAPIA', 'RESSONANCIA MAGNETICA', 'ULTRASSONOGRAFIA')."
        )
    )
    quantidade: int = Field(default=1, description="Quantidade de sessões/exames/consultas (mínimo 1).")


class DadosExtraidosGemini(BaseModel):
    tipo_atendimento: str = Field(
        description=(
            "Categoria curta sem acentos para compor o case_id "
            "(ex: Consulta, Exame, Cirurgia, Fisioterapia, Odontologia, Fonoaudiologia)."
        )
    )
    ano_calendario: int = Field(description="Ano do atendimento/pagamento (ex: 2026).")
    data_atendimento: str = Field(description="Data do atendimento no formato DD/MM/AAAA.")
    data_pagamento: Optional[str] = Field(
        default=None,
        description="Data do pagamento no formato DD/MM/AAAA, ou null se não identificada.",
    )
    data_reembolso: Optional[str] = Field(
        default=None,
        description="Data do crédito de reembolso no formato DD/MM/AAAA, ou null se não houver.",
    )
    beneficiario: str = Field(description="Nome completo do paciente (Titular ou Dependente).")
    prestador_nome: str = Field(description="Razão social ou nome do profissional de saúde.")
    prestador_documento: str = Field(
        description="CNPJ ou CPF do prestador contendo apenas dígitos (sem pontuação). String vazia se ausente."
    )
    medico_responsavel: Optional[str] = Field(
        default=None,
        description="Nome do médico/profissional responsável e registro (CRM/CRO/CREFITO) quando constar, ou null.",
    )
    codigo_irpf: Literal["10", "21"] = Field(
        description='"10" para Médicos/Dentistas/Psicólogos/Fisioterapeutas PF (CPF) ou "21" para Hospitais/Clínicas/Laboratórios PJ (CNPJ).'
    )
    numero_nota_fiscal: str = Field(
        description="Número da Nota Fiscal ou Recibo. String vazia se não encontrada."
    )
    valor_pago: float = Field(description="Valor total pago pelo atendimento/exame em reais (float).")
    valor_reembolsado: float = Field(
        default=0.0,
        description="Valor efetivamente reembolsado pelo plano de saúde (0.0 se ainda não reembolsado).",
    )
    protocolo: Optional[str] = Field(
        default=None,
        description="Número de protocolo do pedido de reembolso na operadora, ou null se não houver.",
    )
    status: StatusCaso = Field(
        description=(
            "Status do caso: CONCLUIDO (se há evidência de reembolso concluído/pago), "
            "EM_ANALISE (se há protocolo enviado mas sem conclusão), "
            "PENDENCIA_OPERADORA (se houve negativa/complemento pendente), "
            "PENDENTE_DOCS (se faltam documentos essenciais), "
            "PRONTO_ENVIO (se completo mas sem protocolo), "
            "LEGADO_SEM_PROTOCOLO (caso antigo sem protocolo identificável)."
        )
    )
    documentos_faltantes: list[DocFaltante] = Field(
        default_factory=list,
        description="Lista dentre: nota_fiscal, comprovante_pagamento, pedido_medico (apenas quando aplicável e ausente).",
    )
    procedimentos_identificados: list[ProcedimentoIdentificado] = Field(
        default_factory=list,
        description="Lista de procedimentos, consultas, exames ou terapias identificados nos documentos.",
    )


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------

def carregar_env_local(env_path: Path = Path(".env")) -> None:
    """Carrega variáveis de um .env local usando python-dotenv."""
    load_dotenv(dotenv_path=env_path, override=False)


def sanitizar_slug(texto: str, max_len: int = 40) -> str:
    """Remove acentos e caracteres inválidos para nomes de pasta no Windows."""
    norm = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in norm if not unicodedata.combining(c))
    limpo = re.sub(r"[^A-Za-z0-9]+", "_", sem_acento).strip("_")
    return limpo[:max_len] or "Desconhecido"


def formatar_data_iso(data_br: str, fallback_nome_pasta: str) -> str:
    """Converte DD/MM/AAAA para AAAA-MM-DD; usa o prefixo da pasta como fallback."""
    match = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", (data_br or "").strip())
    if match:
        dia, mes, ano = match.groups()
        return f"{ano}-{mes}-{dia}"
    match_pasta = re.match(r"^(\d{4})[_-](\d{2})[_-](\d{2})", fallback_nome_pasta)
    if match_pasta:
        return f"{match_pasta.group(1)}-{match_pasta.group(2)}-{match_pasta.group(3)}"
    return "0000-00-00"


def montar_case_id(dados: DadosExtraidosGemini, nome_pasta_origem: str) -> str:
    """Gera case_id no padrão AAAA-MM-DD_Tipo_Prestador_Valor."""
    data_iso = formatar_data_iso(dados.data_atendimento, nome_pasta_origem)
    tipo = sanitizar_slug(dados.tipo_atendimento, max_len=20)
    prestador = sanitizar_slug(dados.prestador_nome, max_len=32)
    valor = f"{dados.valor_pago:.2f}"
    return f"{data_iso}_{tipo}_{prestador}_{valor}"


def descobrir_pastas_caso(origens: list[tuple[Path, str]]) -> list[dict]:
    """
    Descobre pastas de casos nas origens configuradas.
    Trata a subpasta 'antigos/' de pessoal/reembolsos expandindo seus filhos como casos.
    """
    casos: list[dict] = []
    for raiz, dica_origem in origens:
        if not raiz.is_dir():
            print(f"[AVISO] Origem não encontrada: {raiz}", file=sys.stderr)
            continue

        for item in sorted(raiz.iterdir()):
            if not item.is_dir():
                continue

            if item.name.lower() == "antigos":
                for sub in sorted(item.iterdir()):
                    if sub.is_dir():
                        arquivos = sorted(p for p in sub.rglob("*") if p.is_file())
                        if arquivos:
                            casos.append(
                                {
                                    "pasta_origem": sub,
                                    "dica_beneficiario": dica_origem,
                                    "arquivos": arquivos,
                                }
                            )
            else:
                arquivos = sorted(p for p in item.rglob("*") if p.is_file())
                if arquivos:
                    casos.append(
                        {
                            "pasta_origem": item,
                            "dica_beneficiario": dica_origem,
                            "arquivos": arquivos,
                        }
                    )
    return casos


def preparar_partes_gemini(
    client: genai.Client,
    arquivos: list[Path],
    pasta_origem: Path,
    dica_beneficiario: str,
) -> tuple[list, list[str]]:
    """Prepara os conteúdos multimodais para o Gemini e retorna lista de arquivos enviados via Files API."""
    relativos = [str(a.relative_to(pasta_origem)).replace("\\", "/") for a in arquivos]
    prompt = (
        "Você é um especialista em organização de reembolsos médicos e declaração de IRPF no Brasil.\n"
        "Analise TODOS os documentos desta pasta de reembolso e extraia os dados estruturados.\n\n"
        f"Contexto da pasta de origem: {pasta_origem.name}\n"
        f"Dica de origem/beneficiário: {dica_beneficiario} (use o nome real completo se constar nos documentos)\n"
        f"Arquivos presentes na pasta: {json.dumps(relativos, ensure_ascii=False)}\n\n"
        "Regras de extração:\n"
        "- Extraia CNPJ ou CPF do prestador apenas com dígitos (14 ou 11 dígitos).\n"
        "- Use codigo_irpf = '10' se o prestador for pessoa física (CPF) ou '21' se for pessoa jurídica (CNPJ).\n"
        "- Informe valor_pago como float (ex: 450.0). Se houver múltiplas notas complementares no mesmo caso, some ou informe o valor principal conforme os documentos.\n"
        "- Se houver demonstrativo de reembolso ou comprovante de crédito do plano, preencha valor_reembolsado e data_reembolso.\n"
        "- Se houver número de protocolo do plano (CarePlus, Porto, Itaú, Bradesco, etc.), preencha protocolo.\n"
        "- Extraia medico_responsavel (nome do profissional e registro CRM/CRO/CREFITO) quando constar nos documentos.\n"
        "- Em procedimentos_identificados, liste cada procedimento, consulta, exame ou sessão de terapia realizado, "
        "classificando tipo_servico exatamente conforme as coberturas TRFSI "
        "(CONSULTA MEDICA, CONSULTA NAO MEDICA, EXAME, TERAPIA, AMBULATORIAL, HM (PACIENTE INTERNADO), DESPESA HOSPITALAR, REMOÇÃO) "
        "e fornecendo descricao_busca em português claro para cruzamento com a tabela TRFSI.\n"
        "- Para datas, use estritamente DD/MM/AAAA.\n"
    )

    conteudos: list = [prompt]
    arquivos_uploaded: list[str] = []

    for arq in arquivos:
        ext = arq.suffix.lower()
        rel = str(arq.relative_to(pasta_origem)).replace("\\", "/")

        if ext in EXTENSOES_TEXTO:
            texto = arq.read_text(encoding="utf-8", errors="ignore")[:15000]
            conteudos.append(f"\n--- Conteúdo de {rel} ---\n{texto}")
            continue

        if ext not in EXTENSOES_MULTIMODAL:
            continue

        mime, _ = mimetypes.guess_type(str(arq))
        if not mime:
            mime = "application/pdf" if ext == ".pdf" else "image/jpeg"

        tamanho = arq.stat().st_size
        conteudos.append(f"\n[Arquivo: {rel}]")
        if tamanho <= LIMITE_INLINE_BYTES:
            conteudos.append(
                types.Part.from_bytes(data=arq.read_bytes(), mime_type=mime)
            )
        else:
            uploaded = client.files.upload(file=str(arq), config={"mime_type": mime})
            arquivos_uploaded.append(uploaded.name)
            conteudos.append(uploaded)

    return conteudos, arquivos_uploaded


def eh_erro_temporario(exc: Exception) -> bool:
    """Identifica erros temporários de servidor/demanda (503 / UNAVAILABLE)."""
    if isinstance(exc, genai_errors.APIError) and getattr(exc, "code", None) in (500, 502, 503, 504):
        return True
    msg = str(exc).lower()
    return "503" in msg or "unavailable" in msg or "high demand" in msg


def extrair_dados_caso(
    client: genai.Client,
    arquivos: list[Path],
    pasta_origem: Path,
    dica_beneficiario: str,
) -> DadosExtraidosGemini:
    """Chama Gemini Flash com saída estruturada, retry em 503 e fallback de versão do modelo."""
    conteudos, uploaded_names = preparar_partes_gemini(
        client, arquivos, pasta_origem, dica_beneficiario
    )
    ultimo_erro: Optional[Exception] = None
    try:
        for modelo in MODELOS_GEMINI:
            for tentativa in range(2):
                try:
                    response = client.models.generate_content(
                        model=modelo,
                        contents=conteudos,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=DadosExtraidosGemini,
                            temperature=0.1,
                        ),
                    )
                    return DadosExtraidosGemini.model_validate_json(response.text)
                except Exception as exc:
                    ultimo_erro = exc
                    if eh_erro_cota(exc):
                        raise
                    if eh_erro_temporario(exc):
                        if tentativa == 0:
                            time.sleep(2)
                            continue
                        print(f"  [AVISO] Modelo {modelo} indisponível (503); tentando próximo modelo...")
                        break
                    raise
        assert ultimo_erro is not None
        raise ultimo_erro
    finally:
        for fname in uploaded_names:
            try:
                client.files.delete(name=fname)
            except Exception:
                pass


def resolver_destino_unico(base_ano: Path, case_id: str) -> tuple[Path, str]:
    """Garante que não haja sobrescrita de pastas caso dois casos gerem o mesmo case_id."""
    candidato = base_ano / case_id
    if not candidato.exists():
        return candidato, case_id

    sufixo = 2
    while True:
        novo_id = f"{case_id}_{sufixo}"
        candidato = base_ano / novo_id
        if not candidato.exists():
            return candidato, novo_id
        sufixo += 1


def caminho_seguro(p: Path) -> Path:
    """No Windows, aplica prefixo \\\\?\\ para suportar caminhos acima de 260 caracteres."""
    resolved = p.resolve()
    if os.name == "nt":
        s = str(resolved)
        if not s.startswith("\\\\?\\"):
            return Path("\\\\?\\" + s)
    return resolved


def copiar_arquivos_preservando_origem(
    arquivos: list[Path], pasta_origem: Path, pasta_destino: Path
) -> list[str]:
    """Copia arquivos para a pasta de destino preservando estrutura relativa interna."""
    caminho_seguro(pasta_destino).mkdir(parents=True, exist_ok=True)
    copiados: list[str] = []
    for arq in arquivos:
        rel = arq.relative_to(pasta_origem)
        destino_arq = pasta_destino / rel
        destino_seguro = caminho_seguro(destino_arq)
        destino_seguro.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(caminho_seguro(arq), destino_seguro)
        copiados.append(str(rel).replace("\\", "/"))
    return copiados


def eh_erro_cota(exc: Exception) -> bool:
    """Identifica erros de limite de cota / rate limit (HTTP 429 / RESOURCE_EXHAUSTED)."""
    if isinstance(exc, genai_errors.APIError) and getattr(exc, "code", None) == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "resource_exhausted" in msg or "quota" in msg


def extrair_metadados_pasta_fallback(
    pasta_origem: Path, dica_beneficiario: str
) -> tuple[str, int, str]:
    """Deriva case_id, ano_calendario e data_atendimento a partir do nome da pasta."""
    nome = pasta_origem.name
    match = re.match(r"^(\d{4})[_-](\d{2})[_-](\d{2})(?:[_-](.+))?$", nome)
    if match:
        ano_str, mes, dia, resto = match.groups()
        ano = int(ano_str)
        data_br = f"{dia}/{mes}/{ano_str}"
        slug_resto = sanitizar_slug(resto or "Caso", max_len=50)
        case_id = f"{ano_str}-{mes}-{dia}_{slug_resto}"
        return case_id, ano, data_br

    slug = sanitizar_slug(nome, max_len=60)
    return f"0000-00-00_{slug}", 0, ""


def normalizar_texto_busca(texto: str) -> str:
    """Remove acentos, pontuação e normaliza para maiúsculas."""
    norm = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in norm if not unicodedata.combining(c))
    return re.sub(r"[^A-Z0-9\s]+", " ", sem_acento.upper()).strip()


def carregar_plano_ativo(caminho: Path = ARQUIVO_PLANO_ATIVO) -> dict[str, Any]:
    """Carrega dinamicamente as regras do plano ativo a partir de dados_referencia/plano_ativo.json."""
    if not caminho.is_file():
        raise FileNotFoundError(
            f"Arquivo de plano ativo não encontrado: {caminho}. Execute extrair_referencias.py primeiro."
        )
    return json.loads(caminho.read_text(encoding="utf-8"))


def carregar_tabela_trfsi(caminho: Path = ARQUIVO_CSV_TRFSI) -> list[dict[str, Any]]:
    """Carrega a tabela TRFSI extraída em CSV para cruzamento de procedimentos."""
    if not caminho.is_file():
        raise FileNotFoundError(
            f"Tabela TRFSI não encontrada: {caminho}. Execute extrair_referencias.py primeiro."
        )
    registros: list[dict[str, Any]] = []
    with caminho.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            row["quantidade_ch"] = float(row["quantidade_ch"])
            row["descricao_norm"] = normalizar_texto_busca(row["descricao"])
            row["cobertura_norm"] = normalizar_texto_busca(row["cobertura"])
            registros.append(row)
    return registros


def calcular_reembolso_procedimento(
    cobertura: str,
    quantidade_ch: float,
    quantidade: int,
    plano_ativo: dict[str, Any],
) -> float:
    """Calcula o reembolso estimado de um procedimento com base em plano_ativo.json."""
    valor_ch = float(plano_ativo["valor_ch"])
    mult_exame = float(plano_ativo["multiplo_exame_terapia"])
    mult_int = float(plano_ativo["multiplo_internacao"])
    teto_consulta = float(plano_ativo["teto_consulta_medica"])

    cob_norm = normalizar_texto_busca(cobertura)
    if cob_norm == "CONSULTA MEDICA":
        unitario = min(quantidade_ch * valor_ch * mult_exame, teto_consulta)
    elif cob_norm in ("HM PACIENTE INTERNADO", "DESPESA HOSPITALAR", "REMOCAO"):
        unitario = quantidade_ch * valor_ch * mult_int
    else:
        unitario = quantidade_ch * valor_ch * mult_exame

    return round(unitario * max(1, quantidade), 2)


def casar_procedimentos_trfsi(
    procedimentos_identificados: list[ProcedimentoIdentificado],
    tabela_trfsi: list[dict[str, Any]],
    plano_ativo: dict[str, Any],
    valor_pago: float,
) -> tuple[list[dict[str, Any]], float]:
    """Cruza procedimentos extraídos com trfsi_2026.csv e calcula estimativa limitada a valor_pago."""
    resultados: list[dict[str, Any]] = []

    for proc in procedimentos_identificados:
        tipo_norm = normalizar_texto_busca(proc.tipo_servico)
        busca_norm = normalizar_texto_busca(proc.descricao_busca)
        tokens_busca = {t for t in busca_norm.split() if len(t) > 2}

        candidatos = [r for r in tabela_trfsi if r["cobertura_norm"] == tipo_norm]
        if not candidatos:
            candidatos = tabela_trfsi

        melhor_row: Optional[dict[str, Any]] = None
        melhor_score = 0.0

        for row in candidatos:
            desc_norm = row["descricao_norm"]
            tokens_row = {t for t in desc_norm.split() if len(t) > 2}
            inter = len(tokens_busca & tokens_row)
            union = len(tokens_busca | tokens_row) or 1
            jaccard = inter / union
            seq = SequenceMatcher(None, busca_norm, desc_norm).ratio()
            bonus = 0.25 if busca_norm and busca_norm in desc_norm else 0.0
            score = 0.55 * jaccard + 0.45 * seq + bonus
            if score > melhor_score:
                melhor_score = score
                melhor_row = row

        # Para CONSULTA MEDICA, todas as especialidades têm 100 CH e teto fixo
        limiar = 0.20 if tipo_norm == "CONSULTA MEDICA" else 0.35
        if melhor_row is not None and melhor_score >= limiar:
            qtd_ch = melhor_row["quantidade_ch"]
            qtd_ch_out: int | float = int(qtd_ch) if qtd_ch.is_integer() else qtd_ch
            est = calcular_reembolso_procedimento(
                melhor_row["cobertura"], qtd_ch, proc.quantidade, plano_ativo
            )
            resultados.append(
                {
                    "tipo_servico": melhor_row["cobertura"],
                    "codigo_trfsi": melhor_row["codigo"],
                    "descricao_trfsi": melhor_row["descricao"],
                    "quantidade": max(1, proc.quantidade),
                    "quantidade_ch": qtd_ch_out,
                    "valor_reembolso_estimado": est,
                }
            )
        else:
            resultados.append(
                {
                    "tipo_servico": proc.tipo_servico,
                    "codigo_trfsi": None,
                    "descricao_trfsi": proc.descricao_busca,
                    "quantidade": max(1, proc.quantidade),
                    "quantidade_ch": 0,
                    "valor_reembolso_estimado": 0.0,
                }
            )

    soma_estimada = round(sum(p["valor_reembolso_estimado"] for p in resultados), 2)
    total_limitado = round(min(soma_estimada, float(valor_pago)), 2) if valor_pago > 0 else soma_estimada
    return resultados, total_limitado


def montar_manifest_parcial(
    case_id: str,
    ano_calendario: int,
    operadora: str,
    data_atendimento: str,
    dica_beneficiario: str,
    documentos_encontrados: list[str],
    pasta_origem: Path,
    motivo_fallback: str,
) -> dict:
    """Monta um manifest.json parcial para extração posterior pelo agente."""
    return {
        "case_id": case_id,
        "ano_calendario": ano_calendario,
        "operadora": operadora,
        "data_atendimento": data_atendimento,
        "data_pagamento": data_atendimento or None,
        "data_reembolso": None,
        "beneficiario": dica_beneficiario,
        "prestador_nome": "",
        "prestador_documento": "",
        "medico_responsavel": None,
        "codigo_irpf": "",
        "numero_nota_fiscal": "",
        "valor_pago": 0.0,
        "valor_reembolsado": 0.0,
        "valor_reembolso_estimado_total": 0.0,
        "protocolo": None,
        "status": "PENDENTE_EXTRACAO_AGENTE",
        "procedimentos": [],
        "documentos_encontrados": documentos_encontrados,
        "documentos_faltantes": [],
        "origem_historica": str(pasta_origem),
        "motivo_fallback": motivo_fallback,
    }


def montar_manifest(
    case_id: str,
    operadora: str,
    dados: DadosExtraidosGemini,
    procedimentos: list[dict[str, Any]],
    valor_reembolso_estimado_total: float,
    documentos_encontrados: list[str],
    pasta_origem: Path,
) -> dict:
    """Monta o dicionário final do manifest.json no padrão do GEMINI.md."""
    return {
        "case_id": case_id,
        "ano_calendario": dados.ano_calendario,
        "operadora": operadora,
        "data_atendimento": dados.data_atendimento,
        "data_pagamento": dados.data_pagamento or dados.data_atendimento,
        "data_reembolso": dados.data_reembolso,
        "beneficiario": dados.beneficiario,
        "prestador_nome": dados.prestador_nome,
        "prestador_documento": re.sub(r"\D", "", dados.prestador_documento or ""),
        "medico_responsavel": dados.medico_responsavel,
        "codigo_irpf": dados.codigo_irpf,
        "numero_nota_fiscal": dados.numero_nota_fiscal,
        "valor_pago": round(float(dados.valor_pago), 2),
        "valor_reembolsado": round(float(dados.valor_reembolsado), 2),
        "valor_reembolso_estimado_total": valor_reembolso_estimado_total,
        "protocolo": dados.protocolo,
        "status": dados.status,
        "procedimentos": procedimentos,
        "documentos_encontrados": documentos_encontrados,
        "documentos_faltantes": list(dados.documentos_faltantes),
        "origem_historica": str(pasta_origem),
    }


# ---------------------------------------------------------------------------
# Execução principal
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Indexa pastas históricas de reembolsos médicos usando Gemini 2.5 Flash."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Lista os casos descobertos sem chamar a API nem copiar arquivos.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Processa no máximo N casos (útil para testes).",
    )
    parser.add_argument(
        "--destino",
        type=Path,
        default=DESTINO_BASE,
        help=f"Diretório base de destino (padrão: {DESTINO_BASE}).",
    )
    parser.add_argument(
        "--fallback",
        action="store_true",
        help="Força o modo fallback: copia arquivos e gera manifest.json parcial (PENDENTE_EXTRACAO_AGENTE) sem chamar a API.",
    )
    args = parser.parse_args()

    carregar_env_local()
    plano_ativo = carregar_plano_ativo()
    tabela_trfsi = carregar_tabela_trfsi()
    operadora_ativa = plano_ativo["operadora"]
    print(
        f"Plano ativo carregado: {operadora_ativa} ({plano_ativo['nome_contrato']}) | "
        f"CH=R$ {plano_ativo['valor_ch']:.2f} | Tabela TRFSI={len(tabela_trfsi)} itens"
    )

    casos = descobrir_pastas_caso(ORIGENS_PADRAO)
    if not casos:
        print("Nenhuma pasta de caso encontrada nas origens configuradas.")
        return 1

    if args.limit > 0:
        casos = casos[: args.limit]

    print(f"Total de pastas de caso encontradas: {len(casos)}")
    if args.dry_run:
        for idx, c in enumerate(casos, 1):
            print(
                f"  [{idx:02d}] ({c['dica_beneficiario']}) {c['pasta_origem']} "
                f"-> {len(c['arquivos'])} arquivo(s)"
            )
        return 0

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    usar_fallback_global = args.fallback or not bool(api_key)
    motivo_fallback_global = ""
    if args.fallback:
        motivo_fallback_global = "Flag --fallback informada"
    elif not api_key:
        motivo_fallback_global = "GEMINI_API_KEY ausente no ambiente/.env"
        print(f"[AVISO] {motivo_fallback_global}. Executando em modo fallback.")

    client = None if usar_fallback_global else genai.Client(api_key=api_key)
    sucessos = 0
    fallbacks = 0
    erros = 0

    for idx, caso in enumerate(casos, 1):
        pasta_origem: Path = caso["pasta_origem"]
        arquivos: list[Path] = caso["arquivos"]
        dica: str = caso["dica_beneficiario"]

        print(f"\n[{idx}/{len(casos)}] Processando: {pasta_origem} ({len(arquivos)} arquivo(s))...")

        modo_fallback_caso = usar_fallback_global
        motivo_caso = motivo_fallback_global
        dados: Optional[DadosExtraidosGemini] = None

        if not modo_fallback_caso and client is not None:
            try:
                dados = extrair_dados_caso(client, arquivos, pasta_origem, dica)
            except Exception as exc:
                if eh_erro_cota(exc):
                    modo_fallback_caso = True
                    motivo_caso = f"Limite de cota (429): {exc}"
                    usar_fallback_global = True
                    motivo_fallback_global = motivo_caso
                    print(f"  [AVISO] Cota excedida (429). Alternando para modo fallback.")
                else:
                    print(f"  [ERRO] Falha ao processar {pasta_origem}: {exc}", file=sys.stderr)
                    erros += 1
                    continue

        try:
            if modo_fallback_caso or dados is None:
                case_id_base, ano_cal, data_br = extrair_metadados_pasta_fallback(
                    pasta_origem, dica
                )
                subpasta_ano = str(ano_cal) if ano_cal > 0 else "Sem_Ano"
                pasta_ano = args.destino / subpasta_ano
                pasta_destino, case_id_final = resolver_destino_unico(pasta_ano, case_id_base)

                docs_copiados = copiar_arquivos_preservando_origem(
                    arquivos, pasta_origem, pasta_destino
                )
                manifest = montar_manifest_parcial(
                    case_id_final,
                    ano_cal,
                    operadora_ativa,
                    data_br,
                    dica,
                    docs_copiados,
                    pasta_origem,
                    motivo_caso,
                )
                caminho_seguro(pasta_destino / "manifest.json").write_text(
                    json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                print(f"  -> [FALLBACK] Copiado para: {pasta_destino}")
                print(f"     Status: {manifest['status']} | Motivo: {motivo_caso}")
                fallbacks += 1
            else:
                case_id_base = montar_case_id(dados, pasta_origem.name)
                pasta_ano = args.destino / str(dados.ano_calendario)
                pasta_destino, case_id_final = resolver_destino_unico(pasta_ano, case_id_base)

                procedimentos, est_total = casar_procedimentos_trfsi(
                    dados.procedimentos_identificados,
                    tabela_trfsi,
                    plano_ativo,
                    dados.valor_pago,
                )
                docs_copiados = copiar_arquivos_preservando_origem(
                    arquivos, pasta_origem, pasta_destino
                )
                manifest = montar_manifest(
                    case_id_final,
                    operadora_ativa,
                    dados,
                    procedimentos,
                    est_total,
                    docs_copiados,
                    pasta_origem,
                )

                caminho_seguro(pasta_destino / "manifest.json").write_text(
                    json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
                print(f"  -> Copiado para: {pasta_destino}")
                print(
                    f"     Prestador: {manifest['prestador_nome']} | "
                    f"Pago: R$ {manifest['valor_pago']:.2f} | "
                    f"Est. Reembolso: R$ {manifest['valor_reembolso_estimado_total']:.2f} | "
                    f"Status: {manifest['status']}"
                )
                sucessos += 1
        except Exception as exc:
            print(f"  [ERRO] Falha ao gravar destino para {pasta_origem}: {exc}", file=sys.stderr)
            erros += 1

    print(
        f"\nConcluído: {sucessos} caso(s) indexado(s) via Gemini, "
        f"{fallbacks} em fallback, {erros} erro(s)."
    )
    return 0 if erros == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
