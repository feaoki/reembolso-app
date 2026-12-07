#!/usr/bin/env python3
"""Testes unitários do contrato executável Pydantic (schemas.py)."""

import unittest

from pydantic import ValidationError

from schemas import STATUS_VALIDOS, ManifestCaso


class TestManifestCaso(unittest.TestCase):
    def _base_manifest(self) -> dict:
        return {
            "case_id": "2026-08-04_Consulta_Clinica_Exemplo_550.00",
            "ano_calendario": 2026,
            "operadora": "itau_saude",
            "data_atendimento": "04/08/2026",
            "data_pagamento": "04/08/2026",
            "data_abertura": "10/08/2026",
            "data_reembolso": "18/08/2026",
            "beneficiario": "Paciente Exemplo",
            "prestador_nome": "CLINICA EXEMPLO LTDA",
            "prestador_documento": "12345678000199",
            "medico_responsavel": "Dr. Exemplo - CRM 123456",
            "codigo_irpf": "21",
            "numero_nota_fiscal": "1075",
            "valor_pago": 550.0,
            "valor_reembolsado": 271.35,
            "valor_glosado": 278.65,
            "motivo_glosa": "Evento pago conforme plano",
            "valor_reembolso_estimado_total": 271.35,
            "protocolo": "7136353043",
            "status": "CONCLUIDO",
            "procedimentos": [
                {
                    "tipo_servico": "CONSULTA MEDICA",
                    "codigo_trfsi": "00.01.0499",
                    "descricao_trfsi": "CONSULTA EM PEDIATRIA",
                    "quantidade": 1,
                    "quantidade_ch": 100,
                    "valor_reembolso_estimado": 271.35,
                    "evento_pago_operadora": "CONSULTA EM PEDIATRIA",
                    "valor_reembolsado": 271.35,
                    "valor_glosado": 278.65,
                    "motivo_glosa": "Evento pago conforme plano",
                }
            ],
            "documentos_encontrados": ["nf.pdf", "comprovante.png"],
            "documentos_faltantes": [],
        }

    def test_a_manifest_completo_valido(self) -> None:
        dados = self._base_manifest()
        modelo = ManifestCaso.model_validate(dados)
        self.assertEqual(modelo.status, "CONCLUIDO")
        self.assertEqual(modelo.codigo_irpf, "21")
        self.assertEqual(len(modelo.procedimentos), 1)
        self.assertEqual(modelo.procedimentos[0].valor_reembolsado, 271.35)

    def test_b_limpeza_cpf_cnpj_e_derivacao_codigo_irpf(self) -> None:
        dados_cpf = self._base_manifest()
        dados_cpf["prestador_documento"] = "123.456.789-01"
        dados_cpf["codigo_irpf"] = "21"  # deve corrigir para "10" (11 dígitos)
        modelo_cpf = ManifestCaso.model_validate(dados_cpf)
        self.assertEqual(modelo_cpf.prestador_documento, "12345678901")
        self.assertEqual(modelo_cpf.codigo_irpf, "10")

        dados_cnpj = self._base_manifest()
        dados_cnpj["prestador_documento"] = "12.345.678/0001-99"
        dados_cnpj["codigo_irpf"] = "10"  # deve corrigir para "21" (14 dígitos)
        modelo_cnpj = ManifestCaso.model_validate(dados_cnpj)
        self.assertEqual(modelo_cnpj.prestador_documento, "12345678000199")
        self.assertEqual(modelo_cnpj.codigo_irpf, "21")

    def test_c_teto_valor_reembolso_estimado_total(self) -> None:
        dados = self._base_manifest()
        dados["valor_pago"] = 250.00
        dados["valor_reembolso_estimado_total"] = 271.356
        modelo = ManifestCaso.model_validate(dados)
        self.assertEqual(modelo.valor_reembolso_estimado_total, 250.0)

    def test_d_rejeicao_datas_invalidas(self) -> None:
        for data_ruim in ("2026-12-05", "31/02/2026", "05/13/2026"):
            dados = self._base_manifest()
            dados["data_atendimento"] = data_ruim
            with self.assertRaises(ValidationError):
                ManifestCaso.model_validate(dados)

    def test_e_rejeicao_status_invalido(self) -> None:
        dados = self._base_manifest()
        dados["status"] = "STATUS_INEXISTENTE"
        with self.assertRaises(ValidationError):
            ManifestCaso.model_validate(dados)
        self.assertIn("SIMULACAO", STATUS_VALIDOS)

    def test_f_aceitacao_manifest_parcial_pendente_extracao(self) -> None:
        parcial = {
            "case_id": "2026-11-20_Caso_Fallback",
            "ano_calendario": 2026,
            "status": "PENDENTE_EXTRACAO_AGENTE",
            "documentos_encontrados": ["recibo.pdf"],
        }
        modelo = ManifestCaso.model_validate(parcial)
        self.assertEqual(modelo.status, "PENDENTE_EXTRACAO_AGENTE")
        self.assertEqual(modelo.valor_pago, 0.0)
        self.assertIsNone(modelo.codigo_irpf)
        self.assertEqual(modelo.procedimentos, [])

    def test_g_ignora_campos_internos_e_preserva_extras(self) -> None:
        dados = self._base_manifest()
        dados["_pasta_caso"] = "dados_reembolso/01_Prontos_para_Envio/teste"
        dados["_caminho_manifest"] = "dados_reembolso/01_Prontos_para_Envio/teste/manifest.json"
        dados["_pasta_origem_raiz"] = "01_Prontos_para_Envio"
        dados["origem_historica"] = "pasta_exemplo"

        dump = ManifestCaso.model_validate(dados).model_dump(mode="json")
        self.assertNotIn("_pasta_caso", dump)
        self.assertNotIn("_caminho_manifest", dump)
        self.assertNotIn("_pasta_origem_raiz", dump)
        self.assertEqual(dump.get("origem_historica"), "pasta_exemplo")

    def test_h_valores_none_explicitos_usam_defaults(self) -> None:
        dados = self._base_manifest()
        dados["ano_calendario"] = None
        dados["procedimentos"] = [
            {
                "tipo_servico": "EXAME",
                "quantidade": None,
                "quantidade_ch": None,
            }
        ]
        modelo = ManifestCaso.model_validate(dados)
        self.assertEqual(modelo.ano_calendario, 0)
        self.assertEqual(modelo.procedimentos[0].quantidade, 1)
        self.assertEqual(modelo.procedimentos[0].quantidade_ch, 0.0)


if __name__ == "__main__":
    unittest.main()
