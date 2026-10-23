"""Clasificación determinista del riesgo fiscal de un concepto.

El motor tributario no debe depender del LLM para detectar un gasto personal o de
entretenimiento: la relación de causalidad del Art. 107 ET es una regla legal, no una
probabilidad. Este módulo reconoce, por palabras clave normalizadas, los conceptos que
típicamente carecen de relación de causalidad con la actividad productora de renta
(spa, descanso, turismo, entretenimiento, bienes personales, etc.) y devuelve un
reporte listo para convertirse en alertas de severidad alta y en el radar rojo.

La detección es deliberadamente conservadora: sólo compara palabras completas y exige
señales explícitas, para no marcar como personal un gasto técnico que contenga una
subcadena parecida (p. ej. ``espacio`` no coincide con ``spa``).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

NIVEL_VERDE = "verde"
NIVEL_AMBAR = "ambar"
NIVEL_ROJO = "rojo"

# Cada categoría agrupa conceptos que la DIAN suele rechazar por falta de relación de
# causalidad (Art. 107 ET). Las palabras se comparan sobre texto normalizado (minúsculas,
# sin acentos y sin signos) y con límites de palabra.
CATEGORIAS_RIESGO: dict[str, dict[str, Any]] = {
    "spa_bienestar": {
        "descripcion": "servicios de spa, bienestar, descanso o cuidado personal",
        "palabras": (
            "spa",
            "masaje",
            "masajes",
            "relajacion",
            "relajante",
            "descanso",
            "wellness",
            "sauna",
            "jacuzzi",
            "hidroterapia",
            "aromaterapia",
            "talasoterapia",
            "balneario",
            "termales",
            "tratamiento corporal",
            "tratamiento facial",
            "estetica",
            "belleza",
            "peluqueria",
            "manicure",
            "pedicure",
            "cuidado personal",
        ),
    },
    "turismo_viajes": {
        "descripcion": "turismo, viajes, vacaciones o alojamiento",
        "palabras": (
            "turismo",
            "turistico",
            "turistica",
            "viaje",
            "viajes",
            "vacacion",
            "vacaciones",
            "hotel",
            "resort",
            "playa",
            "crucero",
            "vuelo",
            "vuelos",
            "pasaje",
            "pasajes",
            "hospedaje",
            "alojamiento",
            "excursion",
            "paseo turistico",
            "destino turistico",
        ),
    },
    "entretenimiento": {
        "descripcion": "entretenimiento, espectáculos, licor o consumo recreativo",
        "palabras": (
            "entretenimiento",
            "cine",
            "cinemark",
            "cinecolombia",
            "concierto",
            "conciertos",
            "teatro",
            "fiesta",
            "fiestas",
            "discoteca",
            "bar",
            "licor",
            "licores",
            "alcohol",
            "cerveza",
            "cervezas",
            "boleteria",
            "espectaculo",
            "parque de diversiones",
            "casino",
            "apuesta",
            "apuestas",
            "streaming",
            "netflix",
            "spotify",
            "suscripcion de entretenimiento",
        ),
    },
    "recreacion_deporte_personal": {
        "descripcion": "recreación, deporte, gimnasio u hobbies personales",
        "palabras": (
            "recreacion",
            "recreativo",
            "esparcimiento",
            "ocio",
            "hobby",
            "hobbies",
            "gimnasio",
            "club social",
            "deporte",
            "deportivo",
            "yoga",
            "pilates",
            "crossfit",
            "mascota",
            "mascotas",
            "veterinaria",
        ),
    },
    "bienes_personales": {
        "descripcion": "bienes de uso personal (vestuario, ocio doméstico o decoración)",
        "palabras": (
            "ropa",
            "vestuario",
            "calzado",
            "zapato",
            "zapatos",
            "moda",
            "joya",
            "joyas",
            "joyeria",
            "reloj",
            "perfume",
            "maquillaje",
            "cosmetico",
            "cosmeticos",
            "cartera",
            "bolso",
            "gafas de sol",
            "televisor",
            "televisores",
            "consola",
            "consolas",
            "videojuego",
            "videojuegos",
            "juguete",
            "juguetes",
            "mueble",
            "muebles",
            "decoracion",
            "hogar",
            "electrodomestico",
            "electrodomesticos",
            "colchon",
            "nevera",
            "estufa",
            "lavadora",
            "vajilla",
            "cortina",
        ),
    },
    "alimentacion_personal": {
        "descripcion": "alimentación o consumo personal",
        "palabras": (
            "restaurante",
            "restaurantes",
            "supermercado",
            "mercado",
            "alimento",
            "alimentos",
            "comida",
            "panaderia",
            "cafeteria",
            "domicilio de comida",
            "catering personal",
        ),
    },
}

# Frases que declaran de forma explícita que el gasto es personal o no deducible.
EXPRESIONES_USO_PERSONAL: tuple[str, ...] = (
    "gasto personal",
    "gastos personales",
    "uso personal",
    "consumo personal",
    "interes personal",
    "no deducible",
    "no es deducible",
    "sin relacion de causalidad",
    "no relacionado con la actividad",
    "no relacionada con la actividad",
    "recreacion personal",
    "gasto familiar",
    "gastos familiares",
)

MOTIVOS_BASE: tuple[str, ...] = (
    "El gasto carece de relación de causalidad con la actividad productora de renta "
    "(Art. 107 ET) y no puede tratarse como necesario, proporcionado ni soportado para "
    "efectos fiscales.",
    "La DIAN puede rechazar el costo o la deducción y aplicar sanción por inexactitud "
    "(Arts. 647 y 648 ET), además de intereses moratorios.",
    "El IVA pagado no es descontable cuando el bien o servicio se destina a un uso "
    "personal o recreativo (Art. 485 ET).",
    "La factura electrónica a nombre del contribuyente no convierte el gasto en deducible: "
    "el soporte no reemplaza la relación de causalidad (Arts. 107 y 771-2 ET).",
)

RECOMENDACIONES_BASE: tuple[str, ...] = (
    "No incluyas este valor como deducción de renta ni como IVA descontable.",
    "Si ya lo declaraste, corrige la declaración antes de un requerimiento especial de la "
    "DIAN (Art. 684 ET).",
    "Documenta la relación de causalidad si el servicio se usó realmente en la actividad "
    "(contrato, invitados y finalidad comercial).",
    "Separa las cuentas personales de las del negocio y conserva la factura electrónica "
    "(Art. 771-2 ET).",
)

REFERENCIAS_LEGALES: tuple[str, ...] = (
    "Art. 107 ET — relación de causalidad y gastos no deducibles",
    "Art. 647 ET — rechazo de deducciones y sanción por no enviar información",
    "Art. 648 ET — sanción por inexactitud",
    "Art. 485 ET — IVA descontable sólo con relación de causalidad",
    "Art. 771-2 ET — soportes de las deducciones",
    "Art. 684 ET — facultades de fiscalización de la DIAN",
)

MENSAJE_RIESGO = (
    "Riesgo alto de auditoría: el concepto corresponde a {descripcion} y carece de relación "
    "de causalidad con la actividad productora de renta (Art. 107 ET). La DIAN puede rechazar "
    "el costo o la deducción y aplicar sanción por inexactitud (Arts. 647 y 648 ET). No lo "
    "incluyas como gasto deducible ni como IVA descontable; si ya lo declaraste, corrige la "
    "declaración."
)


def _normalizar(texto: str | None) -> str:
    """Minúsculas, sin acentos y con los separadores reducidos a espacios."""
    if not texto:
        return ""
    descompuesto = unicodedata.normalize("NFKD", str(texto))
    sin_acentos = "".join(caracter for caracter in descompuesto if not unicodedata.combining(caracter))
    return re.sub(r"[^a-z0-9]+", " ", sin_acentos.lower()).strip()


_CONTEXTO_CLIENTE_DIRECTO = re.compile(
    r"(?:^|\s)(?:para|cliente)\s+(?:el|la|los|las|un|una|unos|unas)?\s*$"
)
_SENALES_PERSONALES_EN_CONTEXTO = re.compile(
    r"\b(?:personal|empleado|empleados|equipo|familia|familiar|hijos|hijo|viaje|"
    r"vacacion|vacaciones|turismo|descanso|regalo|celebracion|cumpleanos|aniversario)\b"
)


def _en_contexto_cliente(texto: str, posicion: int) -> bool:
    """True si la palabra describe al cliente del servicio («software para hotel»).

    Cubre la forma directa («para el hotel») y listas cortas («para restaurante y hotel»).
    No se aplica si entre ``para`` y la palabra hay una señal personal («para el personal
    de spa»), porque entonces el término sí describe el objeto del gasto.
    """
    antes = texto[:posicion]
    if _CONTEXTO_CLIENTE_DIRECTO.search(antes):
        return True
    marcas = list(re.finditer(r"\b(?:para|cliente)\b", antes))
    if not marcas:
        return False
    fragmento = antes[marcas[-1].end() :]
    if len(fragmento) > 60 or _SENALES_PERSONALES_EN_CONTEXTO.search(fragmento):
        return False
    return re.search(r"\b(?:y|e|o)\s+$", fragmento) is not None


def _coincide(texto: str, palabra: str, ignorar_contexto_cliente: bool = False) -> bool:
    """Coincidencia de palabra completa (evita ``spa`` dentro de ``espacio``).

    Con ``ignorar_contexto_cliente`` se descartan las apariciones que describen al
    cliente del servicio: «desarrollo de software para restaurante» o «consultoría para
    spa» no son un gasto personal del contribuyente.
    """
    patron = re.compile(rf"(?<![a-z0-9]){re.escape(palabra)}(?![a-z0-9])")
    for coincidencia in patron.finditer(texto):
        if ignorar_contexto_cliente and _en_contexto_cliente(texto, coincidencia.start()):
            continue
        return True
    return False


@dataclass(frozen=True)
class ResultadoRiesgo:
    """Reporte determinista de riesgo fiscal de un concepto."""

    nivel: str = NIVEL_VERDE
    categoria: str | None = None
    descripcion: str | None = None
    no_deducible: bool = False
    coincidencias: tuple[str, ...] = ()
    motivos: tuple[str, ...] = ()
    recomendaciones: tuple[str, ...] = ()
    referencias_legales: tuple[str, ...] = ()
    mensaje: str | None = None

    def como_dict(self) -> dict[str, Any]:
        return {
            "nivel": self.nivel,
            "categoria": self.categoria,
            "descripcion": self.descripcion,
            "no_deducible": self.no_deducible,
            "motivos": list(self.motivos),
            "recomendaciones": list(self.recomendaciones),
            "referencias_legales": list(self.referencias_legales),
        }


def evaluar_riesgo_fiscal(*textos: str | None) -> ResultadoRiesgo:
    """Clasifica uno o varios textos (concepto, descripción, mensaje) y devuelve el reporte.

    Un concepto personal/entretenimiento se clasifica siempre como ``rojo`` y
    ``no_deducible=True``. Cuando no hay coincidencias, devuelve ``verde`` para que el
    llamador pueda conservar su evaluación normal.
    """
    unidos = " ".join(texto for texto in textos if texto)
    normalizado = _normalizar(unidos)
    if not normalizado:
        return ResultadoRiesgo()

    coincidencias: list[str] = []
    categorias: list[str] = []
    for categoria, datos in CATEGORIAS_RIESGO.items():
        encontradas = [
            palabra
            for palabra in datos["palabras"]
            if _coincide(normalizado, palabra, ignorar_contexto_cliente=True)
        ]
        if encontradas:
            categorias.append(categoria)
            coincidencias.extend(encontradas)

    explicitas = [frase for frase in EXPRESIONES_USO_PERSONAL if _coincide(normalizado, frase)]
    coincidencias.extend(lex for lex in explicitas if lex not in coincidencias)

    if not categorias and not explicitas:
        return ResultadoRiesgo()

    descripcion = (
        CATEGORIAS_RIESGO[categorias[0]]["descripcion"]
        if categorias
        else "un gasto personal o no relacionado con la actividad productora de renta"
    )
    categoria = categorias[0] if categorias else "uso_personal"

    conceptos = ", ".join(dict.fromkeys(coincidencias[:6]))
    motivos = (
        f"El concepto «{_recortar(unidos)}» corresponde a {descripcion} y carece de relación "
        f"de causalidad con la actividad productora de renta (Art. 107 ET). Señales detectadas: "
        f"{conceptos}.",
        *MOTIVOS_BASE[1:],
    )

    return ResultadoRiesgo(
        nivel=NIVEL_ROJO,
        categoria=categoria,
        descripcion=descripcion,
        no_deducible=True,
        coincidencias=tuple(dict.fromkeys(coincidencias)),
        motivos=motivos,
        recomendaciones=RECOMENDACIONES_BASE,
        referencias_legales=REFERENCIAS_LEGALES,
        mensaje=MENSAJE_RIESGO.format(descripcion=descripcion),
    )


def _recortar(texto: str, limite: int = 160) -> str:
    limpio = re.sub(r"\s+", " ", texto).strip()
    return limpio if len(limpio) <= limite else f"{limpio[: limite - 1]}…"


__all__ = [
    "CATEGORIAS_RIESGO",
    "NIVEL_AMBAR",
    "NIVEL_ROJO",
    "NIVEL_VERDE",
    "REFERENCIAS_LEGALES",
    "ResultadoRiesgo",
    "evaluar_riesgo_fiscal",
]
