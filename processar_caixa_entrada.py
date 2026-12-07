#!/usr/bin/env python3
"""
Processador diário da Caixa de Entrada (dados_reembolso/00_Caixa_de_Entrada/).

Fluxo automático:
1. Se houver DemonstrativoReembolso_*.pdf:
   - Executa conciliar_demonstrativos.py.
   - Se todos os checksums baterem 100%, move os demonstrativos processados
     para dados_reembolso/03_Historico_Arquivado/Demonstrativos/.
2. Se houver novos documentos (notas fiscais, recibos, comprovantes ou subpastas):
   - Extrai os dados via engine Default (GEMINI_API_KEY do .env) + Fallback
     (PENDENTE_EXTRACAO_AGENTE).
   - Cruza com dados_referencia/trfsi_2026.csv e dados_referencia/plano_ativo.json.
   - Roteia para:
     * dados_reembolso/01_Prontos_para_Envio/<case_id>/ (documentação completa)
     * dados_reembolso/02_Pendentes_Docs/<case_id>/ (docs faltantes ou fallback)
3. Ao final, executa gerar_relatorios.py para atualizar controle_reembolsos.xlsx
   e imprime resumo claro indicando eventuais casos em PENDENTE_EXTRACAO_AGENTE.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Optional

from google import genai

sys.path.insert(0, str(Path.cwd()))
import ai_harness as ah
import conciliar_demonstrativos as cd
import gerar_relatorios as gr
import indexar_historico as ih

DIR_CAIXA = Path("dados_reembolso") / "00_Caixa_de_Entrada"
DIR_PRONTOS = Path("dados_reembolso") / "01_Prontos_para_Envio"
DIR_PENDENTES = Path("dados_reembolso") / "02_Pendentes_Docs"
DIR_DEMONSTRATIVOS_ARQ = Path("dados_reembolso") / "03_Historico_Arquivado" / "Demonstrativos"


def eh_arquivo_referencia_caixa(arq: Path) -> bool:
    nome = arq.name
    return nome.startswith("DemonstrativoReembolso_") or nome.startswith("ReciboReembolsoAnual_")


def descobrir_novos_atendimentos(dir_caixa: Path) -> list[dict[str, Any]]:
    """Identifica subpastas e documentos soltos de novos atendimentos na caixa de entrada."""
    casos: list[dict[str, Any]] = []

    for sub in sorted(p for p in dir_caixa.iterdir() if p.is_dir()):
        arqs = sorted(p for p in sub.rglob("*") if p.is_file())
        if arqs:
            casos.append(
                {
                    "origem_raiz": sub,
                    "arquivos": arqs,
                    "eh_subpasta": True,
                }
            )

    soltos = sorted(
        p
        for p in dir_caixa.iterdir()
        if p.is_file() and not p.name.startswith(".") and not eh_arquivo_referencia_caixa(p)
    )
    if soltos:
        casos.append(
            {
                "origem_raiz": dir_caixa,
                "arquivos": soltos,
                "eh_subpasta": False,
            }
        )

    return casos


def processar_demonstrativos(dir_caixa: Path, dir_arq: Path) -> tuple[int, list[str]]:
    """Concilia DemonstrativoReembolso_*.pdf e move os validados para Demonstrativos/."""
    pdfs = sorted(dir_caixa.glob("DemonstrativoReembolso_*.pdf"))
    if not pdfs:
        return 0, []

    print(f"=== DEMONSTRATIVOS DETECTADOS ({len(pdfs)}) ===")
    _, checksums = cd.extrair_linhas_demonstrativos(dir_caixa)
    cd.main()

    status_por_arq = {ck["arquivo"]: ck for ck in checksums}
    movidos: list[str] = []
    alertas: list[str] = []

    dir_arq.mkdir(parents=True, exist_ok=True)
    for pdf in pdfs:
        ck = status_por_arq.get(pdf.name)
        if ck and ck["ok"]:
            destino = dir_arq / pdf.name
            if destino.exists():
                destino = dir_arq / f"{pdf.stem}_dup{pdf.suffix}"
            shutil.move(str(ih.caminho_seguro(pdf)), str(ih.caminho_seguro(destino)))
            movidos.append(pdf.name)
            print(f"  [ARQUIVADO] {pdf.name} -> {destino}")
        else:
            alertas.append(pdf.name)
            print(
                f"  [MANTIDO NA CAIXA] {pdf.name}: checksum não validado.",
                file=sys.stderr,
            )

    return len(movidos), alertas


def garantir_subpasta_caso(base_roteamento: Path, case_id_base: str) -> tuple[Path, str]:
    """Garante que o destino seja sempre uma subpasta própria <case_id>/ dentro da pasta alvo."""
    slug = ih.sanitizar_slug(case_id_base, max_len=90)
    if not slug or slug == "Desconhecido":
        slug = "0000-00-00_Caso_Sem_Identificacao"
    pasta_destino, case_id_final = ih.resolver_destino_unico(base_roteamento, case_id_base or slug)
    if pasta_destino.resolve() == base_roteamento.resolve():
        raise RuntimeError(f"Destino inválido (raiz de {base_roteamento}); deve ser uma subpasta de caso.")
    pasta_destino.mkdir(parents=True, exist_ok=True)
    return pasta_destino, case_id_final


def organizar_soltos_em_roteamento(base_dir: Path) -> int:
    """Se houver arquivos soltos na raiz de 01_Prontos_para_Envio/ ou 02_Pendentes_Docs/, move para subpasta."""
    if not base_dir.is_dir():
        return 0
    soltos = sorted(p for p in base_dir.iterdir() if p.is_file() and not p.name.startswith("."))
    if not soltos:
        return 0

    manifest_solto = base_dir / "manifest.json"
    if manifest_solto.is_file():
        data = json.loads(manifest_solto.read_text(encoding="utf-8"))
        case_id_base = data.get("case_id") or "0000-00-00_Caso_Organizado"
        pasta_dest, case_id_final = garantir_subpasta_caso(base_dir, case_id_base)
        data["case_id"] = case_id_final
        for arq in soltos:
            if arq.name == "manifest.json":
                continue
            shutil.move(str(ih.caminho_seguro(arq)), str(ih.caminho_seguro(pasta_dest / arq.name)))
        manifest_solto.unlink(missing_ok=True)
        ih.caminho_seguro(pasta_dest / "manifest.json").write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"  [ORGANIZADO] Arquivos soltos em {base_dir} movidos para {pasta_dest}")
        return len(soltos)

    # Sem manifest.json: move para subpasta de caso derivada do primeiro arquivo
    ref_nome = soltos[0].stem
    case_id_base, _, _ = ih.extrair_metadados_pasta_fallback(Path(ref_nome), "Titular")
    pasta_dest, _ = garantir_subpasta_caso(base_dir, case_id_base)
    for arq in soltos:
        shutil.move(str(ih.caminho_seguro(arq)), str(ih.caminho_seguro(pasta_dest / arq.name)))
    print(f"  [ORGANIZADO] {len(soltos)} arquivo(s) solto(s) em {base_dir} movido(s) para {pasta_dest}")
    return len(soltos)


def processar_novos_atendimentos(
    dir_caixa: Path, forcar_fallback: bool = False
) -> dict[str, Any]:
    """Processa novas notas fiscais, recibos, comprovantes ou subpastas na caixa."""
    novos = descobrir_novos_atendimentos(dir_caixa)
    resumo = {
        "prontos": [],
        "pendentes_docs": [],
        "pendentes_extracao": [],
        "erros": [],
    }
    if not novos:
        return resumo

    print(f"\n=== NOVOS ATENDIMENTOS DETECTADOS ({len(novos)}) ===")
    ih.carregar_env_local()
    plano_ativo = ih.carregar_plano_ativo()
    tabela_trfsi = ih.carregar_tabela_trfsi()
    operadora = plano_ativo["operadora"]

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    usar_fallback = forcar_fallback or not bool(api_key)
    motivo_fb = "Flag --fallback" if forcar_fallback else (
        "GEMINI_API_KEY ausente" if not api_key else ""
    )
    client = None if usar_fallback else genai.Client(api_key=api_key)

    for caso in novos:
        origem_raiz: Path = caso["origem_raiz"]
        arquivos: list[Path] = caso["arquivos"]
        eh_subpasta: bool = caso["eh_subpasta"]
        dica = "Titular"

        dados: Optional[ih.DadosExtraidosGemini] = None
        fallback_caso = usar_fallback
        motivo_caso = motivo_fb

        if not fallback_caso and client is not None:
            try:
                prompt = ih.montar_prompt_extracao(arquivos, origem_raiz, dica)
                dados = ah.executar_extracao_validada(
                    client=client,
                    arquivos=arquivos,
                    prompt=prompt,
                    schema_cls=ih.DadosExtraidosGemini,
                    pasta_origem=origem_raiz,
                )
            except Exception as exc:
                if ah.eh_erro_cota(exc):
                    fallback_caso = True
                    usar_fallback = True
                    motivo_caso = f"Limite de cota (429): {exc}"
                    motivo_fb = motivo_caso
                else:
                    print(f"  [ERRO] {origem_raiz}: {exc}", file=sys.stderr)
                    resumo["erros"].append(str(origem_raiz))
                    continue

        if fallback_caso or dados is None:
            nome_ref_fb = origem_raiz if eh_subpasta else arquivos[0]
            case_id_base, ano_cal, data_br = ih.extrair_metadados_pasta_fallback(
                nome_ref_fb, dica
            )
            pasta_destino, case_id_final = garantir_subpasta_caso(DIR_PENDENTES, case_id_base)
            docs_copiados = ih.copiar_arquivos_preservando_origem(
                arquivos, origem_raiz, pasta_destino
            )
            manifest = ih.montar_manifest_parcial(
                case_id_final,
                ano_cal,
                operadora,
                data_br,
                dica,
                docs_copiados,
                origem_raiz,
                motivo_caso,
            )
            manifest.setdefault("data_abertura", None)
            manifest.setdefault("valor_glosado", 0.0)
            manifest.setdefault("motivo_glosa", None)
            ih.caminho_seguro(pasta_destino / "manifest.json").write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            resumo["pendentes_extracao"].append(str(pasta_destino))
            print(f"  -> [PENDENTE_EXTRACAO_AGENTE] {pasta_destino}")
        else:
            case_id_base = ih.montar_case_id(dados, origem_raiz.name)
            procs, est_total = ih.casar_procedimentos_trfsi(
                dados.procedimentos_identificados,
                tabela_trfsi,
                plano_ativo,
                dados.valor_pago,
            )
            tem_faltantes = bool(dados.documentos_faltantes) or dados.status == "PENDENTE_DOCS"
            base_roteamento = DIR_PENDENTES if tem_faltantes else DIR_PRONTOS
            pasta_destino, case_id_final = garantir_subpasta_caso(
                base_roteamento, case_id_base
            )
            docs_copiados = ih.copiar_arquivos_preservando_origem(
                arquivos, origem_raiz, pasta_destino
            )
            manifest = ih.montar_manifest(
                case_id_final,
                operadora,
                dados,
                procs,
                est_total,
                docs_copiados,
                origem_raiz,
            )
            manifest["data_abertura"] = None
            manifest["valor_glosado"] = 0.0
            manifest["motivo_glosa"] = None
            ih.caminho_seguro(pasta_destino / "manifest.json").write_text(
                json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            if tem_faltantes:
                resumo["pendentes_docs"].append(str(pasta_destino))
                print(
                    f"  -> [02_Pendentes_Docs] {pasta_destino} | "
                    f"Faltantes: {manifest['documentos_faltantes']}"
                )
            else:
                resumo["prontos"].append(str(pasta_destino))
                print(
                    f"  -> [01_Prontos_para_Envio] {pasta_destino} | "
                    f"Est. TRFSI: R$ {manifest['valor_reembolso_estimado_total']:.2f}"
                )

        # Remove os documentos já triados da Caixa de Entrada (após cópia bem-sucedida)
        if eh_subpasta:
            shutil.rmtree(ih.caminho_seguro(origem_raiz))
        else:
            for arq in arquivos:
                ih.caminho_seguro(arq).unlink(missing_ok=True)

    return resumo


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Processa a Caixa de Entrada (00_Caixa_de_Entrada/) e atualiza relatórios."
    )
    parser.add_argument(
        "--fallback",
        action="store_true",
        help="Força modo fallback (PENDENTE_EXTRACAO_AGENTE) para novos atendimentos.",
    )
    args = parser.parse_args()

    DIR_CAIXA.mkdir(parents=True, exist_ok=True)
    organizar_soltos_em_roteamento(DIR_PRONTOS)
    organizar_soltos_em_roteamento(DIR_PENDENTES)
    movidos, alertas = processar_demonstrativos(DIR_CAIXA, DIR_DEMONSTRATIVOS_ARQ)
    resumo_novos = processar_novos_atendimentos(DIR_CAIXA, forcar_fallback=args.fallback)

    print("\n=== ATUALIZANDO RELATÓRIOS ===")
    gr.main()

    print("\n================ RESUMO DA CAIXA DE ENTRADA ================")
    print(f"Demonstrativos arquivados (checksum OK): {movidos}")
    if alertas:
        print(f"Demonstrativos mantidos por falha de checksum: {alertas}")
    print(f"Novos casos -> 01_Prontos_para_Envio: {len(resumo_novos['prontos'])}")
    print(f"Novos casos -> 02_Pendentes_Docs: {len(resumo_novos['pendentes_docs'])}")
    print(
        f"Novos casos -> PENDENTE_EXTRACAO_AGENTE: {len(resumo_novos['pendentes_extracao'])}"
    )
    for p in resumo_novos["pendentes_extracao"]:
        print(f"  [PENDENTE EXTRACAO AGENTE] {p}")
    if resumo_novos["erros"]:
        print(f"Erros: {len(resumo_novos['erros'])} -> {resumo_novos['erros']}")

    return 0 if not alertas and not resumo_novos["erros"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
