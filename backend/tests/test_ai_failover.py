"""Pruebas de la cadena de failover del cerebro semántico.

Cadena esperada: Gemini directo → Gemini vía OpenRouter → analizador local.
No se hace ninguna llamada de red: los proveedores se sustituyen con mocks.

    USAR_LLM=false ./venv/bin/python -m unittest discover -s backend/tests -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "backend"))

import ai_agent  # noqa: E402
from errors import ErrorIntegracionIA  # noqa: E402

CONFIG_OPENROUTER = {
    "api_key": "sk-or-v1-prueba",
    "modelo": "google/gemini-2.5-flash",
    "base_url": "https://openrouter.ai/api/v1",
    "timeout": 5.0,
    "intentos": 1,
    "referer": "https://github.com/santiyn1/tributum",
    "titulo": "Tributum",
}

INTENCION_GEMINI = {
    "es_deducible": True,
    "tipo_concepto": "servicios técnicos de desarrollo de software",
    "explicacion_legal": "Deducible por relación de causalidad (Art. 107 ET).",
    "monto_gasto_declarado": None,
    "base_gravable": 8_000_000.0,
    "origen": "llm",
    "proveedor": "gemini",
    "modelo": "gemini-flash-latest",
    "advertencias": [],
}

INTENCION_OPENROUTER = {**INTENCION_GEMINI, "proveedor": "openrouter", "modelo": "google/gemini-2.5-flash"}

ENTORNO_IA = {
    "USAR_LLM": "true",
    "IA_ESTRICTA": "false",
    "GEMINI_API_KEY": "clave-gemini-prueba",
    "OPENROUTER_API_KEY": "sk-or-v1-prueba",
}


class _RespuestaFalsa:
    """Doble mínimo de ``httpx.Response`` para probar ``_llamar_openrouter``."""

    def __init__(self, cuerpo: dict) -> None:
        self._cuerpo = cuerpo
        self.text = json.dumps(cuerpo)

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._cuerpo


class _ClienteFalso:
    """Registra la petición POST que armaría el cliente de OpenRouter."""

    def __init__(self, contenido: str) -> None:
        self.llamadas: list[dict] = []
        self._contenido = contenido

    def post(self, url: str, **kwargs) -> _RespuestaFalsa:
        self.llamadas.append({"url": url, **kwargs})
        return _RespuestaFalsa(
            {
                "choices": [
                    {"message": {"role": "assistant", "content": self._contenido}}
                ]
            }
        )


class FailoverTests(unittest.TestCase):
    def test_gemini_directo_es_el_primer_intento(self) -> None:
        with patch.dict(os.environ, ENTORNO_IA, clear=False):
            with patch.object(ai_agent, "_analizar_con_gemini", return_value=INTENCION_GEMINI) as gemini:
                with patch.object(ai_agent, "_analizar_con_openrouter") as openrouter:
                    resultado = ai_agent.analizar_intencion(
                        "facturé 8 millones por desarrollo de software", "Art. 107 ET"
                    )

        self.assertEqual(resultado["proveedor"], "gemini")
        gemini.assert_called_once()
        openrouter.assert_not_called()

    def test_openrouter_es_el_segundo_intento(self) -> None:
        fallo = ErrorIntegracionIA("Gemini agotó la cuota", contexto={"proveedor": "gemini"})
        with patch.dict(os.environ, ENTORNO_IA, clear=False):
            with patch.object(ai_agent, "_analizar_con_gemini", side_effect=fallo):
                with patch.object(
                    ai_agent, "_analizar_con_openrouter", return_value=INTENCION_OPENROUTER
                ) as openrouter:
                    resultado = ai_agent.analizar_intencion("facturé 8 millones", "Art. 107 ET")

        self.assertEqual(resultado["proveedor"], "openrouter")
        openrouter.assert_called_once()

    def test_local_es_el_ultimo_recurso(self) -> None:
        fallo_gemini = ErrorIntegracionIA("sin cuota", contexto={"proveedor": "gemini"})
        fallo_openrouter = ErrorIntegracionIA("HTTP 503", contexto={"proveedor": "openrouter"})

        with patch.dict(os.environ, ENTORNO_IA, clear=False):
            with patch.object(ai_agent, "_analizar_con_gemini", side_effect=fallo_gemini):
                with patch.object(ai_agent, "_analizar_con_openrouter", side_effect=fallo_openrouter):
                    resultado = ai_agent.analizar_intencion(
                        "facturé 8 millones por honorarios profesionales", "Art. 107 ET"
                    )

        self.assertEqual(resultado["proveedor"], "local")
        self.assertEqual(resultado["origen"], "fallback")
        self.assertEqual(resultado["es_deducible"], True)
        motivo = " ".join(resultado["advertencias"])
        self.assertIn("Gemini", motivo)
        self.assertIn("OpenRouter", motivo)

    def test_ia_estricta_no_degrada_al_local(self) -> None:
        fallo = ErrorIntegracionIA("sin cuota", contexto={"proveedor": "gemini"})
        entorno = {**ENTORNO_IA, "IA_ESTRICTA": "true"}

        with patch.dict(os.environ, entorno, clear=False):
            with patch.object(ai_agent, "_analizar_con_gemini", side_effect=fallo):
                with patch.object(ai_agent, "_analizar_con_openrouter", side_effect=fallo):
                    with self.assertRaises(ErrorIntegracionIA) as contexto:
                        ai_agent.analizar_intencion("facturé 8 millones", "Art. 107 ET")

        self.assertEqual(contexto.exception.estado_http, 502)

    def test_sin_clave_de_openrouter_se_degrada_al_local(self) -> None:
        entorno = {**ENTORNO_IA, "OPENROUTER_API_KEY": ""}
        fallo = ErrorIntegracionIA("sin cuota", contexto={"proveedor": "gemini"})

        with patch.dict(os.environ, entorno, clear=False):
            with patch.object(ai_agent, "_analizar_con_gemini", side_effect=fallo):
                resultado = ai_agent.analizar_intencion("facturé 8 millones", "Art. 107 ET")

        self.assertEqual(resultado["proveedor"], "local")
        self.assertIn("sin OPENROUTER_API_KEY", " ".join(resultado["advertencias"]))


class OpenRouterTests(unittest.TestCase):
    def test_fuerza_json_y_usa_la_clave_configurada(self) -> None:
        cliente = _ClienteFalso(
            json.dumps(
                {
                    "es_deducible": True,
                    "tipo_concepto": "servicios técnicos",
                    "explicacion_legal": "Deducible (Art. 107 ET).",
                    "base_gravable": 8_000_000,
                    "monto_gasto": None,
                }
            )
        )

        contenido = ai_agent._llamar_openrouter(
            cliente, CONFIG_OPENROUTER, "facturé 8 millones", "Art. 107 ET"
        )

        self.assertIn("es_deducible", contenido)
        llamada = cliente.llamadas[0]
        self.assertEqual(llamada["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(llamada["headers"]["Authorization"], "Bearer sk-or-v1-prueba")
        self.assertEqual(llamada["json"]["response_format"], {"type": "json_object"})
        self.assertEqual(llamada["json"]["model"], "google/gemini-2.5-flash")
        self.assertEqual(llamada["json"]["temperature"], 0)
        self.assertEqual(llamada["timeout"], 5.0)

    def test_openrouter_aplica_la_guardia_matematica(self) -> None:
        contenido = json.dumps(
            {
                "es_deducible": True,
                "tipo_concepto": "servicios técnicos",
                "explicacion_legal": "La retención sería 880.000 sobre 8.000.000.",
            }
        )

        with patch.object(ai_agent, "_llamar_openrouter", return_value=contenido):
            resultado = ai_agent._analizar_con_openrouter(
                "facturé 8 millones", "Art. 107 ET", CONFIG_OPENROUTER
            )

        self.assertEqual(resultado["proveedor"], "openrouter")
        self.assertEqual(resultado["modelo"], "google/gemini-2.5-flash")
        self.assertTrue(resultado["advertencias"])
        self.assertIn("motor determinista", " ".join(resultado["advertencias"]))

    def test_error_de_red_degrada_sin_tumbar_la_cadena(self) -> None:
        class _ClienteQueFalla:
            def __enter__(self) -> "_ClienteQueFalla":
                return self

            def __exit__(self, *_excepcion: object) -> None:
                return None

            def post(self, *_args: object, **_kwargs: object) -> None:
                raise httpx.ConnectError("sin red")

        with patch.object(httpx, "Client", return_value=_ClienteQueFalla()):
            with self.assertRaises(ErrorIntegracionIA) as contexto:
                ai_agent._analizar_con_openrouter("hola", "", CONFIG_OPENROUTER)

        self.assertEqual(contexto.exception.contexto.get("proveedor"), "openrouter")

    def test_credencial_invalida_no_se_reintenta(self) -> None:
        peticion = httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")

        class _Cliente401:
            llamadas = 0

            def __enter__(self) -> "_Cliente401":
                return self

            def __exit__(self, *_excepcion: object) -> None:
                return None

            def post(self, *_args: object, **_kwargs: object) -> httpx.Response:
                type(self).llamadas += 1
                return httpx.Response(
                    401,
                    request=peticion,
                    text='{"error":{"message":"No auth credentials found","code":401}}',
                )

        config = {**CONFIG_OPENROUTER, "intentos": 2}
        with patch.object(httpx, "Client", return_value=_Cliente401()):
            with self.assertRaises(ErrorIntegracionIA):
                ai_agent._analizar_con_openrouter("hola", "", config)

        self.assertEqual(_Cliente401.llamadas, 1)


if __name__ == "__main__":
    unittest.main()
