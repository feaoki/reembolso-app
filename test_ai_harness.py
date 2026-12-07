#!/usr/bin/env python3
"""Testes unitários do harness de IA (ai_harness.py) com mocks (sem chamadas reais à API)."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pydantic import BaseModel

import ai_harness as ah


class _SchemaSimples(BaseModel):
    nome: str
    valor: float


class TestAiHarness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.arq_txt = self.tmp_dir / "nota.txt"
        self.arq_txt.write_text("Nota fiscal exemplo R$ 100,00", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_a_extracao_valida_primeira_tentativa(self) -> None:
        client = MagicMock()
        client.models.generate_content.return_value = SimpleNamespace(
            text=json.dumps({"nome": "Clinica Exemplo", "valor": 100.0})
        )

        res = ah.executar_extracao_validada(
            client=client,
            arquivos=[self.arq_txt],
            prompt="Extraia os dados.",
            schema_cls=_SchemaSimples,
            pasta_origem=self.tmp_dir,
        )
        self.assertEqual(res.nome, "Clinica Exemplo")
        self.assertEqual(res.valor, 100.0)
        self.assertEqual(client.models.generate_content.call_count, 1)

    def test_b_loop_autocorrecao_validation_error(self) -> None:
        client = MagicMock()
        # 1ª resposta: JSON inválido/incompleto (falta 'valor'); 2ª resposta: válida
        client.models.generate_content.side_effect = [
            SimpleNamespace(text=json.dumps({"nome": "Clinica Exemplo"})),
            SimpleNamespace(text=json.dumps({"nome": "Clinica Exemplo", "valor": 250.5})),
        ]

        res = ah.executar_extracao_validada(
            client=client,
            arquivos=[self.arq_txt],
            prompt="Extraia os dados.",
            schema_cls=_SchemaSimples,
            pasta_origem=self.tmp_dir,
            max_retries_validacao=2,
        )
        self.assertEqual(res.valor, 250.5)
        self.assertEqual(client.models.generate_content.call_count, 2)

        segunda_chamada_contents = client.models.generate_content.call_args_list[1].kwargs["contents"]
        texto_correcao = "\n".join(str(x) for x in segunda_chamada_contents)
        self.assertIn("Sua resposta anterior falhou na validação do schema", texto_correcao)
        self.assertIn("valor", texto_correcao)

    @patch("ai_harness.time.sleep", return_value=None)
    def test_c_erro_temporario_503_retry_e_troca_modelo(self, mock_sleep: MagicMock) -> None:
        client = MagicMock()
        # 2 falhas 503 no primeiro modelo (retry 1 + troca de modelo) -> sucesso no 2º modelo
        client.models.generate_content.side_effect = [
            RuntimeError("503 UNAVAILABLE: high demand"),
            RuntimeError("503 UNAVAILABLE: high demand"),
            SimpleNamespace(text=json.dumps({"nome": "Clinica OK", "valor": 300.0})),
        ]

        res = ah.executar_extracao_validada(
            client=client,
            arquivos=[self.arq_txt],
            prompt="Extraia os dados.",
            schema_cls=_SchemaSimples,
            pasta_origem=self.tmp_dir,
        )
        self.assertEqual(res.nome, "Clinica OK")
        self.assertEqual(client.models.generate_content.call_count, 3)
        mock_sleep.assert_called_once_with(2)
        modelos_usados = [
            c.kwargs["model"] for c in client.models.generate_content.call_args_list
        ]
        self.assertEqual(modelos_usados[0], ah.MODELOS_GEMINI[0])
        self.assertEqual(modelos_usados[1], ah.MODELOS_GEMINI[0])
        self.assertEqual(modelos_usados[2], ah.MODELOS_GEMINI[1])

    def test_d_erro_cota_429_interrompe_imediatamente(self) -> None:
        client = MagicMock()
        client.models.generate_content.side_effect = RuntimeError(
            "429 RESOURCE_EXHAUSTED: quota exceeded"
        )

        with self.assertRaises(RuntimeError):
            ah.executar_extracao_validada(
                client=client,
                arquivos=[self.arq_txt],
                prompt="Extraia os dados.",
                schema_cls=_SchemaSimples,
                pasta_origem=self.tmp_dir,
            )
        self.assertEqual(client.models.generate_content.call_count, 1)


if __name__ == "__main__":
    unittest.main()
