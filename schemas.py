#!/usr/bin/env python3
"""
Contrato executável em Pydantic v2 para os arquivos manifest.json de reembolsos.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

STATUS_VALIDOS: list[str] = [
    "PENDENTE_DOCS",
    "PRONTO_ENVIO",
    "EM_ANALISE",
    "PENDENCIA_OPERADORA",
    "CONCLUIDO",
    "LEGADO_SEM_PROTOCOLO",
    "PENDENTE_EXTRACAO_AGENTE",
    "SIMULACAO",
]

_CAMPOS_DATA = ("data_atendimento", "data_pagamento", "data_abertura", "data_reembolso")


def _validar_data_br(valor: Optional[str]) -> Optional[str]:
    if valor is None:
        return None
    texto = str(valor).strip()
    if not texto:
        return None
    if not re.match(r"^\d{2}/\d{2}/\d{4}$", texto):
        raise ValueError(f"Data inválida '{texto}': esperado formato estrito DD/MM/AAAA.")
    try:
        datetime.strptime(texto, "%d/%m/%Y")
    except ValueError as exc:
        raise ValueError(f"Data calendário inválida '{texto}': {exc}") from exc
    return texto


def _arredondar_nao_negativo(valor: Any, nome_campo: str) -> float:
    if valor is None or valor == "":
        return 0.0
    num = float(valor)
    if num < 0.0:
        raise ValueError(f"{nome_campo} não pode ser negativo ({num}).")
    return round(num, 2)


class Procedimento(BaseModel):
    model_config = ConfigDict(extra="allow")

    tipo_servico: Optional[str] = None
    codigo_trfsi: Optional[str] = None
    descricao_trfsi: Optional[str] = None
    quantidade: int = 1
    quantidade_ch: float = 0.0
    valor_reembolso_estimado: float = 0.0
    data_atendimento: Optional[str] = None
    evento_pago_operadora: Optional[str] = None
    valor_reembolsado: float = 0.0
    valor_glosado: float = 0.0
    motivo_glosa: Optional[str] = None

    @field_validator("quantidade", mode="before")
    @classmethod
    def validar_quantidade_procedimento(cls, v: Any) -> int:
        if v is None or v == "":
            return 1
        return int(v)

    @field_validator("quantidade_ch", mode="before")
    @classmethod
    def validar_quantidade_ch_procedimento(cls, v: Any) -> float:
        if v is None or v == "":
            return 0.0
        return float(v)

    @field_validator("data_atendimento", mode="before")
    @classmethod
    def validar_data_procedimento(cls, v: Any) -> Optional[str]:
        return _validar_data_br(v)

    @field_validator(
        "valor_reembolso_estimado",
        "valor_reembolsado",
        "valor_glosado",
        mode="before",
    )
    @classmethod
    def validar_valores_procedimento(cls, v: Any, info) -> float:
        return _arredondar_nao_negativo(v, info.field_name)


class ManifestCaso(BaseModel):
    model_config = ConfigDict(extra="allow")

    case_id: str
    ano_calendario: int = 0
    operadora: Optional[str] = None
    data_atendimento: Optional[str] = None
    data_pagamento: Optional[str] = None
    data_abertura: Optional[str] = None
    data_reembolso: Optional[str] = None
    beneficiario: Optional[str] = None
    prestador_nome: Optional[str] = ""
    prestador_documento: Optional[str] = ""
    medico_responsavel: Optional[str] = None
    codigo_irpf: Optional[str] = None
    numero_nota_fiscal: Optional[str] = ""
    valor_pago: float = 0.0
    valor_reembolsado: float = 0.0
    valor_glosado: float = 0.0
    motivo_glosa: Optional[str] = None
    valor_reembolso_estimado_total: float = 0.0
    protocolo: Optional[str] = None
    status: str
    procedimentos: list[Procedimento] = Field(default_factory=list)
    documentos_encontrados: list[str] = Field(default_factory=list)
    documentos_faltantes: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def remover_chaves_internas(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if not str(k).startswith("_")}
        return data

    @field_validator("ano_calendario", mode="before")
    @classmethod
    def validar_ano_calendario(cls, v: Any) -> int:
        if v is None or v == "":
            return 0
        return int(v)

    @field_validator("prestador_documento", mode="before")
    @classmethod
    def limpar_documento(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        digitos = re.sub(r"\D", "", str(v))
        return digitos

    @field_validator(*_CAMPOS_DATA, mode="before")
    @classmethod
    def validar_datas(cls, v: Any) -> Optional[str]:
        return _validar_data_br(v)

    @field_validator("status")
    @classmethod
    def validar_status(cls, v: str) -> str:
        if v not in STATUS_VALIDOS:
            raise ValueError(f"Status inválido '{v}'. Permitidos: {STATUS_VALIDOS}")
        return v

    @field_validator(
        "valor_pago",
        "valor_reembolsado",
        "valor_glosado",
        "valor_reembolso_estimado_total",
        mode="before",
    )
    @classmethod
    def validar_valores_financeiros(cls, v: Any, info) -> float:
        return _arredondar_nao_negativo(v, info.field_name)

    @model_validator(mode="after")
    def aplicar_regras_cruzadas(self) -> ManifestCaso:
        doc = self.prestador_documento or ""
        if len(doc) == 11:
            self.codigo_irpf = "10"
        elif len(doc) == 14:
            self.codigo_irpf = "21"
        else:
            cod = (self.codigo_irpf or "").strip() or None
            if cod is not None and cod not in ("10", "21"):
                raise ValueError(f"codigo_irpf inválido '{cod}'. Esperado '10', '21' ou None.")
            self.codigo_irpf = cod

        if self.valor_pago > 0.0 and self.valor_reembolso_estimado_total > self.valor_pago:
            self.valor_reembolso_estimado_total = round(self.valor_pago, 2)

        return self
