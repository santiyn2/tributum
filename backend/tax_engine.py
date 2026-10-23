"""Motor de cálculo tributario para contribuyentes freelance (Colombia · DIAN).

Reglas implementadas (todas citables al Estatuto Tributario colombiano):
- Retención en la fuente **por tipo de concepto**: honorarios y servicios
  profesionales 10%; servicios técnicos, prediales o mixtos 11% (Art. 383 ET).
- Ahorro por deducción: ``base_deducible × tasa_marginal_renta`` (35% por defecto),
  solo cuando el gasto está debidamente respaldado (Art. 107 ET).

Dos bases distintas, que no deben confundirse:
- ``base_gravable``: base del **ingreso** facturado; sobre ella se calcula la retención
  y el neto a recibir.
- ``gasto_deducible``: base del **gasto** (p. ej. los equipos comprados) sobre la que se
  calcula el ahorro fiscal. Sólo se asume que el propio comprobante es el gasto cuando
  ``rol="gasto"`` (una compra tuya); con ``rol="ingreso"`` y sin gasto declarado el ahorro
  es cero, porque una factura de ingreso no puede deducirse a sí misma.

Ningún modelo de lenguaje participa en estas operaciones: las tarifas vienen de variables
de entorno (``TASA_RETENCION_HONORARIOS``, ``TASA_RETENCION_SERVICIOS``,
``TASA_MARGINAL_RENTA``) y todos los cálculos se hacen con :class:`decimal.Decimal` y
redondeo ``ROUND_HALF_UP``, que es el criterio usado en la práctica tributaria.
"""

from __future__ import annotations

import logging
import math
import os
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from errors import SolicitudInvalidaError

logger = logging.getLogger(__name__)

CENTIMOS = Decimal("0.01")

CATEGORIA_HONORARIOS = "honorarios"
CATEGORIA_SERVICIOS = "servicios_tecnicos"

# Rol del comprobante frente al usuario: un ingreso propio o una compra (gasto soportado).
ROL_INGRESO = "ingreso"
ROL_GASTO = "gasto"

CATEGORIAS: dict[str, dict[str, Any]] = {
    CATEGORIA_HONORARIOS: {
        "descripcion": "Honorarios y servicios profesionales",
        "variable_entorno": "TASA_RETENCION_HONORARIOS",
        "tasa_por_defecto": Decimal("10"),
        "referencias": ["Art. 392 ET — retención por honorarios y servicios profesionales"],
    },
    CATEGORIA_SERVICIOS: {
        "descripcion": "Servicios técnicos, prediales o mixtos",
        "variable_entorno": "TASA_RETENCION_SERVICIOS",
        "tasa_por_defecto": Decimal("11"),
        "referencias": ["Art. 383 ET — retención por servicios técnicos"],
    },
}

PALABRAS_CLAVE: dict[str, tuple[str, ...]] = {
    CATEGORIA_HONORARIOS: (
        "honorario",
        "honorarios",
        "profesional",
        "profesionales",
        "consultoria",
        "asesoria",
        "consultor",
        "auditoria",
        "contador",
        "contable",
        "abogado",
        "juridico",
        "notarial",
        "arquitecto",
        "medico",
        "odontolog",
        "diseno",
        "docente",
        "capacitacion",
        "entrenamiento",
        "freelance",
        "remuneracion",
    ),
    CATEGORIA_SERVICIOS: (
        "tecnico",
        "tecnica",
        "tecnologic",
        "informatic",
        "computo",
        "computador",
        "laptop",
        "monitor",
        "teclado",
        "mouse",
        "impresora",
        "escaner",
        "router",
        "servidor",
        "celular",
        "tablet",
        "camara",
        "hardware",
        "equipo",
        "periferico",
        "software",
        "desarrollo",
        "programacion",
        "sistema",
        "aplicacion",
        "nube",
        "licencia",
        "hosting",
        "soporte",
        "mantenimiento",
        "reparacion",
        "instalacion",
        "predial",
        "mixto",
        "transporte",
        "flete",
        "publicidad",
        "suministro",
        "limpieza",
        "vigilancia",
        "servicio",
        "arrendamiento",
    ),
}

COMPROBANTES_DEDUCIBLES = frozenset(
    {
        "Factura electrónica de venta",
        "Nota crédito electrónica",
        "Nota débito electrónica",
        "Factura",
        "Liquidación de compra",
        "Nota de crédito",
        "Nota de débito",
    }
)

EXPRESIONES_NO_DEDUCIBLE = (
    "no deducible",
    "no es deducible",
    "sin factura",
    "no factura",
    "sin respaldo",
    "no respaldado",
    "no aplica deduccion",
)


def normalizar_texto(valor: str | None) -> str:
    """Minúsculas sin acentos, útil para comparar conceptos escritos libremente."""
    if not valor:
        return ""
    descompuesto = unicodedata.normalize("NFKD", valor)
    sin_acentos = "".join(caracter for caracter in descompuesto if not unicodedata.combining(caracter))
    return " ".join(sin_acentos.lower().split())


def _a_decimal_monto(valor: float | int | str, campo: str) -> Decimal:
    """Convierte un monto de entrada a Decimal con mensajes de error que nombran el campo."""
    if isinstance(valor, bool):
        raise SolicitudInvalidaError(
            f"{campo} debe ser un número, se recibió un booleano.",
            contexto={"tipo_recibido": "bool", "campo": campo},
        )
    try:
        monto = Decimal(str(valor).strip())
    except (InvalidOperation, AttributeError, ValueError, TypeError) as exc:
        raise SolicitudInvalidaError(
            f"{campo} no es un número válido.",
            contexto={"tipo_recibido": type(valor).__name__, "campo": campo},
        ) from exc

    try:
        finito = math.isfinite(float(monto))
    except (OverflowError, ValueError):
        finito = False
    if not finito or not monto.is_finite():
        raise SolicitudInvalidaError(f"{campo} debe ser un número finito.", contexto={"campo": campo})
    if monto < 0:
        raise SolicitudInvalidaError(
            f"{campo} no puede ser negativo.",
            contexto={campo: float(monto), "campo": campo},
        )
    return monto


def _tasa_desde_entorno(variable: str, por_defecto: Decimal) -> Decimal:
    crudo = os.getenv(variable)
    if crudo is None or not crudo.strip():
        return por_defecto
    try:
        valor = Decimal(crudo.strip())
    except InvalidOperation:
        logger.warning("La variable %s='%s' no es numérica: se usa %s%%.", variable, crudo, por_defecto)
        return por_defecto
    if not (Decimal("0") <= valor <= Decimal("100")):
        logger.warning("La variable %s='%s' está fuera de rango (0-100): se usa %s%%.", variable, crudo, por_defecto)
        return por_defecto
    return valor


def _tasa_retencion(categoria: str) -> Decimal:
    definicion = CATEGORIAS[categoria]
    return _tasa_desde_entorno(definicion["variable_entorno"], definicion["tasa_por_defecto"])


def _tasa_marginal() -> Decimal:
    return _tasa_desde_entorno("TASA_MARGINAL_RENTA", Decimal("35"))


def _moneda() -> str:
    return os.getenv("MONEDA", "COP").strip() or "COP"


def clasificar_concepto(texto: str | None) -> str:
    """Clasifica libremente un concepto en una categoría de retención."""
    normalizado = normalizar_texto(texto)
    if not normalizado:
        return CATEGORIA_SERVICIOS
    for categoria, palabras in PALABRAS_CLAVE.items():
        for palabra in palabras:
            if palabra in normalizado:
                return categoria
    return CATEGORIA_SERVICIOS


def _moneda_solicitada(moneda: str | None) -> str:
    """Código ISO de la moneda del cálculo, validado y en mayúsculas."""
    if moneda is None:
        return _moneda()
    if not isinstance(moneda, str):
        raise SolicitudInvalidaError(
            "moneda debe ser un código ISO en texto (p. ej. 'COP').",
            contexto={"tipo_recibido": type(moneda).__name__},
        )
    limpio = moneda.strip().upper()
    return limpio or _moneda()


def _redondear(valor: Decimal) -> Decimal:
    """Redondea un monto monetario a dos decimales (centavos)."""
    return valor.quantize(CENTIMOS, rounding=ROUND_HALF_UP)


def _redondear_impuesto(valor: Decimal, moneda: str) -> Decimal:
    """Redondea un impuesto: el peso colombiano se liquida en pesos enteros.

    La DIAN trabaja la retención y el ahorro en pesos (sin centavos); en otras monedas
    se conservan los dos decimales. El redondeo es siempre ``ROUND_HALF_UP``.
    """
    unidad = Decimal("1") if moneda.upper() == "COP" else CENTIMOS
    return valor.quantize(unidad, rounding=ROUND_HALF_UP)


def calcular_impuesto_freelance(
    base_gravable: float,
    es_deducible: bool,
    tipo_concepto: str,
    moneda: str | None = None,
    gasto_deducible: float | None = None,
    exportacion: bool = False,
    rol: str = ROL_INGRESO,
) -> dict[str, Any]:
    """Calcula retención en la fuente y ahorro por deducción de un freelance.

    Args:
        base_gravable: base imponible del **ingreso** facturado (sin IVA), en la moneda configurada.
        es_deducible: True si el gasto está respaldado y es deducible de renta.
        tipo_concepto: concepto del ingreso (por ejemplo "Desarrollo de software backend").
        moneda: moneda del comprobante; si se omite se usa ``MONEDA`` del entorno.
        gasto_deducible: base del **gasto** sobre la que se calcula el ahorro fiscal. Si se omite:
            - con ``rol="gasto"`` se usa ``base_gravable`` (el comprobante *es* el gasto);
            - con ``rol="ingreso"`` no hay gasto y el ahorro es cero (``origen_gasto="sin_gasto"``):
              una factura de ingreso no puede deducirse a sí misma.
            Cuando el usuario declara un gasto aparte (p. ej. "compré equipos por 2 millones") se pasa
            aquí, de modo que la retención se calcula sobre el ingreso y el ahorro sobre el gasto.
        exportacion: aplica el régimen de exportación de servicios del Art. 481 ET lit. c):
            el servicio es **exento de IVA** y **no hay retención en la fuente**, porque el
            pagador está domiciliado en el exterior y no es agente retenedor colombiano.
        rol: ``"ingreso"`` si el comprobante es un ingreso del usuario (por defecto) o
            ``"gasto"`` si es una compra suya (p. ej. el recibo de un monitor). En rol de
            gasto nadie practica retención sobre la compra: el efecto fiscal es la deducción
            de renta (Art. 107 ET) y el IVA descontable cuando aplica (Art. 485 ET).

    Returns:
        Diccionario con cada valor desglosado, su origen y las fórmulas aplicadas.
    """
    if not isinstance(es_deducible, bool):
        raise SolicitudInvalidaError(
            "es_deducible debe ser booleano.",
            contexto={"tipo_recibido": type(es_deducible).__name__},
        )
    if rol not in (ROL_INGRESO, ROL_GASTO):
        raise SolicitudInvalidaError(
            f"rol debe ser '{ROL_INGRESO}' o '{ROL_GASTO}'.",
            contexto={"rol_recibido": rol},
        )

    moneda_final = _moneda_solicitada(moneda)
    base = _redondear(_a_decimal_monto(base_gravable, "base_gravable"))
    categoria = clasificar_concepto(tipo_concepto)
    definicion = CATEGORIAS[categoria]
    tasa = _tasa_retencion(categoria)
    tasa_marginal = _tasa_marginal()

    # Régimen de exportación de servicios: la retención local no aplica (nadie la practica
    # desde Colombia) y el IVA se factura exento (0%).
    regimen = "exportacion_servicios" if exportacion else "local"
    if exportacion:
        tasa = Decimal("0")

    # El comprobante es una compra: el usuario es el pagador, no el sujeto retenido.
    if rol == ROL_GASTO:
        tasa = Decimal("0")

    referencias_legales: list[str] = []

    # Base del ahorro. Dos casos distintos que NUNCA se mezclan:
    # - rol gasto  → el propio comprobante ES el gasto (origen "factura").
    # - rol ingreso sin gasto declarado → no hay gasto que deducir (origen "sin_gasto"):
    #   deducir la propia factura de ingreso duplicaría el ahorro y sería un error fiscal.
    if gasto_deducible is None:
        if rol == ROL_GASTO:
            monto_gasto = base
            origen_gasto = "factura"
        else:
            monto_gasto = Decimal("0.00")
            origen_gasto = "sin_gasto"
    else:
        monto_gasto = _redondear(_a_decimal_monto(gasto_deducible, "gasto_deducible"))
        origen_gasto = "declarado_por_usuario"

    # Un gasto de cero no puede generar ahorro: `es_deducible` describe un gasto real.
    deducible_efectivo = bool(es_deducible and monto_gasto > 0)
    retencion = _redondear_impuesto(base * tasa / Decimal("100"), moneda_final)
    base_deducible = monto_gasto if deducible_efectivo else Decimal("0.00")
    ahorro = _redondear_impuesto(base_deducible * tasa_marginal / Decimal("100"), moneda_final)
    costo_neto = _redondear(base - retencion)
    saldo = _redondear(ahorro - retencion)

    # Las referencias acompañan al efecto fiscal que realmente se aplicó: no se cita el
    # Art. 107 como sustento de un gasto que el motor descartó.
    referencias_legales = list(definicion.get("referencias", []))
    if exportacion:
        referencias_legales = [
            "Art. 481 ET lit. c — exención de IVA en exportación de servicios",
            *referencias_legales,
        ]
    if rol == ROL_GASTO:
        # En una compra no hay retención que practicar: se citan sólo los artículos del
        # efecto fiscal realmente aplicado (deducción e IVA descontable si procede).
        referencias_legales = [
            "Art. 107 ET — criterio de deducibilidad del gasto (relación de causalidad)",
            *(
                ["Art. 485 ET — IVA descontable en la adquisición de bienes y servicios"]
                if deducible_efectivo
                else []
            ),
        ]

    advertencias: list[str] = []
    if (
        categoria == CATEGORIA_SERVICIOS
        and rol == ROL_INGRESO
        and not exportacion
        and not any(palabra in normalizar_texto(tipo_concepto) for palabra in PALABRAS_CLAVE[CATEGORIA_SERVICIOS])
    ):
        advertencias.append(
            f"No se reconoció el tipo de concepto '{tipo_concepto or 'sin concepto'}': se aplicó la tarifa "
            f"general de servicios técnicos ({tasa}%)."
        )
    if origen_gasto == "sin_gasto":
        advertencias.append(
            "No se declaró un gasto deducible: el ahorro por deducción se reporta en cero. "
            "El ingreso facturado no se puede deducir a sí mismo."
        )
    elif not deducible_efectivo:
        advertencias.append("El gasto no es deducible: el ahorro por deducción se reporta en cero.")
    elif origen_gasto == "declarado_por_usuario":
        advertencias.append(
            "El ahorro se calculó sobre el gasto que declaraste, no sobre la base de la factura "
            "adjunta: consérvalo respaldado con factura electrónica a tu nombre (Art. 771-2 ET)."
        )
    if exportacion:
        advertencias.append(
            "Régimen de exportación de servicios: la operación se factura exenta de IVA y el pagador "
            "del exterior no practica retención en la fuente colombiana. Inscríbete como exportador "
            "de servicios en el RUT y conserva contrato u orden de compra y la certificación de uso "
            "exclusivo en el exterior (Art. 481 ET lit. c y DUR 1080, art. 2.10.2.6.12)."
        )
    if rol == ROL_GASTO:
        if deducible_efectivo:
            advertencias.append(
                "El comprobante es una compra tuya (rol gasto): no hay retención en la fuente que "
                "practicar sobre la adquisición. El efecto fiscal es la deducción de renta (Art. 107 ET) "
                "y el IVA descontable si eres responsable de IVA (Art. 485 ET)."
            )
        else:
            advertencias.append(
                "El comprobante es una compra tuya (rol gasto): no hay retención en la fuente que "
                "practicar sobre la adquisición. El gasto no es deducible y el IVA no es descontable "
                "según el análisis (Art. 107 ET)."
            )

    detalle_calculo = []
    if exportacion:
        detalle_calculo.append(
            {
                "concepto": "Retención en la fuente (no aplica)",
                "formula": f"{base:.2f} × 0.00% = 0.00 (pagador domiciliado en el exterior)",
                "resultado": 0.0,
            }
        )
    elif rol == ROL_GASTO:
        detalle_calculo.append(
            {
                "concepto": "Retención en la fuente (no aplica)",
                "formula": f"{base:.2f} × 0.00% = 0.00 (eres el comprador, no el sujeto retenido)",
                "resultado": 0.0,
            }
        )
    else:
        detalle_calculo.append(
            {
                "concepto": "Retención en la fuente",
                "formula": f"{base:.2f} × {tasa}% = {retencion:.2f}",
                "resultado": float(retencion),
            }
        )
    if origen_gasto == "declarado_por_usuario":
        detalle_calculo.append(
            {
                "concepto": "Ahorro por deducción de renta (gasto declarado)",
                "formula": f"{base_deducible:.2f} × {tasa_marginal}% = {ahorro:.2f}",
                "resultado": float(ahorro),
            }
        )
    elif origen_gasto == "sin_gasto":
        detalle_calculo.append(
            {
                "concepto": "Ahorro por deducción de renta (sin gasto declarado)",
                "formula": "0.00 × "
                f"{tasa_marginal}% = 0.00 (el ingreso facturado no se deduce a sí mismo)",
                "resultado": 0.0,
            }
        )
    else:
        detalle_calculo.append(
            {
                "concepto": "Ahorro por deducción de renta",
                "formula": f"{base_deducible:.2f} × {tasa_marginal}% = {ahorro:.2f}",
                "resultado": float(ahorro),
            }
        )
    if rol == ROL_GASTO:
        detalle_calculo.append(
            {
                "concepto": "Total pagado por el gasto (sin IVA)",
                "formula": f"{base:.2f} − 0.00 = {costo_neto:.2f}",
                "resultado": float(costo_neto),
            }
        )
    else:
        detalle_calculo.append(
            {
                "concepto": "Total neto a recibir",
                "formula": f"{base:.2f} − {retencion:.2f} = {costo_neto:.2f}",
                "resultado": float(costo_neto),
            }
        )

    logger.info(
        "Cálculo tributario rol=%s regimen=%s categoria=%s base=%s tasa=%s retencion=%s gasto=%s origen_gasto=%s "
        "ahorro=%s deducible=%s",
        rol,
        regimen,
        categoria,
        base,
        tasa,
        retencion,
        monto_gasto,
        origen_gasto,
        ahorro,
        deducible_efectivo,
    )

    return {
        "base_gravable": float(base),
        "tipo_concepto": tipo_concepto or "",
        "categoria_concepto": categoria,
        "categoria_descripcion": definicion["descripcion"],
        "tasa_retencion": float(tasa),
        "retencion_fuente": float(retencion),
        "es_deducible": deducible_efectivo,
        "base_deducible": float(base_deducible),
        "origen_gasto": origen_gasto,
        "tasa_marginal_renta": float(tasa_marginal),
        "ahorro_por_deduccion": float(ahorro),
        "costo_neto": float(costo_neto),
        "saldo_a_favor_estimado": float(saldo),
        "moneda": moneda_final,
        "rol": rol,
        "regimen": regimen,
        "iva_exento": bool(exportacion),
        "referencias_legales": referencias_legales,
        "detalle_calculo": detalle_calculo,
        "advertencias": advertencias,
    }


def evaluar_deducibilidad(factura: Any, mensaje: str | None = None) -> tuple[bool, str]:
    """Determina si el gasto del comprobante puede deducirse, con su justificación."""
    texto = normalizar_texto(mensaje)
    if any(expresion in texto for expresion in EXPRESIONES_NO_DEDUCIBLE):
        return False, "La consulta indica que el gasto no está respaldado o no es deducible."
    return comprobante_sustenta_gasto(factura)


def comprobante_sustenta_gasto(factura: Any) -> tuple[bool, str]:
    """Verificación estructural (no semántica) del comprobante como sustento del gasto."""
    base = float(getattr(factura, "base_gravable", 0.0) or 0.0)
    if base <= 0:
        return False, "El comprobante no registra base gravable: no hay valor deducible."

    tipo_comprobante = getattr(factura, "tipo_comprobante", None)
    if tipo_comprobante and tipo_comprobante not in COMPROBANTES_DEDUCIBLES:
        return False, f"El documento '{tipo_comprobante}' no sustenta gastos deducibles por sí solo."

    iva = float(getattr(factura, "iva_monto", 0.0) or 0.0)
    if iva <= 0:
        return True, "El comprobante no declara IVA (tarifa 0% o exento): se asume deducible, verifica el sustento."

    return True, "El comprobante es una factura válida con IVA declarado."
