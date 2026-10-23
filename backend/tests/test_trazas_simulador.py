"""Pruebas de las funciones «reales» del backend: salud, simulador, trazas y explicaciones.

Se ejecutan sin dependencias adicionales y sin red (``USAR_LLM=false``):

    USAR_LLM=false ./venv/bin/python -m unittest discover -s backend/tests -v
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "backend"))
os.environ["USAR_LLM"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from main import MAX_XML_BYTES, app  # noqa: E402
from tax_engine import calcular_impuesto_freelance  # noqa: E402
from trazas import BUS  # noqa: E402

CLIENTE = TestClient(app)

XML_EJEMPLO = (RAIZ / "ejemplos" / "factura_ubl_dian.xml").read_text(encoding="utf-8")
CLAVES_EXPLICACIONES = {"base", "iva", "total", "retencion", "deducible", "ahorro", "neto"}


def _post_xml(rol: str = "ingreso", mensaje: str | None = None, trace_id: str | None = None) -> dict:
    datos = {"rol": rol}
    if mensaje:
        datos["mensaje"] = mensaje
    if trace_id:
        datos["trace_id"] = trace_id
    respuesta = CLIENTE.post(
        "/api/consultar_agente",
        files={"archivo": ("factura.xml", XML_EJEMPLO.encode("utf-8"), "application/xml")},
        data=datos,
    )
    if respuesta.status_code != 200:
        raise AssertionError(f"HTTP {respuesta.status_code}: {respuesta.text[:500]}")
    return respuesta.json()


class SaludTests(unittest.TestCase):
    def test_anuncia_trazas_y_simulador(self) -> None:
        datos = CLIENTE.get("/api/salud").json()
        self.assertIs(datos["trazas"], True)
        self.assertIs(datos["simulador"], True)
        self.assertIn("version", datos)


class SimuladorTests(unittest.TestCase):
    def _simular(self, **cuerpo) -> dict:
        respuesta = CLIENTE.post("/api/simular", json=cuerpo)
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        return respuesta.json()

    def test_coincide_al_peso_con_el_motor(self) -> None:
        esperado = calcular_impuesto_freelance(
            12_000_000, True, "honorarios", gasto_deducible=2_000_000
        )
        datos = self._simular(
            ingreso=12_000_000,
            gasto=2_000_000,
            rol="ingreso",
            categoria_concepto="honorarios",
            es_deducible=True,
        )
        self.assertEqual(datos["retencion_fuente"], esperado["retencion_fuente"])
        self.assertEqual(datos["ahorro_por_deduccion"], esperado["ahorro_por_deduccion"])
        self.assertEqual(datos["costo_neto"], esperado["costo_neto"])
        # Honorarios = 10 % según el motor determinista (fuente única de las cifras).
        self.assertEqual(datos["retencion_fuente"], 1_200_000.0)

    def test_rol_gasto_deduce_el_gasto_como_base(self) -> None:
        datos = self._simular(
            ingreso=12_000_000,
            gasto=2_000_000,
            rol="gasto",
            categoria_concepto="servicios_tecnicos",
            es_deducible=True,
        )
        self.assertEqual(datos["retencion_fuente"], 0.0)
        self.assertEqual(datos["ahorro_por_deduccion"], 700_000.0)
        self.assertEqual(datos["costo_neto"], 2_000_000.0)

    def test_exportacion_sin_retencion(self) -> None:
        datos = self._simular(ingreso=8_000_000, gasto=0, rol="ingreso", exportacion=True)
        self.assertEqual(datos["retencion_fuente"], 0.0)
        self.assertEqual(datos["costo_neto"], 8_000_000.0)

    def test_rangos_invalidos_responden_422(self) -> None:
        self.assertEqual(CLIENTE.post("/api/simular", json={"ingreso": -1}).status_code, 422)
        self.assertEqual(
            CLIENTE.post("/api/simular", json={"ingreso": 1, "gasto": -5}).status_code, 422
        )
        self.assertEqual(
            CLIENTE.post("/api/simular", json={"ingreso": 1_000_000_000_001}).status_code, 422
        )
        self.assertEqual(CLIENTE.post("/api/simular", json={}).status_code, 422)


class ExplicacionesTests(unittest.TestCase):
    def test_todas_las_cifras_tienen_ficha(self) -> None:
        datos = _post_xml(mensaje="facturé 8 millones y gasté 2 millones")
        explicaciones = datos.get("explicaciones") or {}
        self.assertEqual(set(explicaciones), CLAVES_EXPLICACIONES)
        for clave, ficha in explicaciones.items():
            self.assertTrue(ficha["formula"], clave)
            self.assertIsInstance(ficha["articulos"], list)
            self.assertTrue(ficha["articulos"], clave)
            self.assertIn("ref", ficha["articulos"][0])
        self.assertIn("Art. 383 ET", [a["ref"] for a in explicaciones["retencion"]["articulos"]])
        self.assertIn("Art. 241 ET", [a["ref"] for a in explicaciones["ahorro"]["articulos"]])
        self.assertIn("8000000.00", explicaciones["retencion"]["formula"])
        self.assertEqual(explicaciones["ahorro"]["fragmento_rag"]["fuente"], "normativa.md")

    def test_consulta_textual_tambien_explica(self) -> None:
        respuesta = CLIENTE.post(
            "/api/consultar_agente",
            json={"mensaje": "facturé 10 millones y gasté 3 millones en software"},
        )
        self.assertEqual(respuesta.status_code, 200, respuesta.text)
        datos = respuesta.json()
        self.assertEqual(datos["tipo_consulta"], "calculo_texto")
        self.assertEqual(set(datos["explicaciones"]), CLAVES_EXPLICACIONES)
        self.assertTrue(datos["explicaciones"]["neto"]["formula"])

    def test_factura_de_gasto_cita_iva_descontable(self) -> None:
        datos = _post_xml(rol="gasto")
        refs = [articulo["ref"] for articulo in datos["explicaciones"]["iva"]["articulos"]]
        self.assertIn("Art. 485 ET", refs)


class LimiteTamanoTests(unittest.TestCase):
    def test_xml_mayor_a_dos_mb_responde_413(self) -> None:
        grande = b"x" * (MAX_XML_BYTES + 1)
        respuesta = CLIENTE.post(
            "/api/consultar_agente",
            files={"archivo": ("grande.xml", grande, "application/xml")},
        )
        self.assertEqual(respuesta.status_code, 413, respuesta.text)
        cuerpo = respuesta.json()
        self.assertEqual(cuerpo["codigo"], "archivo_demasiado_grande")
        self.assertIn("2 MB", cuerpo["detail"])


class TrazasTests(unittest.TestCase):
    def test_replay_y_fin_sin_conexion_previa(self) -> None:
        trace_id = "test-replay-1"
        BUS.emitir(trace_id, "parseo", "UBL", "XML leído", loop=None)
        BUS.emitir(trace_id, "motor", "TAX", "retención 880.000", loop=None)
        BUS.finalizar(trace_id, True, loop=None)

        respuesta = CLIENTE.get(f"/api/trazas/{trace_id}")
        self.assertEqual(respuesta.status_code, 200)
        self.assertIn("text/event-stream", respuesta.headers["content-type"])
        self.assertEqual(respuesta.headers["cache-control"], "no-cache")
        self.assertEqual(respuesta.headers["x-accel-buffering"], "no")
        cuerpo = respuesta.text
        self.assertIn("event: traza", cuerpo)
        self.assertIn('"etapa": "parseo"', cuerpo)
        self.assertIn("event: fin", cuerpo)
        self.assertIn('"ok": true', cuerpo)

    def test_consulta_con_trace_id_genera_eventos_y_fin(self) -> None:
        trace_id = "test-consulta-2"
        _post_xml(mensaje="facturé 8 millones y gasté 2 millones", trace_id=trace_id)

        cuerpo = CLIENTE.get(f"/api/trazas/{trace_id}").text
        etapas = [
            json.loads(linea[len("data: ") :])["etapa"]
            for linea in cuerpo.splitlines()
            if linea.startswith("data: ") and '"etapa"' in linea
        ]
        self.assertEqual(
            etapas[:6],
            ["parseo", "rag", "interpretacion", "clasificacion", "motor", "calculo"],
        )
        self.assertIn("event: fin", cuerpo)
        self.assertIn('"ok": true', cuerpo)

    def test_trace_id_invalido_responde_400(self) -> None:
        self.assertEqual(CLIENTE.get("/api/trazas/no%20valido").status_code, 400)
        self.assertEqual(CLIENTE.get("/api/trazas/" + "x" * 65).status_code, 400)

    def test_sin_trace_id_la_consulta_no_cambia(self) -> None:
        datos = _post_xml()
        self.assertEqual(datos["status"], "ok")
        self.assertEqual(datos["tipo_consulta"], "comprobante")

    def test_emision_en_vivo_desde_un_hilo(self) -> None:
        trace_id = "test-vivo-3"

        async def escenario() -> list[str]:
            loop = asyncio.get_running_loop()
            generador = BUS.transmitir(trace_id)

            def emitir() -> None:
                BUS.emitir(trace_id, "parseo", "UBL", "uno", loop=loop)
                BUS.finalizar(trace_id, True, loop=loop)

            tarea = asyncio.create_task(asyncio.to_thread(emitir))
            salida = [fragmento async for fragmento in generador]
            await tarea
            return salida

        salida = asyncio.run(escenario())
        texto = "".join(salida)
        self.assertIn('"mensaje": "uno"', texto)
        self.assertIn("event: fin", texto)


if __name__ == "__main__":
    unittest.main()
