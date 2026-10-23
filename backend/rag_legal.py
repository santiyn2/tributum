"""RAG legal simplificado sobre ``backend/normativa.md``.

No usa base vectorial: calcula similitud léxica (TF-IDF ligero) entre la consulta y cada
artículo, con refuerzo de las palabras clave declaradas dentro del propio documento.
Cero dependencias externas, suficiente para el MVP.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from tax_engine import normalizar_texto

logger = logging.getLogger(__name__)

RUTA_NORMATIVA = Path(__file__).resolve().parent / "normativa.md"
FUENTE = "normativa.md"

FRAGMENTO_POR_DEFECTO = (
    "No se recuperó un artículo específico de la normativa cargada. Se aplica el criterio general del "
    "Art. 107 del Estatuto Tributario colombiano: un gasto es deducible si tiene relación de causalidad "
    "con la actividad productora de renta, es necesario y está soportado con factura electrónica de venta "
    "expedida a nombre del contribuyente."
)

PATRON_SECCION = re.compile(r"^##\s+(?P<titulo>.+?)\s*$", re.MULTILINE)
PATRON_CLAVES = re.compile(r"^palabras clave\s*:\s*(?P<claves>.+)$", re.MULTILINE | re.IGNORECASE)
PATRON_TOKEN = re.compile(r"[a-z0-9]+")

PALABRAS_VACIAS = frozenset(
    {
        "para", "con", "los", "las", "del", "que", "por", "una", "uno", "unos", "unas", "como",
        "este", "esta", "esto", "son", "ser", "sus", "mas", "pero", "porque", "cuando", "donde",
        "cual", "cuales", "entre", "sobre", "todo", "toda", "todos", "todas", "muy", "sin",
        "debo", "puedo", "tengo", "hacer", "aplicar", "aplica", "cuanto", "cuantos", "es", "el",
        "la", "de", "en", "y", "o", "a", "al", "se", "su", "mi", "me", "te", "si", "no", "lo",
        "le", "les", "nos", "the", "and", "for", "with", "xml", "hola", "favor",
    }
)


@dataclass(frozen=True)
class Fragmento:
    """Un artículo de la normativa con sus tokens y palabras clave indexadas."""

    titulo: str
    texto: str
    claves: frozenset[str]
    tokens: frozenset[str]


@dataclass(frozen=True)
class ResultadoRAG:
    """Resultado de la recuperación legal."""

    fragmento: str
    titulo: str | None
    puntaje: float
    coincide: bool
    fuente: str = FUENTE


_cache: tuple[Fragmento, ...] | None = None


def _tokenizar(texto: str) -> list[str]:
    return [
        token
        for token in PATRON_TOKEN.findall(normalizar_texto(texto))
        if len(token) > 2 and token not in PALABRAS_VACIAS
    ]


def _dividir_secciones(contenido: str) -> tuple[Fragmento, ...]:
    coincidencias = list(PATRON_SECCION.finditer(contenido))
    fragmentos: list[Fragmento] = []

    for indice, coincidencia in enumerate(coincidencias):
        inicio = coincidencia.end()
        fin = coincidencias[indice + 1].start() if indice + 1 < len(coincidencias) else len(contenido)
        cuerpo = contenido[inicio:fin].strip()
        if not cuerpo:
            continue

        coincidencia_claves = PATRON_CLAVES.search(cuerpo)
        claves = (
            frozenset(_tokenizar(coincidencia_claves.group("claves")))
            if coincidencia_claves
            else frozenset()
        )
        fragmentos.append(
            Fragmento(
                titulo=coincidencia.group("titulo").strip(),
                texto=cuerpo,
                claves=claves,
                tokens=frozenset(_tokenizar(cuerpo)),
            )
        )

    if not fragmentos:
        texto = contenido.strip()
        if texto:
            logger.warning("La normativa no tiene secciones '## '; se indexa como bloque único.")
            fragmentos.append(
                Fragmento(titulo="Normativa", texto=texto, claves=frozenset(), tokens=frozenset(_tokenizar(texto)))
            )
    return tuple(fragmentos)


def _leer_normativa() -> tuple[Fragmento, ...]:
    if not RUTA_NORMATIVA.exists():
        logger.error("No se encontró el archivo de normativa en %s", RUTA_NORMATIVA)
        return ()
    try:
        return _dividir_secciones(RUTA_NORMATIVA.read_text(encoding="utf-8"))
    except OSError as exc:
        logger.error("No se pudo leer la normativa (%s): %s", RUTA_NORMATIVA, exc)
        return ()


def _obtener_fragmentos() -> tuple[Fragmento, ...]:
    global _cache
    if _cache is None:
        _cache = _leer_normativa()
        logger.info("Normativa indexada: %d artículo(s) desde %s", len(_cache), FUENTE)
    return _cache


def recargar_normativa() -> None:
    """Invalida la caché de la normativa (útil en desarrollo y pruebas)."""
    global _cache
    _cache = None


def _puntuar(consulta: str, fragmentos: tuple[Fragmento, ...]) -> list[tuple[float, Fragmento]]:
    tokens_consulta = set(_tokenizar(consulta))
    if not tokens_consulta:
        return [(0.0, fragmento) for fragmento in fragmentos]

    apariciones: Counter[str] = Counter()
    for fragmento in fragmentos:
        apariciones.update(fragmento.tokens)

    total = len(fragmentos)
    evaluados: list[tuple[float, Fragmento]] = []
    for fragmento in fragmentos:
        puntaje = 0.0
        for token in tokens_consulta & fragmento.tokens:
            idf = math.log(1 + total / max(apariciones[token], 1))
            puntaje += idf * (1.6 if token in fragmento.claves else 1.0)
        evaluados.append((round(puntaje, 4), fragmento))

    evaluados.sort(key=lambda par: par[0], reverse=True)
    return evaluados


def buscar_sustento_legal_detallado(mensaje: str) -> ResultadoRAG:
    """Recupera el artículo más relacionado, con su título y puntaje de similitud."""
    fragmentos = _obtener_fragmentos()
    if not fragmentos:
        logger.warning("RAG sin normativa disponible: se devuelve el criterio general.")
        return ResultadoRAG(FRAGMENTO_POR_DEFECTO, None, 0.0, False)

    puntaje, mejor = _puntuar(mensaje or "", fragmentos)[0]
    if puntaje <= 0:
        general = next(
            (fragmento for fragmento in fragmentos if "general" in normalizar_texto(fragmento.titulo)),
            fragmentos[0],
        )
        logger.info("RAG sin coincidencia léxica: se devuelve '%s' como criterio general.", general.titulo)
        return ResultadoRAG(
            f"{FRAGMENTO_POR_DEFECTO}\n\n{general.texto}",
            general.titulo,
            0.0,
            False,
        )

    logger.info("RAG recuperó '%s' (puntaje %.3f).", mejor.titulo, puntaje)
    return ResultadoRAG(mejor.texto, mejor.titulo, puntaje, True)


def buscar_sustento_legal(mensaje: str) -> str:
    """Devuelve el fragmento de ``normativa.md`` más relacionado con el mensaje."""
    return buscar_sustento_legal_detallado(mensaje).fragmento
