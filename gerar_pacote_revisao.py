#!/usr/bin/env python3
"""
Esteira local de revisão de sprint:
1. Executa os testes unitários (test_schemas.py).
2. Audita (read-only) todos os manifest.json em dados_reembolso/ com estatísticas
   agregadas e 100% anonimizadas (sem expor dados pessoais).
3. Coleta git status, git diff --stat e git diff dos arquivos alterados.
4. Inclui o código-fonte completo dos arquivos novos criados no sprint.
5. Grava tudo em revisao_sprint.md (ignorado pelo Git).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from schemas import ManifestCaso

ARQUIVO_SAIDA = Path("revisao_sprint.md")
DIR_DADOS = Path("dados_reembolso")
ARQUIVOS_NOVOS = [
    Path("schemas.py"),
    Path("test_schemas.py"),
    Path("ai_harness.py"),
    Path("test_ai_harness.py"),
    Path("gerar_pacote_revisao.py"),
]


def _rodar_comando(cmd: list[str]) -> str:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    cmd_exibido = ["python" if p == sys.executable else p for p in cmd]
    saida = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    return f"$ {' '.join(cmd_exibido)}\n(exit={proc.returncode})\n{saida.strip()}"


def auditar_manifests_anonimizado(base: Path = DIR_DADOS) -> str:
    if not base.is_dir():
        return "Diretório `dados_reembolso/` não encontrado."

    arquivos = sorted(base.rglob("manifest.json"))
    total_lido = len(arquivos)
    total_valido = 0
    total_divergente = 0
    erros_por_campo: Counter[tuple[str, str]] = Counter()

    for mf in arquivos:
        try:
            raw = json.loads(mf.read_text(encoding="utf-8"))
            ManifestCaso.model_validate(raw)
            total_valido += 1
        except ValidationError as exc:
            total_divergente += 1
            for err in exc.errors():
                loc = ".".join(str(p) for p in err.get("loc", ())) or "<raiz>"
                tipo = str(err.get("type", "validation_error"))
                erros_por_campo[(loc, tipo)] += 1
        except Exception as exc:
            total_divergente += 1
            erros_por_campo[("<leitura_json>", type(exc).__name__)] += 1

    linhas = [
        f"- **Total de `manifest.json` lidos:** {total_lido}",
        f"- **Total válido (`ManifestCaso`):** {total_valido}",
        f"- **Total com divergência:** {total_divergente}",
    ]
    if erros_por_campo:
        linhas.append("\n| Campo | Tipo de Erro | Ocorrências |")
        linhas.append("|---|---|---:|")
        for (campo, tipo), qtd in sorted(erros_por_campo.items()):
            linhas.append(f"| `{campo}` | `{tipo}` | {qtd} |")
    else:
        linhas.append("- **Divergências por campo:** nenhuma (100% conformes).")
    return "\n".join(linhas)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Gera pacote de revisão local e relatório enxuto opcional para docs/sprints/."
    )
    parser.add_argument(
        "--salvar-sprint",
        type=Path,
        default=None,
        help="Caminho opcional para salvar relatório enxuto versionável (sem código-fonte nem diff bruto).",
    )
    args = parser.parse_args()

    bloco_testes = (
        "## 1. Resultado dos Testes Unitários (`test_*.py`)\n```text\n"
        + _rodar_comando(
            [sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py", "-v"]
        )
        + "\n```\n"
    )
    bloco_auditoria = (
        "## 2. Auditoria Read-Only Anonimizada (`dados_reembolso/`)\n\n"
        + auditar_manifests_anonimizado()
        + "\n"
    )
    diff_stat = _rodar_comando(["git", "diff", "--stat"])

    secoes: list[str] = [
        "# Pacote de Revisão — Auditoria e Testes\n",
        bloco_testes,
        bloco_auditoria,
        "## 3. Estado Git e Diff dos Arquivos Alterados\n```text",
        _rodar_comando(["git", "status", "--short"]),
        "\n" + diff_stat,
        "\n" + _rodar_comando(["git", "diff"]),
        "```\n",
        "## 4. Conteúdo Completo dos Arquivos Novos Criados\n",
    ]
    for arq in ARQUIVOS_NOVOS:
        secoes.append(f"### `{arq.name}`\n```python")
        secoes.append(arq.read_text(encoding="utf-8").rstrip())
        secoes.append("```\n")

    ARQUIVO_SAIDA.write_text("\n".join(secoes), encoding="utf-8")
    print(f"Pacote de revisão gerado: {ARQUIVO_SAIDA}")

    if args.salvar_sprint is not None:
        args.salvar_sprint.parent.mkdir(parents=True, exist_ok=True)
        secoes_enxutas = [
            "# Relatório de Auditoria e Testes do Sprint\n",
            bloco_testes,
            bloco_auditoria,
            "## 3. Resumo de Alterações (`git diff --stat`)\n```text\n" + diff_stat + "\n```\n",
        ]
        args.salvar_sprint.write_text("\n".join(secoes_enxutas), encoding="utf-8")
        print(f"Relatório enxuto de sprint salvo: {args.salvar_sprint}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
