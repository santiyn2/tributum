"""Transcripción de audio con Groq Whisper.

Recibe bytes de un archivo de audio y devuelve el texto transcrito en español.
El modelo determina el idioma, pero se fuerza ``language="es"`` para optimizar
la transcripción de consultas tributarias en español.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# Formatos aceptados por Groq Whisper. Incluye los que produce MediaRecorder en el
# navegador (audio/webm en Chrome/Edge, audio/ogg en Firefox, audio/mp4 en Safari).
EXTENSIONES_AUDIO_VALIDAS = frozenset(
    {".mp3", ".wav", ".m4a", ".ogg", ".webm", ".mp4", ".mpeg", ".mpga", ".opus", ".flac"}
)
TAMANIO_MAXIMO_BYTES = 25 * 1024 * 1024  # 25 MB


_cliente_groq: object | None = None


def _obtener_cliente_groq():
    """Crea el cliente de Groq una sola vez, con timeout para no colgar la petición."""
    global _cliente_groq
    if _cliente_groq is None:
        from groq import Groq  # import perezoso

        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY no configurada.")
        _cliente_groq = Groq(api_key=api_key, timeout=60.0, max_retries=1)
    return _cliente_groq


def _modelo_whisper() -> str:
    return os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo").strip()


def _nombre_para_envio(nombre_archivo: str | None) -> str:
    """Devuelve un nombre con extensión válida para Groq.

    Groq infiere el formato de audio por la extensión del nombre del archivo que se
    sube; enviarlo sin extensión provoca un ``400 unsupported_audio_format``.
    """
    sufijo = Path(nombre_archivo).suffix.lower() if nombre_archivo else ""
    if sufijo not in EXTENSIONES_AUDIO_VALIDAS:
        sufijo = ".wav"
    return f"audio{sufijo}"


def transcribir_audio_groq(archivo_audio_bytes: bytes, nombre_archivo: str | None = None) -> str:
    """Transcribe un archivo de audio a texto usando Groq Whisper.

    Args:
        archivo_audio_bytes: contenido binario del archivo de audio.
        nombre_archivo: nombre original del archivo; de él se toma la extensión que
            Groq usa para detectar el formato (.mp3, .wav, .m4a, .ogg).

    Returns:
        Texto transcrito en español (cadena vacía si Whisper no detectó voz).

    Raises:
        ValueError: si el audio está vacío o supera el límite.
        RuntimeError: si la API de Groq falla o no está configurada.
    """
    if not archivo_audio_bytes:
        raise ValueError("El archivo de audio está vacío.")
    if len(archivo_audio_bytes) > TAMANIO_MAXIMO_BYTES:
        raise ValueError(
            f"El audio supera el límite de {TAMANIO_MAXIMO_BYTES // (1024 * 1024)} MB."
        )

    nombre_envio = _nombre_para_envio(nombre_archivo)
    logger.info(
        "Transcribiendo audio de %d bytes (envío como '%s') con Groq Whisper...",
        len(archivo_audio_bytes),
        nombre_envio,
    )

    try:
        cliente = _obtener_cliente_groq()
        modelo = _modelo_whisper()

        # Groq exige el nombre con extensión válida para detectar el formato del audio.
        transcricion = cliente.audio.transcriptions.create(
            file=(nombre_envio, archivo_audio_bytes),
            model=modelo,
            language="es",
            temperature=0.0,
        )

        texto = (transcricion.text or "").strip()
        if not texto:
            logger.warning("Groq Whisper devolvió una transcripción vacía.")
            return ""

        logger.info("Transcripción completa: %d caracteres.", len(texto))
        return texto

    except ImportError as exc:
        logger.error("La librería 'groq' no está instalada: %s", exc)
        raise RuntimeError("SDK de Groq no disponible.") from exc
    except Exception as exc:  # red de seguridad: nunca tumbar el endpoint por audio
        logger.exception("Error al transcribir audio con Groq: %s", exc)
        raise RuntimeError(f"No se pudo transcribir el audio: {exc}") from exc


def es_audio(nombre_archivo: str | None) -> bool:
    """Indica si el nombre de archivo corresponde a un formato de audio soportado."""
    if not nombre_archivo:
        return False
    return Path(nombre_archivo).suffix.lower() in EXTENSIONES_AUDIO_VALIDAS
