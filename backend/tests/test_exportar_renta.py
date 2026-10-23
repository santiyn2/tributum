"""Pruebas de POST /api/exportar_renta: declaración consolidada en Excel.

El libro se construye en memoria, así que la prueba lo vuelve a abrir con
``openpyxl`` para verificar hojas, cifras y estilos sin tocar el disco.

    USAR_LLM=false ./venv/bin/python -m unittest discover -s backend/tests -v
"""

from __future__ import annotations

import io
import os
import sys
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "backend"))
os.environ["USAR_LLM"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from main import MEDIA_TYPE_XLSX, app  # noqa: E402

CLIENTE = TestClient(app)

MOVIMIENTOS = [
    {
        "fecha": "2026-10-01",
        "concepto": "Desarrollo de software backend",
        "base_ingreso": 10_000_000,
        "gasto_deducible": 2_000_000,
        "retencion": 1_100_000,
        "ahorro": 700_000,
        "total_neto": 8_900_000,
        "rol": "ingreso",
        "moneda": "COP",
    },
    {
        "fecha": "2026-10-05",
        "concepto": "Monitor y teclado",
        "base_ingreso": 0,
        "gasto_deducible": 1_500_000,
        "retencion": 0,
        "ahorro": 525_000,
        "total_neto": 1_500_000,
        "rol": "gasto",
        "moneda": "COP",
    },
]


def _descargar(cuerpo=None, **cuerpo_extra) -> tuple[object, bytes]:
    payload = cuerpo if cuerpo is not None else cuerpo_extra
    respuesta = CLIENTE.post("/api/exportar_renta", json=payload)
    if respuesta.status_code != 200:
        raise AssertionError(f"HTTP {respuesta.status_code}: {respuesta.text[:500]}")
    return respuesta, respuesta.content


class ExportarRentaTests(unittest.TestCase):
    def test_genera_dos_hojas_con_resumen_y_detalle(self) -> None:
        _, contenido = _descargar(
            movimientos=MOVIMIENTOS,
            contribuyente="Santi",
            nit="900123456-7",
            anio_gravable=2026,
        )
        libro = load_workbook(io.BytesIO(contenido))
        self.assertEqual(
            libro.sheetnames, ["Resumen Formulario 210", "Detalle de Movimientos"]
        )

        resumen = libro["Resumen Formulario 210"]
        self.assertEqual(resumen["A1"].value, "DECLARACIÓN DE RENTA · FORMULARIO 210")
        self.assertIn("0D3A12", str(resumen["A1"].fill.fgColor.rgb).upper())
        self.assertIn("FFFFFF", str(resumen["A1"].font.color.rgb).upper())

        # Ingresos 10M, gastos 3.5M, renta 6.5M, impuesto 35% = 2.275M,
        # retenciones 1.1M y saldo a pagar 1.175M.
        cifras = {
            resumen.cell(row=fila, column=1).value: resumen.cell(row=fila, column=4).value
            for fila in range(11, 18)
        }
        self.assertEqual(cifras["Total ingresos brutos"], 10_000_000)
        self.assertEqual(cifras["(−) Total gastos deducibles"], 3_500_000)
        self.assertEqual(cifras["Renta líquida (base gravable)"], 6_500_000)
        self.assertIn("Impuesto estimado (35 %)", cifras)
        self.assertEqual(cifras["Total retenciones en la fuente"], 1_100_000)
        self.assertEqual(cifras["Saldo a pagar (estimado)"], 1_175_000)
        self.assertEqual(resumen["D11"].number_format, "$ #,##0.00")

        detalle = libro["Detalle de Movimientos"]
        self.assertEqual(
            [detalle.cell(row=4, column=col).value for col in range(1, 8)],
            [
                "Fecha",
                "Concepto",
                "Base Ingreso",
                "Gasto Deducible",
                "Retención",
                "Ahorro",
                "Total Neto",
            ],
        )
        self.assertEqual(detalle["B5"].value, "Desarrollo de software backend")
        self.assertEqual(detalle["C5"].value, 10_000_000)
        self.assertEqual(detalle["F5"].value, 700_000)
        self.assertEqual(detalle["C6"].value, 0)
        self.assertEqual(detalle["D6"].value, 1_500_000)
        self.assertEqual(detalle["C7"].value, 10_000_000)  # fila de totales
        self.assertEqual(detalle["D7"].value, 3_500_000)

    def test_acepta_la_lista_sola_y_las_claves_del_motor(self) -> None:
        respuesta, contenido = _descargar(
            [
                {
                    "base_gravable": 5_000_000,
                    "base_deducible": 1_000_000,
                    "retencion_fuente": 550_000,
                    "ahorro_por_deduccion": 350_000,
                    "costo_neto": 4_450_000,
                    "tipo_concepto": "honorarios",
                }
            ]
        )
        self.assertEqual(respuesta.headers["content-type"], MEDIA_TYPE_XLSX)
        libro = load_workbook(io.BytesIO(contenido))
        detalle = libro["Detalle de Movimientos"]
        self.assertEqual(detalle["B5"].value, "honorarios")
        self.assertEqual(detalle["C5"].value, 5_000_000)
        self.assertEqual(detalle["E5"].value, 550_000)

    def test_historial_vacio_es_400(self) -> None:
        respuesta = CLIENTE.post("/api/exportar_renta", json={"movimientos": []})
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()["codigo"], "solicitud_invalida")

    def test_concepto_no_se_convierte_en_formula(self) -> None:
        formula = "=HYPERLINK(\"http://malicioso\",\"clic\")"
        _, contenido = _descargar(
            movimientos=[{**MOVIMIENTOS[0], "concepto": formula}]
        )
        detalle = load_workbook(io.BytesIO(contenido))["Detalle de Movimientos"]
        self.assertEqual(detalle["B5"].value, formula)
        self.assertEqual(detalle["B5"].data_type, "s")

    def test_content_disposition_es_un_adjunto_xlsx(self) -> None:
        respuesta, contenido = _descargar(movimientos=MOVIMIENTOS)
        self.assertEqual(respuesta.headers["content-type"], MEDIA_TYPE_XLSX)
        self.assertIn("attachment", respuesta.headers["content-disposition"])
        self.assertTrue(respuesta.headers["content-disposition"].endswith(".xlsx\""))
        self.assertEqual(int(respuesta.headers["content-length"]), len(contenido))
        self.assertEqual(respuesta.headers["cache-control"], "no-store")
        self.assertEqual(contenido[:2], b"PK")  # firma de un ZIP/OOXML


if __name__ == "__main__":
    unittest.main()
