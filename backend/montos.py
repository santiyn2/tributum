"""Extracción determinista de montos declarados en lenguaje natural.

El usuario habla ("facturé 8 millones... compré equipos por 2 millones") y necesitamos
saber **qué cifras dijo**, sin que ningún modelo de lenguaje las invente ni las calcule.

Este módulo es puramente determinista (expresiones regulares + escalas en español):
- No hace aritmética tributaria (eso es de ``tax_engine``).
- Sólo reconoce cifras que el usuario escribió o dictó, y devuelve su valor y su texto origen.

Sirve de **red de seguridad** frente al LLM: cualquier monto que proponga el modelo se
valida contra este conjunto; si no aparece aquí, se descarta.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

# Escalas en español. ``millon`` cubre "millon"/"millones"; se evita la abreviatura
# suelta "m" porque genera falsos positivos ("5 m de cable").
ESCALAS: dict[str, Decimal] = {
    "mil": Decimal("1000"),
    "k": Decimal("1000"),
    "millon": Decimal("1000000"),
    "millones": Decimal("1000000"),
    "mm": Decimal("1000000"),
}

# Números escritos con palabras (los más frecuentes en una nota de voz).
NUMEROS_PALABRA: dict[str, Decimal] = {
    "un": Decimal("1"),
    "uno": Decimal("1"),
    "una": Decimal("1"),
    "dos": Decimal("2"),
    "tres": Decimal("3"),
    "cuatro": Decimal("4"),
    "cinco": Decimal("5"),
    "seis": Decimal("6"),
    "siete": Decimal("7"),
    "ocho": Decimal("8"),
    "nueve": Decimal("9"),
    "diez": Decimal("10"),
    "once": Decimal("11"),
    "doce": Decimal("12"),
    "quince": Decimal("15"),
    "veinte": Decimal("20"),
    "treinta": Decimal("30"),
    "cuarenta": Decimal("40"),
    "cincuenta": Decimal("50"),
    "sesenta": Decimal("60"),
    "cien": Decimal("100"),
    "ciento": Decimal("100"),
    "doscientos": Decimal("200"),
    "trescientos": Decimal("300"),
    "cuatrocientos": Decimal("400"),
    "quinientos": Decimal("500"),
    "seiscientos": Decimal("600"),
    "setecientos": Decimal("700"),
    "ochocientos": Decimal("800"),
    "novecientos": Decimal("900"),
}

MONEDAS_RECONOCIDAS = ("pesos", "peso", "cop", "dolares", "dolar", "usd", "euros", "eur")

_PALABRA_NUMERO = "|".join(sorted(NUMEROS_PALABRA, key=len, reverse=True))
_PALABRA_ESCALA = "|".join(sorted(ESCALAS, key=len, reverse=True))

# 1) "8 millones", "dos millones de pesos", "2,5 millones", "ocho millones"
PATRON_ESCALA = re.compile(
    rf"(?P<numero>\d+(?:[.,]\d+)?|{_PALABRA_NUMERO})\s*(?P<escala>{_PALABRA_ESCALA})\b",
    re.IGNORECASE,
)

# 2) Cifras con separadores de miles al estilo colombiano (2.000.000 o 2.000) o anglosajón
#    (2,000,000). Se excluyen las parejas "NIT-DV" ("900123456-7") para no leer la
#    identificación como un monto.
PATRON_MILES = re.compile(
    r"(?<!\d)(?P<numero>\d{1,3}(?:\.\d{3}){1,}|\d{1,3}(?:,\d{3}){2,})(?:[.,]\d{1,2})?"
    r"(?!\d)\s*(?![-–]\s*\d)"
)

# 3) Enteros "pelados" de 4 a 12 dígitos (2000000) que no formen parte de otra cifra.
#    El lookahead tolera un punto final de frase ("cobré 2000000.") pero no un decimal.
PATRON_ENTERO = re.compile(r"(?<![\d.,])(?P<numero>\d{4,12})(?!\d|[.,]\d)\s*(?![-–]\s*\d)")

# 4) Abreviaturas pegadas a la cifra: "2M", "8MM", "5k". La "m" suelta sólo cuenta si va
#    adherida al número ("2M" sí, "5 m de cable" no), para no generar falsos positivos.
PATRON_ABREVIATURA = re.compile(r"(?P<numero>\d+(?:[.,]\d+)?)(?P<escala>mm|kk|k|m)\b", re.IGNORECASE)
ESCALAS_ABREVIADAS: dict[str, Decimal] = {
    "k": Decimal("1000"),
    "kk": Decimal("1000000"),
    "m": Decimal("1000000"),
    "mm": Decimal("1000000"),
}

VENTANA_MONEDA = 12


@dataclass(frozen=True)
class MontoDeclarado:
    """Una cifra mencionada explícitamente por el usuario."""

    valor: Decimal
    texto: str
    posicion: int
    moneda: str | None = None

    def como_dict(self) -> dict[str, object]:
        return {
            "valor": float(self.valor),
            "texto": self.texto,
            "moneda": self.moneda,
            "posicion": self.posicion,
        }


def normalizar_conservando_cifras(valor: str | None) -> str:
    """Minúsculas sin acentos, conservando dígitos, puntos, comas y símbolos de moneda."""
    if not valor:
        return ""
    descompuesto = unicodedata.normalize("NFKD", valor)
    sin_acentos = "".join(caracter for caracter in descompuesto if not unicodedata.combining(caracter))
    return " ".join(sin_acentos.lower().split())


def _a_decimal(crudo: str) -> Decimal | None:
    """Convierte '2,5' / '2.5' / '2.000.000' en Decimal, sin asumir el rol de los separadores."""
    texto = crudo.strip()
    if not texto:
        return None
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", texto):  # 2.000.000 -> separador de miles
        texto = texto.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", texto):  # 2,000,000 -> separador de miles
        texto = texto.replace(",", "")
    else:
        texto = texto.replace(",", ".")  # 2,5 -> 2.5
    try:
        return Decimal(texto)
    except InvalidOperation:
        logger.debug("No se pudo interpretar la cifra '%s' como número.", crudo)
        return None


def _numero_desde_token(token: str) -> Decimal | None:
    limpio = token.strip()
    if not limpio:
        return None
    if limpio.isdigit() or re.fullmatch(r"\d+[.,]\d+", limpio):
        return _a_decimal(limpio)
    return NUMEROS_PALABRA.get(limpio)


def _moneda_cercana(texto: str, inicio: int, fin: int) -> str | None:
    ventana = texto[max(0, inicio - VENTANA_MONEDA) : fin + VENTANA_MONEDA]
    for moneda in MONEDAS_RECONOCIDAS:
        if re.search(rf"\b{moneda}\b", ventana):
            return "COP" if moneda in {"pesos", "peso", "cop"} else "USD" if moneda in {"dolares", "dolar", "usd"} else "EUR"
    return None


def interpretar_cifra(texto: str) -> Decimal | None:
    """Interpreta una cifra suelta (``2.000.000``, ``2,5``) sin depender del contexto.

    Se expone para que otras capas (p. ej. el esquema del LLM) reutilicen exactamente el
    mismo criterio de lectura de números, en lugar de duplicarlo.
    """
    return _a_decimal(texto)


def extraer_montos_declarados(texto: str | None) -> list[MontoDeclarado]:
    """Devuelve las cifras mencionadas explícitamente, ordenadas por posición.

    Reconoce "8 millones", "2 millones de pesos", "2.000.000", "$2.000.000" y "ocho millones".
    No interpreta montos que el usuario no haya dicho: la lista puede venir vacía.
    """
    normalizado = normalizar_conservando_cifras(texto)
    if not normalizado:
        return []

    encontrados: dict[int, MontoDeclarado] = {}

    def registrar(valor: Decimal | None, coincidencia: re.Match[str], descartar_anio: bool = False) -> None:
        if valor is None or valor <= 0:
            return
        inicio = coincidencia.span("numero")[0]
        if any(inicio <= cubierto < coincidencia.end() for cubierto in encontrados):
            return  # ya cubierto por una coincidencia anterior más específica
        moneda = _moneda_cercana(normalizado, coincidencia.start(), coincidencia.end())
        # Un año suelto ("en 2026") no es un monto: sólo se acepta si lleva moneda o "$" al lado.
        if descartar_anio and moneda is None and Decimal("1900") <= valor <= Decimal("2100"):
            contexto = normalizado[
                max(0, coincidencia.start() - VENTANA_MONEDA) : coincidencia.end() + VENTANA_MONEDA
            ]
            if not re.search(r"[$€]|\b(pesos|peso|cop|usd|dolares|euros?)\b", contexto):
                logger.debug("Se descarta '%s': parece un año y no un monto.", coincidencia.group(0))
                return
        encontrados[inicio] = MontoDeclarado(
            valor=valor,
            texto=coincidencia.group(0).strip(),
            posicion=inicio,
            moneda=moneda,
        )

    for coincidencia in PATRON_ESCALA.finditer(normalizado):
        numero = _numero_desde_token(coincidencia.group("numero"))
        escala = ESCALAS.get(coincidencia.group("escala").lower())
        if numero is None or escala is None:
            continue
        registrar(numero * escala, coincidencia)

    for coincidencia in PATRON_ABREVIATURA.finditer(normalizado):
        numero = _numero_desde_token(coincidencia.group("numero"))
        escala = ESCALAS_ABREVIADAS.get(coincidencia.group("escala").lower())
        if numero is None or escala is None:
            continue
        registrar(numero * escala, coincidencia)

    for patron, descartar_anio in ((PATRON_MILES, True), (PATRON_ENTERO, True)):
        for coincidencia in patron.finditer(normalizado):
            valor = _a_decimal(coincidencia.group("numero"))
            registrar(valor, coincidencia, descartar_anio=descartar_anio)

    montos = sorted(encontrados.values(), key=lambda monto: monto.posicion)
    logger.debug("Montos declarados detectados: %s", [(str(m.valor), m.texto) for m in montos])
    return montos


def seleccionar_gasto_por_descarte(
    montos: list[MontoDeclarado], base_factura: float | None, tolerancia: float = 0.01
) -> MontoDeclarado | None:
    """Heurística de respaldo: el gasto es la cifra declarada que **no** coincide con la factura.

    Se usa sólo cuando el LLM no aporta un monto válido. Si todo lo declarado coincide con la
    base del comprobante (o hay más de un candidato), se abstiene en lugar de adivinar.
    """
    if not montos:
        return None

    if base_factura is None:
        candidatos = list(montos)
    else:
        limite = abs(Decimal(str(base_factura))) * Decimal(str(tolerancia))
        candidatos = [
            monto for monto in montos if abs(monto.valor - Decimal(str(base_factura))) > limite
        ]

    if len(candidatos) == 1:
        return candidatos[0]
    return None
