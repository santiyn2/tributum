"""Validaciones de identificación tributaria colombiana (DIAN).

Algoritmos aplicados:
- **NIT** (Número de Identificación Tributaria): "Módulo 11" con los pesos
  3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71 aplicados de derecha a
  izquierda sobre los dígitos anteriores al de verificación. Si el residuo es menor
  que 2, el dígito es el residuo; en caso contrario es ``11 - residuo``.
- **Cédula de ciudadanía**: se valida la estructura (solo dígitos, longitud 6-10).
  No tiene dígito de verificación aritmético.
- **CUFE** (Código Único de Factura Electrónica): SHA-384 representado en hexadecimal,
  es decir 96 caracteres ``[0-9a-f]``. Un CUFE mal formado se reporta como
  *advertencia*: hay proveedores tecnológicos que publican variantes en base64.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

PATRON_NO_NUMERICO = re.compile(r"[\s\-.]")
PATRON_CUFE = re.compile(r"^[0-9a-fA-F]{96}$")

PESOS_NIT: tuple[int, ...] = (3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71)

LONGITUD_NIT_MINIMA = 8
LONGITUD_NIT_MAXIMA = 16
LONGITUD_CUFE = 96


@dataclass(frozen=True)
class ResultadoValidacion:
    """Resultado de una validación estructural/aritmética."""

    valido: bool
    motivo: str | None = None
    advertencias: tuple[str, ...] = ()
    metadatos: dict[str, Any] = field(default_factory=dict)

    def como_dict(self) -> dict[str, Any]:
        return {
            "valido": self.valido,
            "motivo": self.motivo,
            "advertencias": list(self.advertencias),
            "metadatos": self.metadatos,
        }


def normalizar_identificacion(valor: str | None) -> str:
    """Elimina espacios, guiones y puntos de una identificación."""
    return PATRON_NO_NUMERICO.sub("", (valor or "").strip())


def _digito_verificacion_nit(base: str) -> int:
    """Dígito de verificación del NIT (Módulo 11 con pesos DIAN, de derecha a izquierda)."""
    digitos_derecha_a_izquierda = [int(caracter) for caracter in reversed(base)]
    suma = sum(digito * PESOS_NIT[indice] for indice, digito in enumerate(digitos_derecha_a_izquierda))
    resto = suma % 11
    return resto if resto < 2 else 11 - resto


def validar_nit(nit: str | None) -> ResultadoValidacion:
    """Valida la estructura y el dígito de verificación de un NIT colombiano.

    La estructura es bloqueante; el dígito de verificación también, porque el algoritmo
    es único en Colombia (a diferencia del RUC ecuatoriano).
    """
    valor = normalizar_identificacion(nit)
    if not valor:
        return ResultadoValidacion(False, "El comprobante no incluye NIT.")
    if not valor.isdigit():
        return ResultadoValidacion(False, "El NIT debe contener solo dígitos.")
    if not (LONGITUD_NIT_MINIMA <= len(valor) <= LONGITUD_NIT_MAXIMA):
        return ResultadoValidacion(
            False,
            f"El NIT debe tener entre {LONGITUD_NIT_MINIMA} y {LONGITUD_NIT_MAXIMA} dígitos "
            f"(recibidos {len(valor)}).",
        )

    base, digito_recibido = valor[:-1], int(valor[-1])
    esperado = _digito_verificacion_nit(base)
    metadatos = {
        "tipo": "NIT",
        "base": base,
        "digito_verificacion": digito_recibido,
        "digito_esperado": esperado,
    }

    if esperado != digito_recibido:
        return ResultadoValidacion(
            False,
            f"El dígito de verificación del NIT no corresponde (esperado {esperado}, recibido {digito_recibido}).",
            metadatos=metadatos,
        )

    logger.debug("NIT %s validado: dígito de verificación %d.", base + "***", esperado)
    return ResultadoValidacion(True, metadatos=metadatos)


def validar_cedula(cedula: str | None) -> ResultadoValidacion:
    """Valida la estructura de una cédula de ciudadanía colombiana (sin dígito aritmético)."""
    valor = normalizar_identificacion(cedula)
    if not valor or not valor.isdigit():
        return ResultadoValidacion(False, "La cédula debe contener solo dígitos.")
    if not (6 <= len(valor) <= 10):
        return ResultadoValidacion(False, f"La cédula debe tener entre 6 y 10 dígitos (recibidos {len(valor)}).")
    return ResultadoValidacion(True, metadatos={"tipo": "Cédula de ciudadanía"})


def validar_identificacion(tipo: str | None, valor: str | None) -> ResultadoValidacion:
    """Valida la identificación del adquiriente según el tipo del anexo técnico DIAN.

    Códigos usados en la factura electrónica: ``13`` cédula, ``31`` NIT, ``22`` pasaporte,
    ``41`` documento de identificación extranjero, ``50`` NIT de otro país.
    """
    tipo_normalizado = (tipo or "").strip()
    descripciones = {
        "11": "Registro civil",
        "12": "Tarjeta de identidad",
        "13": "Cédula de ciudadanía",
        "21": "Tarjeta de extranjería",
        "22": "Cédula de extranjería",
        "31": "NIT",
        "41": "Pasaporte",
        "42": "Documento de identificación extranjero",
        "47": "PEP",
        "50": "NIT de otro país",
        "91": "NUIP",
    }
    descripcion = descripciones.get(tipo_normalizado, "Tipo no reconocido")

    if tipo_normalizado == "31":
        return validar_nit(valor)
    if tipo_normalizado in {"11", "12", "13", "21", "91"}:
        resultado = validar_cedula(valor)
        return ResultadoValidacion(
            resultado.valido,
            resultado.motivo,
            resultado.advertencias,
            {**resultado.metadatos, "tipo_documento": descripcion},
        )
    if tipo_normalizado in {"22", "41", "42", "47", "50"}:
        limpio = (valor or "").strip()
        if not limpio:
            return ResultadoValidacion(False, f"Falta la identificación ({descripcion}).")
        return ResultadoValidacion(True, metadatos={"tipo_documento": descripcion})
    return ResultadoValidacion(
        False,
        f"El tipo de identificación '{tipo_normalizado or 'vacío'}' no es reconocido por la DIAN.",
    )


def validar_cufe(cufe: str | None) -> ResultadoValidacion:
    """Valida la estructura del CUFE: 96 caracteres hexadecimales (SHA-384)."""
    valor = (cufe or "").strip()
    if not valor:
        return ResultadoValidacion(False, "El comprobante no incluye CUFE.")
    if len(valor) != LONGITUD_CUFE:
        return ResultadoValidacion(
            True,  # no bloqueante: la factura puede traer una variante del proveedor
            advertencias=(
                f"El CUFE tiene {len(valor)} caracteres; el estándar DIAN espera {LONGITUD_CUFE}.",
            ),
            metadatos={"longitud": len(valor)},
        )
    if not PATRON_CUFE.match(valor):
        return ResultadoValidacion(
            True,
            advertencias=("El CUFE no es hexadecimal puro: algunos proveedores publican una variante del hash.",),
            metadatos={"longitud": len(valor)},
        )
    return ResultadoValidacion(True, metadatos={"longitud": len(valor), "formato": "hexadecimal"})
