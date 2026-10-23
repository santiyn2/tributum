"""Pruebas del calendario DIAN y de la consulta por lote.

Se ejecutan sin red y sin LLM:

    USAR_LLM=false ./venv/bin/python -m unittest discover -s backend/tests -v
"""

from __future__ import annotations

import io
import os
import sys
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "backend"))
os.environ["USAR_LLM"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from calendario import (  # noqa: E402
    sancion_estimada,
    vencimiento_renta_persona_natural,
    vencimiento_ultimo_digito,
)

CLIENTE = TestClient(app)
XML_EJEMPLO = (RAIZ / "ejemplos" / "factura_ubl_dian.xml").read_text(encoding="utf-8")


class CalendarioTests(unittest.TestCase):
    def _calendario(self, **parametros):
        return CLIENTE.get("/api/calendario", params=parametros)

    def test_fechas_de_renta_2026_segun_tabla_dian(self) -> None:
        # La DIAN publica 50 fechas para las 50 parejas de dos últimos dígitos.
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 1).isoformat(), "2026-08-12"
        )
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 2).isoformat(), "2026-08-12"
        )
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 26).isoformat(), "2026-08-31"
        )
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 56).isoformat(), "2026-09-21"
        )
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 67).isoformat(), "2026-10-01"
        )
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 99).isoformat(), "2026-10-26"
        )
        self.assertEqual(
            vencimiento_renta_persona_natural(2026, 0).isoformat(), "2026-10-26"
        )

    def test_ultimo_digito_usa_dias_habiles_y_festivos(self) -> None:
        # Febrero 2026: dígito 1 -> 7.º hábil (10), dígito 0 -> 16.º hábil (23).
        self.assertEqual(vencimiento_ultimo_digito(2026, 2, 1).day, 10)
        self.assertEqual(vencimiento_ultimo_digito(2026, 2, 5).day, 16)
        self.assertEqual(vencimiento_ultimo_digito(2026, 2, 0).day, 23)
        # Marzo 2026 salta el festivo del 23: el dígito 0 vence el 24.
        self.assertEqual(vencimiento_ultimo_digito(2026, 3, 0).day, 24)

    def test_respuesta_http_por_get(self) -> None:
        respuesta = self._calendario(
            nit="900123456", anio=2026, desde="2026-01-01", valor=10_000_000, meses=2
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["renta"], "2026-09-21")
        self.assertEqual(datos["retencion"], "2026-02-17")  # dígito 6 en febrero
        self.assertEqual(datos["iva"], "2026-03-17")  # dígito 6 en marzo
        self.assertEqual(datos["iva_retencion"], "2026-02-17")
        self.assertEqual(datos["uvt"], 49_799.0)
        self.assertEqual(datos["uvt_anio"], 2025)
        self.assertEqual(datos["sancion_estimada"], 1_000_000.0)

    def test_acepta_nit_con_digito_de_verificacion_y_post(self) -> None:
        respuesta = CLIENTE.post(
            "/api/calendario",
            params={"nit": "900123456-7", "anio": 2026, "desde": "2026-01-01"},
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["nit"], "900123456")
        self.assertEqual(datos["digito_verificacion"], 7)

    def test_sancion_minima_de_diez_uvt(self) -> None:
        # 5 % de 1.000.000 = 50.000 < 10 UVT (497.990): manda el mínimo.
        self.assertEqual(
            sancion_estimada(1_000_000, 1, uvt=49_799.0), 497_990.0
        )
        self.assertEqual(sancion_estimada(10_000_000, 2, uvt=49_799.0), 1_000_000.0)
        self.assertEqual(sancion_estimada(10_000_000, 0, uvt=49_799.0), 0.0)

    def test_parametros_invalidos_responden_422(self) -> None:
        self.assertEqual(self._calendario(nit="123", anio=2026).status_code, 422)
        self.assertEqual(self._calendario(nit="900123456", anio=2025).status_code, 422)
        self.assertEqual(
            self._calendario(nit="900123456", anio=2026, valor=-1).status_code, 422
        )
        self.assertEqual(
            self._calendario(nit="900123456", anio=2026, meses=61).status_code, 422
        )


class LoteTests(unittest.TestCase):
    def _xml(self, nombre: str = "factura.xml", contenido: str | None = None):
        return (nombre, (contenido or XML_EJEMPLO).encode("utf-8"), "application/xml")

    def test_varios_xml_por_multipart_ingreso(self) -> None:
        respuesta = CLIENTE.post(
            "/api/consultar_lote",
            files=[("archivos", self._xml("a.xml")), ("archivos", self._xml("b.xml"))],
            data={"rol": "ingreso"},
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["rol"], "ingreso")
        self.assertEqual(datos["total_archivos"], 2)
        self.assertEqual(datos["total_base"], 16_000_000.0)
        self.assertEqual(datos["total_retenciones"], 1_760_000.0)
        self.assertEqual(datos["total_ahorros"], 0.0)
        self.assertEqual(datos["total_neto"], 14_240_000.0)
        self.assertEqual(datos["distribucion_riesgo"]["verde"], 2)
        # Las alertas son códigos de auditoría, no referencias legales del motor.
        self.assertTrue(all("ET" not in alerta for alerta in datos["alertas"]))
        self.assertEqual(len(datos["facturas"]), 2)

    def test_rol_gasto_deduce_las_compras(self) -> None:
        respuesta = CLIENTE.post(
            "/api/consultar_lote",
            files=[("archivos", self._xml("a.xml")), ("archivos", self._xml("b.xml"))],
            data={"rol": "gasto"},
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["total_retenciones"], 0.0)
        self.assertEqual(datos["total_ahorros"], 5_600_000.0)
        self.assertTrue(all(factura["es_deducible"] for factura in datos["facturas"]))

    def test_zip_en_cuerpo_crudo(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as comprimido:
            comprimido.writestr("a.xml", XML_EJEMPLO)
            comprimido.writestr("leeme.txt", "no es una factura")
        respuesta = CLIENTE.post(
            "/api/consultar_lote",
            content=buffer.getvalue(),
            headers={"content-type": "application/zip"},
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        self.assertEqual(respuesta.json()["total_archivos"], 1)

    def test_xml_corrupto_se_ignora_sin_tumbar_el_lote(self) -> None:
        respuesta = CLIENTE.post(
            "/api/consultar_lote",
            files=[
                ("archivos", self._xml("buena.xml")),
                ("archivos", ("mala.xml", b"<factura><sin cerrar>", "application/xml")),
            ],
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["total_archivos"], 1)
        self.assertEqual(len(datos["ignorados"]), 1)
        self.assertEqual(datos["ignorados"][0]["codigo"], "xml_invalido")

    def test_zip_sin_xml_responde_400(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as comprimido:
            comprimido.writestr("leeme.txt", "sin facturas")
        respuesta = CLIENTE.post(
            "/api/consultar_lote",
            content=buffer.getvalue(),
            headers={"content-type": "application/zip"},
        )
        self.assertEqual(respuesta.status_code, 400, respuesta.text)

    def test_xml_mayor_a_dos_mb_responden_413(self) -> None:
        grande = b"x" * (2 * 1024 * 1024 + 1)
        respuesta = CLIENTE.post(
            "/api/consultar_lote",
            files=[("archivos", ("grande.xml", grande, "application/xml"))],
        )
        self.assertEqual(respuesta.status_code, 413, respuesta.text)
        self.assertEqual(respuesta.json()["codigo"], "archivo_demasiado_grande")

    def test_cargas_concurrentes_no_comparten_estado(self) -> None:
        """El frontend procesa ZIP/múltiples XML con 3 consultas en paralelo."""
        casos = [
            ("ingreso", "concurrente-1"),
            ("gasto", "concurrente-2"),
            ("ingreso", "concurrente-3"),
        ]

        def consultar(caso: tuple[str, str]) -> tuple[str, int, dict]:
            rol, trace_id = caso
            respuesta = CLIENTE.post(
                "/api/consultar_agente",
                files={"archivo": self._xml()},
                data={"rol": rol, "trace_id": trace_id},
            )
            return rol, respuesta.status_code, respuesta.json()

        with ThreadPoolExecutor(max_workers=3) as ejecutor:
            resultados = list(ejecutor.map(consultar, casos))

        for rol, estado, datos in resultados:
            self.assertEqual(estado, 200)
            self.assertEqual(datos["calculo"]["rol"], rol)
        # Cada traza es independiente: sólo ve sus propios eventos y su propio `fin`.
        for _, trace_id in casos:
            cuerpo = CLIENTE.get(f"/api/trazas/{trace_id}").text
            self.assertIn("event: fin", cuerpo)
            self.assertIn('"ok": true', cuerpo)


if __name__ == "__main__":
    unittest.main()
