"""Bus de trazas en vivo (SSE) para la Caja de Cristal.

Cada consulta puede identificarse con un ``trace_id`` (uuid que genera el frontend).
El endpoint ``GET /api/trazas/{trace_id}`` abre un stream ``text/event-stream`` y
recibe, en orden, los eventos ya emitidos (replay) y los que lleguen después.

Diseño:
- ``asyncio.Queue`` por traza para el stream en vivo.
- ``deque`` con el buffer reciente para el replay (el cliente puede abrir el SSE
  después de iniciar la consulta).
- El pipeline tributario es síncrono y se ejecuta en un hilo (``asyncio.to_thread``);
  por eso la emisión desde el hilo usa ``loop.call_soon_threadsafe`` para no tocar la
  cola del event loop desde fuera.
- Las trazas vencidas se podan al crear/emitir, para que el diccionario no crezca.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)

ETAPAS = frozenset(
    {
        "parseo",
        "transcripcion",
        "interpretacion",
        "ocr",
        "reconstruccion",
        "clasificacion",
        "rag",
        "motor",
        "calculo",
    }
)
TAGS = frozenset({"UBL", "STT", "NLP", "OCR", "LLM", "RAG", "TAX", "OK", "ERR", "NET"})

TTL_ENTRADA = 180.0  # 3 min: cubre de sobra el replay (~60 s) de una consulta
HEARTBEAT_S = 15.0
MAX_EVENTOS = 200
MAX_DURACION_S = 120.0  # si nadie emite `fin`, el stream se cierra solo


class _Entrada:
    """Estado en memoria de una traza."""

    __slots__ = ("trace_id", "creado", "buffer", "cola", "cerrado", "ok")

    def __init__(self, trace_id: str) -> None:
        self.trace_id = trace_id
        self.creado = time.monotonic()
        self.buffer: deque[dict[str, Any]] = deque(maxlen=MAX_EVENTOS)
        self.cola: asyncio.Queue | None = None
        self.cerrado = False
        self.ok = True


class BusTrazas:
    """Registro de trazas activas con replay y suscripción en vivo."""

    def __init__(self) -> None:
        self._entradas: dict[str, _Entrada] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # Ciclo de vida
    # ------------------------------------------------------------------ #
    def crear(self, trace_id: str) -> _Entrada:
        """Devuelve la entrada de la traza, creándola si no existe."""
        with self._lock:
            self._podar_sin_lock()
            entrada = self._entradas.get(trace_id)
            if entrada is None:
                entrada = _Entrada(trace_id)
                self._entradas[trace_id] = entrada
            return entrada

    def _podar_sin_lock(self) -> None:
        """Elimina trazas vencidas (siempre con el lock tomado)."""
        limite = time.monotonic() - TTL_ENTRADA
        vencidas = [
            trace_id
            for trace_id, entrada in self._entradas.items()
            if entrada.creado < limite
        ]
        for trace_id in vencidas:
            self._entradas.pop(trace_id, None)

    # ------------------------------------------------------------------ #
    # Emisión
    # ------------------------------------------------------------------ #
    def _construir_evento(
        self, entrada: _Entrada, etapa: str, tag: str, mensaje: str
    ) -> dict[str, Any]:
        if etapa not in ETAPAS:
            logger.debug("Etapa de traza no estándar: %s", etapa)
        if tag not in TAGS:
            logger.debug("Tag de traza no estándar: %s", tag)
        return {
            "etapa": etapa,
            "tag": tag,
            "mensaje": mensaje,
            "ms": int((time.monotonic() - entrada.creado) * 1000),
        }

    def _encolar(self, entrada: _Entrada, evento: dict[str, Any]) -> None:
        """Coloca el evento en la cola del suscriptor (se ejecuta en el loop)."""
        cola = entrada.cola
        if cola is not None and not cola.full():
            cola.put_nowait(evento)

    def _publicar(
        self,
        entrada: _Entrada,
        evento: dict[str, Any],
        loop: asyncio.AbstractEventLoop | None,
    ) -> None:
        with self._lock:
            entrada.buffer.append(evento)
            cola = entrada.cola
        if cola is None:
            return  # sin suscriptor: el replay del buffer lo cubre
        if loop is not None:
            try:
                loop.call_soon_threadsafe(self._encolar, entrada, evento)
            except RuntimeError:
                # El loop se cerró (petición finalizada): no hay a quién entregar.
                logger.debug("Loop cerrado al emitir la traza %s", entrada.trace_id)
        else:
            self._encolar(entrada, evento)

    def emitir(
        self,
        trace_id: str,
        etapa: str,
        tag: str,
        mensaje: str,
        *,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        """Registra una traza. Seguro desde el hilo del pipeline o desde el loop."""
        entrada = self.crear(trace_id)
        evento = self._construir_evento(entrada, etapa, tag, mensaje)
        self._publicar(entrada, evento, loop)

    def finalizar(
        self,
        trace_id: str,
        ok: bool = True,
        *,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        """Emite ``fin`` y marca la traza como cerrada."""
        entrada = self.crear(trace_id)
        evento = {"evento": "fin", "ok": bool(ok)}
        with self._lock:
            entrada.cerrado = True
            entrada.ok = bool(ok)
        self._publicar(entrada, evento, loop)

    # ------------------------------------------------------------------ #
    # Consumo (SSE)
    # ------------------------------------------------------------------ #
    async def transmitir(self, trace_id: str) -> AsyncIterator[str]:
        """Genera los eventos SSE: replay del buffer y luego los nuevos."""
        entrada = self.crear(trace_id)
        with self._lock:
            if entrada.cola is None:
                entrada.cola = asyncio.Queue(maxsize=MAX_EVENTOS)
            replay = list(entrada.buffer)

        for evento in replay:
            yield _formatear(evento)
            if evento.get("evento") == "fin":
                return

        inicio = time.monotonic()
        while True:
            if time.monotonic() - inicio > MAX_DURACION_S:
                yield _formatear({"evento": "fin", "ok": False})
                return
            try:
                evento = await asyncio.wait_for(entrada.cola.get(), timeout=HEARTBEAT_S)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            yield _formatear(evento)
            if evento.get("evento") == "fin":
                return


def _formatear(evento: dict[str, Any]) -> str:
    """Serializa un evento al formato SSE."""
    if evento.get("evento") == "fin":
        datos = json.dumps({"ok": bool(evento.get("ok", True))}, ensure_ascii=False)
        return f"event: fin\ndata: {datos}\n\n"
    return f"event: traza\ndata: {json.dumps(evento, ensure_ascii=False)}\n\n"


BUS = BusTrazas()


class Trazador:
    """Fachada ligera para emitir trazas de una consulta concreta."""

    def __init__(
        self,
        trace_id: str,
        loop: asyncio.AbstractEventLoop | None = None,
        bus: BusTrazas | None = None,
    ) -> None:
        self.trace_id = trace_id
        self.loop = loop
        self.bus = bus or BUS
        self.bus.crear(trace_id)

    def traza(self, etapa: str, tag: str, mensaje: str) -> None:
        self.bus.emitir(self.trace_id, etapa, tag, mensaje, loop=self.loop)

    def fin(self, ok: bool = True) -> None:
        self.bus.finalizar(self.trace_id, ok, loop=self.loop)
