"""Pruebas de regresión del parser tolerante y del radar de riesgo fiscal.

Se ejecutan sin dependencias adicionales:

    ./venv/bin/python -m unittest discover -s backend/tests -v

El flujo HTTP usa ``fastapi.testclient`` y fuerza ``USAR_LLM=false`` para que el
resultado sea determinista (no consume cuotas de Gemini/Groq).
"""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "backend"))
os.environ["USAR_LLM"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from rag_legal import buscar_sustento_legal_detallado  # noqa: E402
from riesgo_fiscal import evaluar_riesgo_fiscal  # noqa: E402
from xml_parser import parsear_factura  # noqa: E402

CLIENTE = TestClient(app)


def _leer(nombre: str) -> str:
    return (RAIZ / "ejemplos" / nombre).read_text(encoding="utf-8")


def _post_xml(nombre: str, rol: str) -> dict:
    contenido = _leer(nombre).encode("utf-8")
    respuesta = CLIENTE.post(
        "/api/consultar_agente",
        files={"archivo": (nombre, contenido, "application/xml")},
        data={"rol": rol},
    )
    if respuesta.status_code != 200:
        raise AssertionError(f"HTTP {respuesta.status_code}: {respuesta.text[:500]}")
    return respuesta.json()


def _alertas(datos: dict) -> set[str]:
    return {alerta["codigo"] for alerta in datos.get("alertas", [])}


class ParserToleranteTests(unittest.TestCase):
    def test_factura_spa_valida_extrae_montos(self) -> None:
        factura = parsear_factura(_leer("factura_spa.xml"))
        self.assertEqual(factura.formato, "UBL_DIAN")
        self.assertEqual(factura.numero, "SPA-0001")
        self.assertEqual(factura.base_gravable, 1_200_000.0)
        self.assertEqual(factura.iva_monto, 228_000.0)
        self.assertEqual(factura.total, 1_428_000.0)
        self.assertEqual(factura.emisor_nit, "9014552212")
        self.assertIn("spa", (factura.concepto or "").lower())
        self.assertEqual(factura.advertencias, ())

    def test_variante_de_proveedor_se_repara_sin_mismatched_tag(self) -> None:
        factura = parsear_factura(_leer("factura_spa_variante.xml"))
        # Mismos valores que la factura bien formada, pese a mayúsculas distintas,
        # etiqueta sin cerrar, ampersand suelto y prefijo cbc sin declarar.
        self.assertEqual(factura.numero, "SPA-0002")
        self.assertEqual(factura.base_gravable, 1_200_000.0)
        self.assertEqual(factura.iva_monto, 228_000.0)
        self.assertEqual(factura.total, 1_428_000.0)
        self.assertTrue(any("repar" in aviso.lower() for aviso in factura.advertencias))
        self.assertIn("masaje relajante", (factura.concepto or "").lower())

    def test_cierre_con_mayusculas_distintas(self) -> None:
        xml = (
            '<Invoice xmlns:cbc="urn:cbc" xmlns:cac="urn:cac">'
            "<cbc:ID>OK-1</cbc:ID><cac:InvoiceLine>"
            "<cbc:LineExtensionAmount>1000</cbc:LineExtensionAmount>"
            "</CAC:invoiceline></Invoice>"
        )
        factura = parsear_factura(xml)
        self.assertEqual(factura.numero, "OK-1")
        self.assertEqual(factura.base_gravable, 1000.0)


class RiesgoFiscalTests(unittest.TestCase):
    def test_spa_es_riesgo_alto_y_no_deducible(self) -> None:
        riesgo = evaluar_riesgo_fiscal("Servicio de spa, masaje relajante y descanso personal")
        self.assertEqual(riesgo.nivel, "rojo")
        self.assertTrue(riesgo.no_deducible)
        self.assertEqual(riesgo.categoria, "spa_bienestar")
        self.assertTrue(any("Art. 107" in referencia for referencia in riesgo.referencias_legales))
        self.assertTrue(any("648" in referencia for referencia in riesgo.referencias_legales))
        self.assertIn("inexactitud", (riesgo.mensaje or "").lower())

    def test_tecnologia_es_riesgo_verde(self) -> None:
        riesgo = evaluar_riesgo_fiscal(
            "Monitor ultrawide y teclado para desarrollo de software backend"
        )
        self.assertEqual(riesgo.nivel, "verde")
        self.assertFalse(riesgo.no_deducible)

    def test_coincidencia_es_palabra_completa(self) -> None:
        # Evita falsos positivos por subcadenas: spa/espacio, ocio/negocio, bar/barato.
        self.assertEqual(evaluar_riesgo_fiscal("espacio de trabajo").nivel, "verde")
        self.assertEqual(evaluar_riesgo_fiscal("negocio de consultoría").nivel, "verde")
        self.assertEqual(evaluar_riesgo_fiscal("Europa").nivel, "verde")
        self.assertEqual(evaluar_riesgo_fiscal("un barato monitor").nivel, "verde")
        self.assertEqual(evaluar_riesgo_fiscal("compra de ropa").nivel, "rojo")

    def test_servicio_profesional_para_cliente_no_es_gasto_personal(self) -> None:
        # El término describe al cliente del servicio, no un consumo del contribuyente.
        self.assertEqual(
            evaluar_riesgo_fiscal("Desarrollo de software para restaurante y hotel").nivel, "verde"
        )
        self.assertEqual(evaluar_riesgo_fiscal("Consultoría para spa").nivel, "verde")
        self.assertEqual(evaluar_riesgo_fiscal("Sistema de reservas para el hotel").nivel, "verde")
        # Si el término es el objeto del gasto, sí es riesgo alto.
        self.assertEqual(evaluar_riesgo_fiscal("Servicio de spa para el personal").nivel, "rojo")
        self.assertEqual(evaluar_riesgo_fiscal("Hotel para la familia").nivel, "rojo")
        self.assertEqual(evaluar_riesgo_fiscal("gasté en un restaurante").nivel, "rojo")

    def test_rag_recupera_causalidad_o_inexactitud(self) -> None:
        sustento = buscar_sustento_legal_detallado(
            "spa masaje descanso personal no deducible relacion de causalidad sancion inexactitud"
        )
        self.assertTrue(sustento.titulo.startswith("Art."))
        self.assertIn("107", sustento.titulo + sustento.fragmento + str(sustento.puntaje))
        self.assertIn("648", (RAIZ / "backend" / "normativa.md").read_text(encoding="utf-8"))


class EndpointRiesgoTests(unittest.TestCase):
    def test_spa_como_compra_pinta_rojo_y_rechaza_deduccion(self) -> None:
        datos = _post_xml("factura_spa.xml", "gasto")
        self.assertEqual(datos["estado"], "invalido")
        self.assertLessEqual(datos["puntaje"], 60)
        self.assertEqual(datos["riesgo_fiscal"]["nivel"], "rojo")
        self.assertEqual(datos["riesgo_fiscal"]["categoria"], "spa_bienestar")
        self.assertTrue(datos["riesgo_fiscal"]["no_deducible"])
        self.assertFalse(datos["calculo"]["es_deducible"])
        self.assertEqual(datos["calculo"]["base_deducible"], 0)
        self.assertEqual(datos["calculo"]["ahorro_por_deduccion"], 0)
        self.assertTrue({"GASTO_SIN_CAUSALIDAD", "SANCION_INEXACTITUD"} <= _alertas(datos))
        self.assertTrue(
            any("Art. 107" in referencia for referencia in datos["calculo"]["referencias_legales"])
        )
        self.assertIn("relación de causalidad", datos["mensaje"])
        self.assertIn("inexactitud", datos["mensaje"].lower())

    def test_variante_reparada_tambien_pinta_rojo(self) -> None:
        datos = _post_xml("factura_spa_variante.xml", "gasto")
        self.assertEqual(datos["riesgo_fiscal"]["nivel"], "rojo")
        self.assertFalse(datos["calculo"]["es_deducible"])
        self.assertEqual(datos["calculo"]["ahorro_por_deduccion"], 0)
        self.assertIn("PARSER_ADVERTENCIA", _alertas(datos))

    def test_spa_como_ingreso_igualmente_alerta(self) -> None:
        # El requisito es que al cargar una factura de este tipo el radar sea rojo,
        # aunque el rol por defecto sea ingreso.
        datos = _post_xml("factura_spa.xml", "ingreso")
        self.assertEqual(datos["riesgo_fiscal"]["nivel"], "rojo")
        self.assertTrue({"GASTO_SIN_CAUSALIDAD", "SANCION_INEXACTITUD"} <= _alertas(datos))

    def test_tecnologia_como_compra_sigue_deducible(self) -> None:
        datos = _post_xml("factura_ubl_dian.xml", "gasto")
        self.assertEqual(datos["riesgo_fiscal"]["nivel"], "verde")
        self.assertEqual(datos["estado"], "valido")
        self.assertTrue(datos["calculo"]["es_deducible"])
        self.assertEqual(datos["calculo"]["ahorro_por_deduccion"], 2_800_000)
        self.assertNotIn("GASTO_SIN_CAUSALIDAD", _alertas(datos))

    def test_texto_con_gasto_personal_pinta_rojo(self) -> None:
        respuesta = CLIENTE.post(
            "/api/consultar_agente",
            json={"mensaje": "facturé 8000000 y gasté 500000 en un spa con masaje"},
        )
        self.assertEqual(respuesta.status_code, 200)
        datos = respuesta.json()
        self.assertEqual(datos["tipo_consulta"], "calculo_texto")
        self.assertEqual(datos["riesgo_fiscal"]["nivel"], "rojo")
        self.assertFalse(datos["calculo"]["es_deducible"])
        self.assertEqual(datos["calculo"]["ahorro_por_deduccion"], 0)

    def test_texto_con_gasto_tecnologico_sigue_deducible(self) -> None:
        respuesta = CLIENTE.post(
            "/api/consultar_agente",
            json={"mensaje": "facturé 8 millones y compré equipos por 2 millones"},
        )
        datos = respuesta.json()
        self.assertEqual(datos["riesgo_fiscal"]["nivel"], "verde")
        self.assertTrue(datos["calculo"]["es_deducible"])
        self.assertEqual(datos["calculo"]["ahorro_por_deduccion"], 700_000)


if __name__ == "__main__":
    unittest.main()
