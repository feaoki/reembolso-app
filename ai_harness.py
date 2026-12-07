#!/usr/bin/env python3
"""
Harness de IA para extração estruturada com Google Gemini (`google-genai`).

Centraliza:
- Lista de modelos Flash (`MODELOS_GEMINI`)
- Preparação multimodal (texto, inline até 4 MB, Files API acima de 4 MB com limpeza)
- Classificação de erros transitórios (500/502/503/504) e de cota (429)
- Loop de autocorreção via Pydantic `ValidationError` / JSON inválido
"""

from __future__ import annotations

import json
import mimetypes
import time
from pathlib import Path
from typing import Optional, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError

MODELOS_GEMINI: list[str] = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.7-flash"]
EXTENSOES_MULTIMODAL: set[str] = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
EXTENSOES_TEXTO: set[str] = {".txt", ".csv", ".md"}
LIMITE_INLINE_BYTES: int = 4 * 1024 * 1024  # 4 MB; acima disso usa Files API

TModel = TypeVar("TModel", bound=BaseModel)


def eh_erro_cota(exc: Exception) -> bool:
    """Identifica erros de limite de cota / rate limit (HTTP 429 / RESOURCE_EXHAUSTED)."""
    if isinstance(exc, genai_errors.APIError) and getattr(exc, "code", None) == 429:
        return True
    msg = str(exc).lower()
    return "429" in msg or "resource_exhausted" in msg or "quota" in msg


def eh_erro_temporario(exc: Exception) -> bool:
    """Identifica erros temporários de servidor/demanda (500/502/503/504)."""
    if isinstance(exc, genai_errors.APIError) and getattr(exc, "code", None) in (500, 502, 503, 504):
        return True
    msg = str(exc).lower()
    return "503" in msg or "unavailable" in msg or "high demand" in msg


def preparar_partes_gemini(
    client: genai.Client,
    arquivos: list[Path],
    pasta_origem: Path,
    prompt: str,
) -> tuple[list, list[str]]:
    """Prepara os conteúdos multimodais para o Gemini e retorna nomes enviados via Files API."""
    conteudos: list = [prompt]
    arquivos_uploaded: list[str] = []

    for arq in arquivos:
        ext = arq.suffix.lower()
        try:
            rel = str(arq.relative_to(pasta_origem)).replace("\\", "/")
        except ValueError:
            rel = arq.name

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


def executar_extracao_validada(
    client: genai.Client,
    arquivos: list[Path],
    prompt: str,
    schema_cls: Type[TModel],
    pasta_origem: Optional[Path] = None,
    max_retries_validacao: int = 2,
    temperature: float = 0.1,
) -> TModel:
    """
    Executa extração estruturada via Gemini com retry em 503, relançamento imediato
    em 429 (fallback) e loop de autocorreção quando Pydantic/JSON falhar.
    """
    base_dir = pasta_origem if pasta_origem is not None else (arquivos[0].parent if arquivos else Path("."))
    conteudos_base, uploaded_names = preparar_partes_gemini(client, arquivos, base_dir, prompt)
    ultimo_erro: Optional[Exception] = None

    try:
        for modelo in MODELOS_GEMINI:
            for tentativa_503 in range(2):
                conteudos_atuais = list(conteudos_base)
                try:
                    for tentativa_val in range(max_retries_validacao + 1):
                        response = client.models.generate_content(
                            model=modelo,
                            contents=conteudos_atuais,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json",
                                response_schema=schema_cls,
                                temperature=temperature,
                            ),
                        )
                        try:
                            return schema_cls.model_validate_json(response.text)
                        except (ValidationError, json.JSONDecodeError, ValueError) as val_exc:
                            ultimo_erro = val_exc
                            if tentativa_val >= max_retries_validacao:
                                break
                            print(
                                f"  [AUTOCORREÇÃO] {modelo} tentativa {tentativa_val + 1}/"
                                f"{max_retries_validacao}: {val_exc}"
                            )
                            conteudos_atuais = list(conteudos_base) + [
                                (
                                    "\nSua resposta anterior falhou na validação do schema:\n"
                                    f"{val_exc}\n\n"
                                    "Corrija exatamente os campos apontados e retorne apenas JSON válido."
                                )
                            ]
                    # Esgotou retries de validação neste modelo; tenta próximo modelo
                    break
                except Exception as exc:
                    ultimo_erro = exc
                    if eh_erro_cota(exc):
                        raise
                    if eh_erro_temporario(exc):
                        if tentativa_503 == 0:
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
