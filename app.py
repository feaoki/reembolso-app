#!/usr/bin/env python3
"""
Painel Interativo de Controle e Automação de Reembolsos Médicos (Streamlit).

Consome exclusivamente a camada de serviço desacoplada `reembolso_service.py`.
"""

from __future__ import annotations

import mimetypes
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

import reembolso_service as rs

st.set_page_config(
    page_title="Controle de Reembolsos Médicos & IRPF",
    page_icon="🏥",
    layout="wide",
)


def fmt_brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def render_tabela_casos(casos: list[dict[str, Any]]) -> None:
    if not casos:
        st.info("Nenhum caso nesta fila.")
        return
    df = pd.DataFrame(
        [
            {
                "Case ID": c.get("case_id"),
                "Data": c.get("data_atendimento"),
                "Beneficiário": c.get("beneficiario"),
                "Prestador": c.get("prestador_nome"),
                "Status": c.get("status"),
                "Protocolo": c.get("protocolo") or "-",
                "Valor Pago": float(c.get("valor_pago") or 0.0),
                "Est. TRFSI": float(c.get("valor_reembolso_estimado_total") or 0.0),
                "Reembolsado": float(c.get("valor_reembolsado") or 0.0),
                "Faltantes": ", ".join(c.get("documentos_faltantes") or []),
            }
            for c in casos
        ]
    )
    st.dataframe(df, use_container_width=True, hide_index=True)


def render_detalhes_caso(caso: dict[str, Any], key_prefix: str) -> None:
    case_id = caso["case_id"]
    pasta_caso = Path(caso["_pasta_caso"])

    st.markdown(f"### Detalhes do Caso: `{case_id}`")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Valor Pago", fmt_brl(float(caso.get("valor_pago") or 0.0)))
    col2.metric("Estimativa TRFSI", fmt_brl(float(caso.get("valor_reembolso_estimado_total") or 0.0)))
    col3.metric("Valor Reembolsado", fmt_brl(float(caso.get("valor_reembolsado") or 0.0)))
    col4.metric("Valor Glosado", fmt_brl(float(caso.get("valor_glosado") or 0.0)))

    # Documentos faltantes destacados em vermelho + edição
    faltantes_atuais = list(caso.get("documentos_faltantes") or [])
    if faltantes_atuais:
        st.error(f"**Documentos Faltantes:** {', '.join(faltantes_atuais)}")
    else:
        st.success("Sem documentos faltantes registrados.")

    c_info, c_arq = st.columns([1.2, 1])

    with c_info:
        st.markdown("**Dados do `manifest.json`**")
        st.json(
            {k: v for k, v in caso.items() if not k.startswith("_")},
            expanded=False,
        )
        if caso.get("procedimentos"):
            st.markdown("**Procedimentos**")
            st.dataframe(
                pd.DataFrame(caso["procedimentos"]),
                use_container_width=True,
                hide_index=True,
            )

    with c_arq:
        st.markdown("**Arquivos na Pasta do Caso**")
        docs = caso.get("documentos_encontrados") or []
        if not docs:
            st.caption("Nenhum arquivo anexado na pasta.")
        for idx, doc_rel in enumerate(docs):
            arq_path = pasta_caso / doc_rel
            if not arq_path.is_file():
                st.caption(f"⚠️ Não encontrado: `{doc_rel}`")
                continue
            mime, _ = mimetypes.guess_type(str(arq_path))
            row_a, row_b = st.columns([3, 1.2])
            row_a.write(f"📄 `{doc_rel}`")
            row_b.download_button(
                "Baixar",
                data=arq_path.read_bytes(),
                file_name=arq_path.name,
                mime=mime or "application/octet-stream",
                key=f"{key_prefix}_dl_{case_id}_{idx}",
            )
            if arq_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                with st.expander(f"Visualizar {arq_path.name}"):
                    st.image(str(arq_path), use_container_width=True)

        st.divider()
        st.markdown("**Anexar Documento Faltante Diretamente**")
        novo_doc = st.file_uploader(
            "Enviar PDF ou imagem para este caso",
            type=["pdf", "png", "jpg", "jpeg", "webp"],
            key=f"{key_prefix}_up_{case_id}",
        )
        if novo_doc is not None and st.button(
            "Anexar e Revalidar Pendências", key=f"{key_prefix}_btn_up_{case_id}"
        ):
            atualizado = rs.anexar_documento_caso(
                case_id, novo_doc.name, novo_doc.getvalue(), revalidar=True
            )
            st.success(f"Arquivo `{novo_doc.name}` anexado! Status atual: {atualizado['status']}")
            st.rerun()

    st.divider()
    st.markdown("**Ações no Caso**")
    a1, a2, a3 = st.columns(3)

    with a1:
        st.markdown("##### Registrar Protocolo")
        prot_val = st.text_input(
            "Protocolo",
            value=caso.get("protocolo") or "",
            key=f"{key_prefix}_prot_{case_id}",
        )
        dt_ab_val = st.text_input(
            "Data Abertura (DD/MM/AAAA)",
            value=caso.get("data_abertura") or date.today().strftime("%d/%m/%Y"),
            key=f"{key_prefix}_dtab_{case_id}",
        )
        if st.button("Salvar Protocolo -> EM_ANALISE", key=f"{key_prefix}_btn_prot_{case_id}"):
            try:
                rs.registrar_protocolo(case_id, prot_val, dt_ab_val)
                st.success("Protocolo registrado e caso movido para Em Análise!")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    with a2:
        st.markdown("##### Editar Pendências & Status")
        opcoes_falt = sorted(
            set(["nota_fiscal", "comprovante_pagamento", "pedido_medico"] + faltantes_atuais)
        )
        novos_falt = st.multiselect(
            "Documentos faltantes",
            options=opcoes_falt,
            default=faltantes_atuais,
            key=f"{key_prefix}_falt_{case_id}",
        )
        novo_status = st.selectbox(
            "Status manual",
            options=rs.STATUS_VALIDOS,
            index=rs.STATUS_VALIDOS.index(caso.get("status", "PRONTO_ENVIO")),
            key=f"{key_prefix}_st_{case_id}",
        )
        if st.button("Aplicar Status / Pendências", key=f"{key_prefix}_btn_st_{case_id}"):
            rs.alterar_status(case_id, novo_status, documentos_faltantes=novos_falt)
            st.success(f"Status atualizado para {novo_status}!")
            st.rerun()

    with a3:
        st.markdown("##### Ação Rápida")
        st.write("Orçamento ou cálculo avulso?")
        if st.button(
            "Marcar como Simulação",
            type="secondary",
            key=f"{key_prefix}_btn_sim_{case_id}",
        ):
            rs.alterar_status(case_id, "SIMULACAO")
            st.success("Caso movido para Simulações (excluído dos totais e IRPF).")
            st.rerun()


def render_aba_fila(casos_fila: list[dict[str, Any]], key_prefix: str) -> None:
    render_tabela_casos(casos_fila)
    if not casos_fila:
        return
    opcoes = [c["case_id"] for c in casos_fila]
    selecionado = st.selectbox(
        "Selecione um caso para ver detalhes e ações:",
        options=opcoes,
        key=f"sel_{key_prefix}",
    )
    caso = next(c for c in casos_fila if c["case_id"] == selecionado)
    render_detalhes_caso(caso, key_prefix)


def main() -> None:
    st.title("🏥 Controle de Reembolsos Médicos & IRPF 2026")

    # ---------------- Sidebar: 3 Áreas de Upload + Ações ----------------
    with st.sidebar:
        st.header("📥 Caixa de Entrada & Ações")

        st.subheader("1. Novo Atendimento")
        arqs_novo = st.file_uploader(
            "NF/Recibo, Comprovante e Pedido Médico",
            accept_multiple_files=True,
            key="up_novo_atendimento",
        )
        if st.button("Enviar e Processar Atendimento", use_container_width=True):
            if not arqs_novo:
                st.warning("Selecione ao menos um arquivo.")
            else:
                with st.spinner("Processando documentos..."):
                    res = rs.criar_novo_atendimento(
                        [(f.name, f.getvalue()) for f in arqs_novo],
                        forcar_fallback=False,
                    )
                st.success(
                    f"Prontos: {len(res['prontos'])} | Pendentes: {len(res['pendentes_docs'])} | "
                    f"Fallback: {len(res['pendentes_extracao'])}"
                )
                st.rerun()

        st.divider()
        st.subheader("2. Demonstrativo Mensal")
        arq_demo = st.file_uploader(
            "DemonstrativoReembolso_*.pdf",
            type=["pdf"],
            key="up_demonstrativo",
        )
        if st.button("Conciliar Demonstrativo", use_container_width=True):
            if arq_demo is None:
                st.warning("Selecione um PDF de demonstrativo.")
            else:
                with st.spinner("Conciliando e validando checksum..."):
                    res_demo = rs.processar_demonstrativo(arq_demo.name, arq_demo.getvalue())
                st.session_state["ultimo_checksum_demo"] = res_demo
                st.rerun()

        if "ultimo_checksum_demo" in st.session_state:
            res_demo = st.session_state["ultimo_checksum_demo"]
            for ck in res_demo.get("checksums", []):
                if ck["ok"]:
                    st.success(
                        f"Checksum OK ({ck['arquivo']}): {ck['linhas']} linha(s) | "
                        f"{fmt_brl(ck['soma_extraida'])}"
                    )
                else:
                    st.error(
                        f"Alerta Checksum ({ck['arquivo']}): diff {fmt_brl(ck['diferenca'])}"
                    )

        st.divider()
        st.subheader("3. Processamento em Lote")
        if st.button("Processar Caixa de Entrada (Fallback)", use_container_width=True):
            with st.spinner("Executando em modo fallback..."):
                res_fb = rs.executar_caixa_entrada(forcar_fallback=True)
            st.info(
                f"Demonstrativos: {res_fb['demonstrativos_arquivados']} | "
                f"Fallback: {len(res_fb['pendentes_extracao'])}"
            )
            st.rerun()

        if rs.ARQUIVO_EXCEL.is_file():
            st.divider()
            st.download_button(
                "📊 Baixar controle_reembolsos.xlsx",
                data=rs.ARQUIVO_EXCEL.read_bytes(),
                file_name=rs.ARQUIVO_EXCEL.name,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

    # ---------------- Carregamento de Dados & KPIs ----------------
    casos = rs.listar_casos()
    kpis = rs.obter_kpis(casos)

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Total Pago (2026)", fmt_brl(kpis["total_pago_2026"]))
    k2.metric("Total Reembolsado", fmt_brl(kpis["total_reembolsado"]))
    k3.metric("Estimativa TRFSI a Receber", fmt_brl(kpis["estimativa_a_receber"]))
    k4.metric("Prontos para Envio", kpis["qtd_prontos"])
    k5.metric("Pendentes de Docs", kpis["qtd_pendentes"])

    st.divider()

    # ---------------- Abas Operacionais ----------------
    abas = st.tabs(
        [
            "Pendentes de Docs",
            "Prontos para Envio",
            "Em Análise",
            "Concluídos",
            "Simulações",
            "Auditoria TRFSI",
            "IRPF 2026",
        ]
    )

    with abas[0]:
        render_aba_fila(
            [c for c in casos if c.get("status") in ("PENDENTE_DOCS", "PENDENTE_EXTRACAO_AGENTE")],
            "pendentes",
        )
    with abas[1]:
        render_aba_fila(
            [c for c in casos if c.get("status") == "PRONTO_ENVIO"],
            "prontos",
        )
    with abas[2]:
        render_aba_fila(
            [c for c in casos if c.get("status") in ("EM_ANALISE", "PENDENCIA_OPERADORA")],
            "analise",
        )
    with abas[3]:
        render_aba_fila(
            [c for c in casos if c.get("status") in ("CONCLUIDO", "LEGADO_SEM_PROTOCOLO")],
            "concluidos",
        )
    with abas[4]:
        render_aba_fila(
            [c for c in casos if c.get("status") == "SIMULACAO"],
            "simulacoes",
        )
    with abas[5]:
        aud = rs.obter_auditoria_trfsi(casos)
        if aud:
            st.dataframe(pd.DataFrame(aud), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhuma divergência ou restrição manual registrada.")
    with abas[6]:
        irpf = rs.obter_resumo_irpf_2026(casos)
        if irpf:
            st.dataframe(pd.DataFrame(irpf), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum lançamento para IRPF 2026.")


if __name__ == "__main__":
    main()
