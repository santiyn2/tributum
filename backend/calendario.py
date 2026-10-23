"""Calendario tributario DIAN y sanción estimada (fórmulas puras del ET).

Todo el módulo es determinista y no depende de la red: las fechas se derivan de las
reglas del Decreto 2229 de 2023 (días hábiles) y del calendario de festivos
colombianos. Se usa desde ``GET /api/calendario``.

Reglas implementadas:

- **Renta de personas naturales**: los plazos van del 12 de agosto al 26 de octubre
  de 2026 y se asignan por los **dos últimos dígitos del NIT sin dígito de
  verificación** (50 parejas de dígitos publicadas por la DIAN).
- **Retención en la fuente (mensual) e IVA bimestral**: el vencimiento depende del
  **último dígito del NIT**. Para un mes dado, el dígito ``d`` (1..9) vence el
  ``(6 + d)``-ésimo día hábil y el dígito ``0`` el 16.º día hábil.
- **Sanción estimada** (Arts. 639 y 641 ET): 5 % del valor por cada mes o fracción
  de retardo, con tope del 100 % del valor y un mínimo de 10 UVT.

Fuentes:
- Calendario tributario DIAN 2026: https://www.dian.gov.co/Calendarios/Calendario_Tributario_2026.pdf
- UVT 2025 = $49.799 (Resolución DIAN 000193 de 2024), la aplicable al año
  gravable 2025 que se declara con el calendario 2026.
- UVT 2026 = $52.374 (Comunicado de Prensa DIAN 128 de 2025), como referencia.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

# UVT oficial de cada año.
UVT_POR_ANIO: dict[int, float] = {
    2025: 49_799.0,
    2026: 52_374.0,
}

# El calendario cargado es el de 2026, que corresponde al año gravable 2025:
# la sanción se estima con la UVT de 2025.
UVT_ANIO_APLICABLE = 2025
UVT_APLICABLE = UVT_POR_ANIO[UVT_ANIO_APLICABLE]

# Años con calendario cargado (no confundir con los años de UVT disponibles).
ANIOS_SOPORTADOS = (2026,)

# Renta de personas naturales 2026, publicada por la DIAN: 50 fechas para las 50
# parejas de dos últimos dígitos del NIT (01-02, 03-04, …, 99-00).
RENTA_PERSONAS_NATURALES_2026: tuple[str, ...] = (
    "2026-08-12", "2026-08-13", "2026-08-14", "2026-08-18", "2026-08-19",
    "2026-08-20", "2026-08-21", "2026-08-24", "2026-08-25", "2026-08-26",
    "2026-08-27", "2026-08-28", "2026-08-31",
    "2026-09-01", "2026-09-02", "2026-09-03", "2026-09-04", "2026-09-07",
    "2026-09-08", "2026-09-09", "2026-09-10", "2026-09-11", "2026-09-14",
    "2026-09-15", "2026-09-16", "2026-09-17", "2026-09-18", "2026-09-21",
    "2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25", "2026-09-28",
    "2026-10-01", "2026-10-02", "2026-10-05", "2026-10-06", "2026-10-07",
    "2026-10-08", "2026-10-09", "2026-10-13", "2026-10-14", "2026-10-15",
    "2026-10-16", "2026-10-19", "2026-10-20", "2026-10-21", "2026-10-22",
    "2026-10-23", "2026-10-26",
)

# Festivos nacionales (Ley Emiliani). Se necesita 2027 para los vencimientos de
# enero (retención de diciembre e IVA del bimestre noviembre-diciembre).
FIESTAS: dict[int, frozenset[date]] = {
    2026: frozenset(
        {
            date(2026, 1, 1),
            date(2026, 1, 12),
            date(2026, 3, 23),
            date(2026, 4, 2),
            date(2026, 4, 3),
            date(2026, 5, 1),
            date(2026, 5, 18),
            date(2026, 6, 8),
            date(2026, 6, 15),
            date(2026, 6, 29),
            date(2026, 7, 20),
            date(2026, 8, 7),
            date(2026, 8, 17),
            date(2026, 10, 12),
            date(2026, 11, 2),
            date(2026, 11, 16),
            date(2026, 12, 8),
            date(2026, 12, 25),
        }
    ),
    2027: frozenset(
        {
            date(2027, 1, 1),
            date(2027, 1, 11),
            date(2027, 3, 22),
            date(2027, 3, 25),
            date(2027, 3, 26),
            date(2027, 5, 1),
            date(2027, 5, 10),
            date(2027, 5, 31),
            date(2027, 6, 7),
            date(2027, 7, 5),
            date(2027, 7, 20),
            date(2027, 8, 16),
            date(2027, 10, 18),
            date(2027, 11, 1),
            date(2027, 11, 15),
            date(2027, 12, 8),
            date(2027, 12, 25),
        }
    ),
}

MESES_IVA_BIMESTRAL = (3, 5, 7, 9, 11, 13)  # 13 = enero del año siguiente
TASA_SANCION_MENSUAL = 0.05
MESES_MAXIMOS_SANCION = 60
UVT_MINIMO_SANCION = 10


class CalendarioInvalido(ValueError):
    """Datos de entrada insuficientes para construir el calendario."""


def es_dia_habil(fecha: date) -> bool:
    """Lunes a viernes que no sea festivo nacional."""
    return fecha.weekday() < 5 and fecha not in FIESTAS.get(fecha.year, frozenset())


def enesimo_dia_habil(anio: int, mes: int, n: int) -> date:
    """Devuelve el ``n``-ésimo día hábil del mes (``n >= 1``)."""
    if n < 1:
        raise CalendarioInvalido("n debe ser mayor o igual a 1")
    cursor = date(anio, mes, 1)
    contador = 0
    while True:
        if es_dia_habil(cursor):
            contador += 1
            if contador == n:
                return cursor
        cursor += timedelta(days=1)
        if cursor.year != anio or cursor.month != mes:
            # Los meses siempre tienen suficientes días hábiles para estos plazos.
            raise CalendarioInvalido(f"No existe el día hábil {n} en {anio}-{mes:02d}")


def _sumar_meses(anio: int, mes: int, delta: int) -> tuple[int, int]:
    indice = anio * 12 + (mes - 1) + delta
    return indice // 12, indice % 12 + 1


def vencimiento_ultimo_digito(anio: int, mes: int, digito: int) -> date:
    """Vencimiento en ``mes`` según el último dígito del NIT (sin DV).

    El dígito ``1..9`` vence el ``(6 + d)``-ésimo día hábil y el ``0`` el 16.º.
    """
    if not 0 <= digito <= 9:
        raise CalendarioInvalido("El dígito del NIT debe estar entre 0 y 9")
    return enesimo_dia_habil(anio, mes, 16 if digito == 0 else 6 + digito)


def vencimiento_renta_persona_natural(anio: int, dos_digitos: int) -> date:
    """Fecha de renta de personas naturales por los dos últimos dígitos del NIT.

    Usa la tabla oficial de la DIAN 2026: 50 fechas para 50 parejas de dígitos. El
    par ``00`` comparte el último cupo con ``99``.
    """
    if anio != 2026:
        raise CalendarioInvalido(
            "Sólo está cargado el calendario de renta 2026; solicita anio=2026."
        )
    if not 0 <= dos_digitos <= 99:
        raise CalendarioInvalido("Los dos últimos dígitos del NIT deben estar entre 00 y 99")
    cupo = 50 if dos_digitos == 0 else (dos_digitos + 1) // 2
    return date.fromisoformat(RENTA_PERSONAS_NATURALES_2026[cupo - 1])


def _vencimientos_retencion(anio: int, digito: int) -> list[tuple[date, int]]:
    """Vencimientos mensuales de retención: periodo -> mes siguiente."""
    plazos: list[tuple[date, int]] = []
    for periodo in range(1, 13):
        anio_plazo, mes_plazo = _sumar_meses(anio, periodo, 1)
        plazos.append((vencimiento_ultimo_digito(anio_plazo, mes_plazo, digito), periodo))
    return plazos


def _vencimientos_iva(anio: int, digito: int) -> list[tuple[date, int]]:
    """Vencimientos del IVA bimestral (el plazo cae en el mes siguiente al bimestre)."""
    plazos: list[tuple[date, int]] = []
    for indice, mes_plazo in enumerate(MESES_IVA_BIMESTRAL):
        anio_plazo, mes = _sumar_meses(anio, mes_plazo, 0)
        plazos.append((vencimiento_ultimo_digito(anio_plazo, mes, digito), indice * 2 + 1))
    return plazos


def _proximo(
    plazos: Iterable[tuple[date, int]], desde: date
) -> tuple[date, int] | None:
    futuros = sorted(plazo for plazo in plazos if plazo[0] >= desde)
    return futuros[0] if futuros else None


def sancion_estimada(
    valor: float,
    meses: int,
    *,
    uvt: float,
) -> float:
    """Sanción por extemporaneidad / no declarar (Arts. 639 y 641 ET).

    ``valor`` es el impuesto a cargo (o la base sobre la que se liquida la sanción)
    y ``meses`` los meses o fracción de retardo. Se aplica el 5 % mensual con tope
    del 100 % del valor y un mínimo de 10 UVT. Se redondea a pesos enteros.
    """
    if valor <= 0 or meses <= 0:
        return 0.0
    meses = min(int(meses), MESES_MAXIMOS_SANCION)
    calculo = min(valor * TASA_SANCION_MENSUAL * meses, valor)
    calculo = max(calculo, UVT_MINIMO_SANCION * uvt)
    return float(Decimal(str(calculo)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _normalizar_nit(nit: str) -> tuple[str, int | None]:
    """Separa el NIT del dígito de verificación cuando llega como ``900123456-7``."""
    limpio = nit.strip()
    digito_verificacion: int | None = None
    if "-" in limpio:
        base, _, dv = limpio.partition("-")
        if dv.strip().isdigit() and len(dv.strip()) == 1:
            digito_verificacion = int(dv.strip())
        limpio = base
    digitos = "".join(caracter for caracter in limpio if caracter.isdigit())
    if len(digitos) < 7:
        raise CalendarioInvalido("El NIT debe tener al menos 7 dígitos numéricos (sin DV).")
    return digitos, digito_verificacion


def construir_calendario(
    nit: str,
    anio: int,
    *,
    desde: date | None = None,
    valor: float = 0.0,
    meses: int = 0,
) -> dict[str, object]:
    """Arma la respuesta de ``/api/calendario`` con fechas y sanción estimada."""
    if anio not in ANIOS_SOPORTADOS:
        raise CalendarioInvalido(
            f"Año no soportado: {anio}. Años disponibles: {', '.join(map(str, ANIOS_SOPORTADOS))}."
        )
    if valor < 0:
        raise CalendarioInvalido("El valor de la sanción no puede ser negativo.")
    if not 0 <= meses <= MESES_MAXIMOS_SANCION:
        raise CalendarioInvalido(
            f"Los meses de retardo deben estar entre 0 y {MESES_MAXIMOS_SANCION}."
        )

    digitos, digito_verificacion = _normalizar_nit(nit)
    dos_digitos = int(digitos[-2:])
    ultimo_digito = int(digitos[-1])
    hoy = desde or date.today()

    renta = vencimiento_renta_persona_natural(anio, dos_digitos)
    proximo_retencion = _proximo(_vencimientos_retencion(anio, ultimo_digito), hoy)
    proximo_iva = _proximo(_vencimientos_iva(anio, ultimo_digito), hoy)

    candidatos = [
        (fecha, "retencion", periodo)
        for fecha, periodo in ([proximo_retencion] if proximo_retencion else [])
    ] + [
        (fecha, "iva", periodo)
        for fecha, periodo in ([proximo_iva] if proximo_iva else [])
    ]
    proximo = min(candidatos, key=lambda item: item[0]) if candidatos else None

    uvt = UVT_APLICABLE
    return {
        "nit": digitos,
        "digito_verificacion": digito_verificacion,
        "anio": anio,
        "uvt": uvt,
        "uvt_anio": UVT_ANIO_APLICABLE,
        "desde": hoy.isoformat(),
        "renta": renta.isoformat(),
        "renta_criterio": "Personas naturales: dos últimos dígitos del NIT (sin DV)",
        "retencion": proximo_retencion[0].isoformat() if proximo_retencion else None,
        "retencion_periodo": (
            f"{proximo_retencion[1]:02d}/{anio}" if proximo_retencion else None
        ),
        "iva": proximo_iva[0].isoformat() if proximo_iva else None,
        "iva_periodo": (
            f"{proximo_iva[1]:02d}-{(proximo_iva[1] % 12) + 1:02d}/{anio}"
            if proximo_iva
            else None
        ),
        # Compatibilidad con el contrato del frontend: la fecha más próxima de las dos.
        "iva_retencion": proximo[0].isoformat() if proximo else None,
        "proximo_vencimiento": (
            {"impuesto": proximo[1], "fecha": proximo[0].isoformat(), "periodo": proximo[2]}
            if proximo
            else None
        ),
        "sancion_estimada": sancion_estimada(valor, meses, uvt=uvt) if meses else 0.0,
        "sancion_detalle": {
            "valor": valor,
            "meses": meses,
            "tasa_mensual": TASA_SANCION_MENSUAL,
            "tope": valor,
            "minimo_uvt": UVT_MINIMO_SANCION,
            "minimo": UVT_MINIMO_SANCION * uvt,
            "articulos": ["Art. 639 ET", "Art. 641 ET"],
        },
        "fuente": "https://www.dian.gov.co/Calendarios/Calendario_Tributario_2026.pdf",
    }
