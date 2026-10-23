"""Configuración centralizada de logging del Agente Tributario.

Todos los módulos del backend obtienen su logger con `logging.getLogger(__name__)`;
este módulo configura el handler raíz una única vez al arrancar la aplicación.
"""

from __future__ import annotations

import logging
import sys

FORMATO = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
FECHA_FORMATO = "%Y-%m-%dT%H:%M:%S%z"


def configurar_logging(nivel: str = "INFO") -> None:
    """Configura el logger raíz del proceso.

    Args:
        nivel: nombre del nivel de logging (DEBUG, INFO, WARNING, ERROR).
    """
    logger = logging.getLogger(__name__)
    nivel_numerico = logging.getLevelNamesMapping().get(nivel.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(fmt=FORMATO, datefmt=FECHA_FORMATO))

    raiz = logging.getLogger()
    for existente in raiz.handlers[:]:
        raiz.removeHandler(existente)
    raiz.addHandler(handler)
    raiz.setLevel(nivel_numerico)

    # Uvicorn inunda la consola con cada petición estática: lo dejamos en WARNING.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    logger.debug("Logging configurado con nivel=%s", nivel.upper())
