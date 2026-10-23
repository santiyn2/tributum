"""Declaración de Renta consolidada en Excel, generada 100 % en memoria.

Este módulo no conoce FastAPI ni toca el disco: recibe los movimientos ya
normalizados del historial de la sesión y devuelve los bytes de un ``.xlsx``
listo para descargar. La privacidad es parte del contrato: nada se escribe en
``/tmp`` ni en el servidor, y los logs del endpoint sólo registran conteos.

La aritmética del resumen es deliberadamente determinista y conservadora:

* Ingresos brutos  = suma de las bases de los movimientos con rol ``ingreso``.
* Gastos deducibles = suma de las bases deducibles de todos los movimientos.
* Renta líquida     = max(ingresos − gastos, 0).
* Impuesto estimado = renta líquida × tasa marginal (``TASA_MARGINAL_RENTA``).
* Saldo             = impuesto estimado − retenciones (a pagar si es ≥ 0).
"""

from __future__ import annotations

import io
import os
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import TYPE_CHECKING, Any, Sequence

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.properties import PageSetupProperties
from openpyxl.worksheet.worksheet import Worksheet

if TYPE_CHECKING:  # pragma: no cover - sólo para tipado
    from models import MovimientoRenta

# Paleta corporativa de la declaración.
VERDE_OSCURO = "0D3A12"
VERDE_MEDIO = "1F5C2A"
VERDE_CLARO = "DCEFDC"
VERDE_SUAVE = "F3F9F3"
AMARILLO = "FFEE99"
GRIS_BORDE = "B9C9B9"
BLANCO = "FFFFFF"
GRIS_TEXTO = "5D6B5D"

FORMATO_MONEDA = "$ #,##0.00"
FORMATO_FECHA = "dd/mm/yyyy"

ANCHO_HOJA_1 = {"A": 32, "B": 18, "C": 18, "D": 24}
ANCHO_HOJA_2 = {"A": 14, "B": 46, "C": 18, "D": 20, "E": 18, "F": 18, "G": 20}

TITULO_RESUMEN = "DECLARACIÓN DE RENTA · FORMULARIO 210"
TITULO_DETALLE = "DETALLE DE MOVIMIENTOS DE LA SESIÓN"

BORDE_FINO = Border(
    left=Side(style="thin", color=GRIS_BORDE),
    right=Side(style="thin", color=GRIS_BORDE),
    top=Side(style="thin", color=GRIS_BORDE),
    bottom=Side(style="thin", color=GRIS_BORDE),
)


# --------------------------------------------------------------------------- #
# Utilidades numéricas y de formato
# --------------------------------------------------------------------------- #
def _decimal(valor: Any) -> Decimal:
    """Convierte un número del JSON a ``Decimal`` sin arrastrar binarios."""
    if valor is None or valor == "":
        return Decimal("0")
    try:
        numero = Decimal(str(valor).replace(",", "."))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")
    if not numero.is_finite():
        return Decimal("0")
    return numero


def _redondear(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _tasa_marginal() -> Decimal:
    crudo = os.getenv("TASA_MARGINAL_RENTA", "35")
    try:
        tasa = Decimal(str(crudo).strip() or "35")
    except (InvalidOperation, ValueError):
        tasa = Decimal("35")
    if not tasa.is_finite():
        tasa = Decimal("35")
    return min(max(tasa, Decimal("0")), Decimal("100"))


def _fecha_celda(valor: Any) -> date | str:
    """Convierte ISO-8601 a ``date``; si no es una fecha válida, la deja como texto."""
    texto = str(valor or "").strip()
    if not texto:
        return date.today()
    candidato = texto.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(candidato).date()
    except ValueError:
        pass
    try:
        return date.fromisoformat(texto[:10])
    except ValueError:
        return texto[:40]


def _texto_limpio(valor: Any, limite: int = 300, por_defecto: str = "Comprobante sin concepto") -> str:
    texto = ILLEGAL_CHARACTERS_RE.sub("", str(valor or "")).strip()
    return texto[:limite] or por_defecto


def _numero(valor: Any) -> float:
    return float(_decimal(valor))


# --------------------------------------------------------------------------- #
# Estilos base
# --------------------------------------------------------------------------- #
def _preparar_hoja(
    hoja: Worksheet,
    anchos: dict[str, float],
    *,
    orientacion: str = "landscape",
) -> None:
    hoja.sheet_view.showGridLines = False
    hoja.sheet_properties.tabColor = VERDE_OSCURO
    hoja.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    hoja.page_setup.orientation = orientacion
    hoja.page_setup.fitToWidth = 1
    hoja.page_setup.fitToHeight = 0
    hoja.print_options.horizontalCentered = True
    hoja.oddFooter.center.text = "Tributum · Declaración de renta · Página &P de &N"
    hoja.oddFooter.center.size = 8
    hoja.oddFooter.center.color = GRIS_TEXTO
    for columna, ancho in anchos.items():
        hoja.column_dimensions[columna].width = ancho


def _pintar_rango(
    hoja: Worksheet,
    fila: int,
    columna_inicial: int,
    columna_final: int,
    *,
    relleno: str | None = None,
    color_texto: str | None = None,
    negrita: bool = False,
    tamano: float = 11,
    alineacion: str = "left",
    borde: bool = True,
    formato: str | None = None,
    ajustar: bool = False,
) -> None:
    for columna in range(columna_inicial, columna_final + 1):
        celda = hoja.cell(row=fila, column=columna)
        # Un texto que empieza por "=" se interpretaría como fórmula al abrir el
        # libro. Forzamos tipo string para neutralizar la inyección de fórmulas.
        if isinstance(celda.value, str):
            celda.data_type = "s"
        if relleno:
            celda.fill = PatternFill("solid", fgColor=relleno)
        celda.font = Font(
            name="Calibri",
            size=tamano,
            bold=negrita,
            color=color_texto or "1B2B1B",
        )
        celda.alignment = Alignment(
            horizontal=alineacion,
            vertical="center",
            wrap_text=ajustar,
        )
        if borde:
            celda.border = BORDE_FINO
        if formato:
            celda.number_format = formato


def _titulo_hoja(hoja: Worksheet, titulo: str, subtitulo: str, columnas: int) -> None:
    hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=columnas)
    hoja.cell(row=1, column=1, value=titulo)
    _pintar_rango(
        hoja,
        1,
        1,
        columnas,
        relleno=VERDE_OSCURO,
        color_texto=BLANCO,
        negrita=True,
        tamano=16,
        alineacion="center",
        borde=False,
    )
    hoja.row_dimensions[1].height = 34

    hoja.merge_cells(start_row=2, start_column=1, end_row=2, end_column=columnas)
    hoja.cell(row=2, column=1, value=subtitulo)
    _pintar_rango(
        hoja,
        2,
        1,
        columnas,
        relleno=VERDE_CLARO,
        color_texto=VERDE_OSCURO,
        tamano=10,
        alineacion="center",
        borde=False,
        ajustar=True,
    )
    hoja.row_dimensions[2].height = 22


# --------------------------------------------------------------------------- #
# Hoja 1 · Resumen de la declaración
# --------------------------------------------------------------------------- #
def _hoja_resumen(
    hoja: Worksheet,
    *,
    contribuyente: str,
    nit: str,
    anio_gravable: int,
    generado_en: datetime,
    totales: dict[str, Decimal],
    movimientos: int,
    tasa: Decimal,
) -> None:
    _preparar_hoja(hoja, ANCHO_HOJA_1, orientacion="portrait")
    _titulo_hoja(
        hoja,
        TITULO_RESUMEN,
        "Consolidado del historial de esta sesión · cifras en pesos colombianos (COP) "
        "· calculado por el motor determinista de Tributum",
        4,
    )

    # Ficha del contribuyente.
    datos = [
        ("CONTRIBUYENTE", contribuyente),
        ("NIT / CÉDULA", nit or "No indicado"),
        ("AÑO GRAVABLE", str(anio_gravable)),
        ("FECHA DE GENERACIÓN", generado_en.strftime("%d/%m/%Y %H:%M")),
        ("COMPROBANTES PROCESADOS", str(movimientos)),
    ]
    fila = 4
    for etiqueta, valor in datos:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
        hoja.cell(row=fila, column=1, value=etiqueta)
        hoja.merge_cells(start_row=fila, start_column=3, end_row=fila, end_column=4)
        hoja.cell(row=fila, column=3, value=valor)
        _pintar_rango(hoja, fila, 1, 4, relleno=VERDE_SUAVE, tamano=10)
        hoja.cell(row=fila, column=1).font = Font(
            name="Calibri", size=9, bold=True, color=GRIS_TEXTO
        )
        hoja.cell(row=fila, column=3).alignment = Alignment(
            horizontal="left", vertical="center"
        )
        hoja.row_dimensions[fila].height = 20
        fila += 1

    # Encabezado de la sección fiscal.
    fila = 10
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=4)
    hoja.cell(row=fila, column=1, value="RESUMEN DE LA DECLARACIÓN · FORMULARIO 210")
    _pintar_rango(
        hoja,
        fila,
        1,
        4,
        relleno=VERDE_MEDIO,
        color_texto=BLANCO,
        negrita=True,
        tamano=11,
        alineacion="center",
        borde=False,
    )
    hoja.row_dimensions[fila].height = 26

    saldo = totales["saldo"]
    es_favor = saldo < 0
    etiqueta_saldo = (
        "Saldo a favor (estimado)" if es_favor else "Saldo a pagar (estimado)"
    )
    filas = [
        ("Total ingresos brutos", totales["ingresos"], False),
        ("(−) Total gastos deducibles", totales["gastos"], False),
        ("Renta líquida (base gravable)", totales["renta"], False),
        (f"Impuesto estimado ({format(tasa.normalize(), 'g')} %)", totales["impuesto"], False),
        ("Total retenciones en la fuente", totales["retenciones"], False),
        ("Ahorro por deducción (informativo)", totales["ahorros"], False),
        (etiqueta_saldo, abs(saldo), True),
    ]

    fila = 11
    for etiqueta, valor, destacada in filas:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=3)
        hoja.cell(row=fila, column=1, value=etiqueta)
        celda_valor = hoja.cell(row=fila, column=4, value=_numero(valor))
        celda_valor.number_format = FORMATO_MONEDA
        if destacada:
            _pintar_rango(
                hoja,
                fila,
                1,
                4,
                relleno=AMARILLO,
                color_texto=VERDE_OSCURO,
                negrita=True,
                tamano=12,
            )
            celda_valor.number_format = FORMATO_MONEDA
            hoja.row_dimensions[fila].height = 30
        else:
            _pintar_rango(hoja, fila, 1, 4, tamano=11)
            hoja.row_dimensions[fila].height = 22
        celda_valor.alignment = Alignment(horizontal="right", vertical="center")
        fila += 1

    fila += 1
    notas = [
        "Estimación informativa: no reemplaza la declaración oficial ni la revisión de un contador. "
        "Sustento: Arts. 107, 241, 383 y 392 del Estatuto Tributario.",
        "La aritmética es determinista y se generó al vuelo en memoria: Tributum no almacena tus cifras "
        "en el servidor.",
    ]
    for nota in notas:
        hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=4)
        hoja.cell(row=fila, column=1, value=nota)
        _pintar_rango(
            hoja,
            fila,
            1,
            4,
            tamano=8,
            color_texto=GRIS_TEXTO,
            alineacion="left",
            borde=False,
            ajustar=True,
        )
        hoja.row_dimensions[fila].height = 24
        fila += 1


# --------------------------------------------------------------------------- #
# Hoja 2 · Detalle de movimientos
# --------------------------------------------------------------------------- #
def _hoja_detalle(
    hoja: Worksheet,
    movimientos: Sequence["MovimientoRenta"],
    totales: dict[str, Decimal],
    *,
    generado_en: datetime,
) -> None:
    _preparar_hoja(hoja, ANCHO_HOJA_2)
    _titulo_hoja(
        hoja,
        TITULO_DETALLE,
        f"{len(movimientos)} movimiento(s) procesado(s) · generado el "
        f"{generado_en.strftime('%d/%m/%Y %H:%M')} · montos en COP",
        7,
    )

    encabezados = [
        "Fecha",
        "Concepto",
        "Base Ingreso",
        "Gasto Deducible",
        "Retención",
        "Ahorro",
        "Total Neto",
    ]
    for columna, encabezado in enumerate(encabezados, start=1):
        hoja.cell(row=4, column=columna, value=encabezado)
    _pintar_rango(
        hoja,
        4,
        1,
        7,
        relleno=VERDE_OSCURO,
        color_texto=BLANCO,
        negrita=True,
        tamano=11,
        alineacion="center",
        ajustar=True,
    )
    hoja.row_dimensions[4].height = 28

    fila = 5
    for indice, movimiento in enumerate(movimientos):
        fecha = _fecha_celda(getattr(movimiento, "fecha", None))
        concepto = _texto_limpio(getattr(movimiento, "concepto", None))
        valores = [
            fecha,
            concepto,
            _numero(getattr(movimiento, "base_ingreso", 0)),
            _numero(getattr(movimiento, "gasto_deducible", 0)),
            _numero(getattr(movimiento, "retencion", 0)),
            _numero(getattr(movimiento, "ahorro", 0)),
            _numero(getattr(movimiento, "total_neto", 0)),
        ]
        for columna, valor in enumerate(valores, start=1):
            celda = hoja.cell(row=fila, column=columna, value=valor)
            if columna == 1 and isinstance(valor, date):
                celda.number_format = FORMATO_FECHA
            if columna >= 3:
                celda.number_format = FORMATO_MONEDA
        relleno = VERDE_SUAVE if indice % 2 else BLANCO
        _pintar_rango(hoja, fila, 1, 7, relleno=relleno, tamano=10)
        hoja.cell(row=fila, column=1).alignment = Alignment(
            horizontal="center", vertical="center"
        )
        hoja.cell(row=fila, column=2).alignment = Alignment(
            horizontal="left", vertical="center", wrap_text=False
        )
        for columna in range(3, 8):
            hoja.cell(row=fila, column=columna).alignment = Alignment(
                horizontal="right", vertical="center"
            )
            hoja.cell(row=fila, column=columna).number_format = FORMATO_MONEDA
        if isinstance(fecha, date):
            hoja.cell(row=fila, column=1).number_format = FORMATO_FECHA
        hoja.row_dimensions[fila].height = 20
        fila += 1

    # Fila de totales (fuera del autofiltro).
    hoja.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=2)
    hoja.cell(row=fila, column=1, value="TOTALES DE LA SESIÓN")
    totales_fila = [
        totales["ingresos"],
        totales["gastos"],
        totales["retenciones"],
        totales["ahorros"],
        totales["netos"],
    ]
    for columna, valor in enumerate(totales_fila, start=3):
        celda = hoja.cell(row=fila, column=columna, value=_numero(valor))
        celda.number_format = FORMATO_MONEDA
    _pintar_rango(
        hoja,
        fila,
        1,
        7,
        relleno=VERDE_CLARO,
        color_texto=VERDE_OSCURO,
        negrita=True,
        tamano=11,
    )
    for columna in range(3, 8):
        hoja.cell(row=fila, column=columna).alignment = Alignment(
            horizontal="right", vertical="center"
        )
        hoja.cell(row=fila, column=columna).number_format = FORMATO_MONEDA
    hoja.row_dimensions[fila].height = 24

    if movimientos:
        hoja.auto_filter.ref = f"A4:G{fila - 1}"
    hoja.freeze_panes = "A5"
    hoja.print_title_rows = "1:4"


# --------------------------------------------------------------------------- #
# API pública
# --------------------------------------------------------------------------- #
def construir_excel_renta(
    movimientos: Sequence["MovimientoRenta"],
    *,
    contribuyente: str | None = None,
    nit: str | None = None,
    anio_gravable: int | None = None,
    generado_en: datetime | None = None,
) -> bytes:
    """Devuelve el ``.xlsx`` de la declaración consolidada, sin tocar el disco.

    Args:
        movimientos: Historial normalizado de la sesión (``MovimientoRenta``).
        contribuyente: Nombre o etiqueta del contribuyente; por defecto la sesión.
        nit: NIT o cédula opcional (sólo informativo).
        anio_gravable: Ejercicio fiscal; por defecto el año en curso.
        generado_en: Marca de tiempo de generación (útil en pruebas).
    """
    movs = list(movimientos)
    momento = generado_en or datetime.now()
    anio = anio_gravable or momento.year
    tasa = _tasa_marginal()

    ingresos = sum(
        (
            _decimal(getattr(mov, "base_ingreso", 0))
            for mov in movs
            if str(getattr(mov, "rol", "ingreso")) != "gasto"
        ),
        Decimal("0"),
    )
    gastos = sum(
        (_decimal(getattr(mov, "gasto_deducible", 0)) for mov in movs), Decimal("0")
    )
    retenciones = sum(
        (_decimal(getattr(mov, "retencion", 0)) for mov in movs), Decimal("0")
    )
    ahorros = sum((_decimal(getattr(mov, "ahorro", 0)) for mov in movs), Decimal("0"))
    netos = sum(
        (_decimal(getattr(mov, "total_neto", 0)) for mov in movs), Decimal("0")
    )

    renta = max(ingresos - gastos, Decimal("0"))
    impuesto = _redondear(renta * tasa / Decimal("100"))
    saldo = impuesto - retenciones

    totales = {
        "ingresos": _redondear(ingresos),
        "gastos": _redondear(gastos),
        "retenciones": _redondear(retenciones),
        "ahorros": _redondear(ahorros),
        "netos": _redondear(netos),
        "renta": _redondear(renta),
        "impuesto": _redondear(impuesto),
        "saldo": _redondear(saldo),
    }

    libro = Workbook()
    hoja_resumen = libro.active
    hoja_resumen.title = "Resumen Formulario 210"
    hoja_detalle = libro.create_sheet("Detalle de Movimientos")

    _hoja_resumen(
        hoja_resumen,
        contribuyente=_texto_limpio(contribuyente or "Sesión Tributum", 200),
        nit=_texto_limpio(nit, 40, por_defecto="") if nit else "",
        anio_gravable=int(anio),
        generado_en=momento,
        totales=totales,
        movimientos=len(movs),
        tasa=tasa,
    )
    _hoja_detalle(hoja_detalle, movs, totales, generado_en=momento)

    libro.active = 0
    libro.properties.creator = "Tributum"
    libro.properties.title = "Declaración de Renta consolidada"
    libro.properties.subject = "Formulario 210 · historial de la sesión"
    libro.properties.description = (
        "Resumen y detalle determinista de los comprobantes analizados en la sesión. "
        "Documento informativo; no reemplaza la declaración oficial."
    )
    libro.properties.keywords = "renta, formulario 210, DIAN, tributum"

    buffer = io.BytesIO()
    libro.save(buffer)
    libro.close()
    return buffer.getvalue()
