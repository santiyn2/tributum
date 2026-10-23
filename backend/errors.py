"""Errores de dominio del Agente Tributario y su traducción a respuestas HTTP.

Las excepciones se mapean a "Problem Details" (RFC 7807) con códigos HTTP acordes
y sin exponer trazas internas ni detalles de infraestructura al cliente.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

BASE_TIPO = "https://tributum.local/errores"


class ErrorTributum(Exception):
    """Error base del dominio tributario."""

    codigo: str = "error_interno"
    estado_http: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    titulo: str = "Error interno del motor tributario"
    detalle_por_defecto: str = "Ocurrió un error inesperado al procesar la solicitud."

    def __init__(self, detalle: str | None = None, *, contexto: dict[str, Any] | None = None) -> None:
        self.detalle = detalle or self.detalle_por_defecto
        self.contexto = contexto or {}
        super().__init__(self.detalle)

    def problem(self, instancia: str) -> dict[str, Any]:
        """Construye el cuerpo Problem Details para la respuesta HTTP."""
        cuerpo: dict[str, Any] = {
            "type": f"{BASE_TIPO}/{self.codigo}",
            "title": self.titulo,
            "status": self.estado_http,
            "detail": self.detalle,
            "instance": instancia,
            "codigo": self.codigo,
        }
        if self.contexto:
            cuerpo["contexto"] = self.contexto
        return cuerpo


class SolicitudInvalidaError(ErrorTributum):
    """La petición no trae los datos mínimos esperados."""

    codigo = "solicitud_invalida"
    estado_http = status.HTTP_400_BAD_REQUEST
    titulo = "Solicitud inválida"
    detalle_por_defecto = "La consulta enviada no es válida."


class XmlMalFormadoError(ErrorTributum):
    """El XML recibido no es parseable o tiene campos con formato incorrecto."""

    codigo = "xml_mal_formado"
    estado_http = 422
    titulo = "XML mal formado"
    detalle_por_defecto = "El comprobante recibido no pudo ser interpretado."


class ComprobanteNoSoportadoError(ErrorTributum):
    """El documento XML no corresponde a un comprobante electrónico conocido."""

    codigo = "comprobante_no_soportado"
    estado_http = 422
    titulo = "Comprobante no soportado"
    detalle_por_defecto = "El documento XML no corresponde a un comprobante electrónico soportado."


class ErrorInternoMotorError(ErrorTributum):
    """Falla inesperada del motor tributario."""

    codigo = "error_interno"
    estado_http = status.HTTP_500_INTERNAL_SERVER_ERROR
    titulo = "Error interno del motor tributario"
    detalle_por_defecto = "Ocurrió un error inesperado al analizar la solicitud."


class ErrorIntegracionIA(ErrorTributum):
    """El análisis semántico del modelo de lenguaje no pudo completarse."""

    codigo = "error_integracion_ia"
    estado_http = status.HTTP_502_BAD_GATEWAY
    titulo = "Error de integración con el modelo de lenguaje"
    detalle_por_defecto = (
        "No fue posible obtener el análisis semántico del modelo de lenguaje. "
        "Revisa las claves GEMINI_API_KEY/OPENROUTER_API_KEY o desactiva el modo estricto."
    )


class ArchivoDemasiadoGrandeError(ErrorTributum):
    """El archivo adjunto supera el tamaño máximo aceptado por la API."""

    codigo = "archivo_demasiado_grande"
    estado_http = 413
    titulo = "Archivo demasiado grande"
    detalle_por_defecto = "El archivo adjunto supera el tamaño máximo permitido."


def _respuesta_problem(cuerpo: dict[str, Any], estado_http: int) -> JSONResponse:
    return JSONResponse(
        status_code=estado_http,
        content=cuerpo,
        media_type="application/problem+json",
    )


def registrar_manejadores(app: FastAPI) -> None:
    """Registra en la app los manejadores de excepciones del dominio."""

    @app.exception_handler(ErrorTributum)
    async def _manejar_error_dominio(request: Request, exc: ErrorTributum) -> JSONResponse:
        logger.warning(
            "Error de dominio codigo=%s estado=%s ruta=%s detalle=%s contexto=%s",
            exc.codigo,
            exc.estado_http,
            request.url.path,
            exc.detalle,
            exc.contexto or None,
        )
        return _respuesta_problem(exc.problem(str(request.url.path)), exc.estado_http)

    @app.exception_handler(RequestValidationError)
    async def _manejar_error_validacion(request: Request, exc: RequestValidationError) -> JSONResponse:
        errores = [
            {
                "campo": ".".join(str(parte) for parte in error.get("loc", ())),
                "problema": error.get("msg", "valor inválido"),
                "tipo": error.get("type", "valor_invalido"),
            }
            for error in exc.errors()
        ]
        logger.warning("Solicitud inválida ruta=%s errores=%s", request.url.path, errores)
        cuerpo = {
            "type": f"{BASE_TIPO}/solicitud_invalida",
            "title": "Solicitud inválida",
            "status": status.HTTP_422_UNPROCESSABLE_ENTITY,
            "detail": "Uno o más campos de la solicitud no cumplen el formato esperado.",
            "instance": str(request.url.path),
            "codigo": "solicitud_invalida",
            "errores": errores,
        }
        return _respuesta_problem(cuerpo, status.HTTP_422_UNPROCESSABLE_ENTITY)

    @app.exception_handler(Exception)
    async def _manejar_error_inesperado(request: Request, exc: Exception) -> JSONResponse:
        # Se registra la traza completa en el servidor, nunca en la respuesta.
        logger.exception("Error no controlado ruta=%s metodo=%s", request.url.path, request.method)
        cuerpo = {
            "type": f"{BASE_TIPO}/error_interno",
            "title": "Error interno del motor tributario",
            "status": status.HTTP_500_INTERNAL_SERVER_ERROR,
            "detail": "Ocurrió un error inesperado al procesar la solicitud. Intenta nuevamente.",
            "instance": str(request.url.path),
            "codigo": "error_interno",
        }
        return _respuesta_problem(cuerpo, status.HTTP_500_INTERNAL_SERVER_ERROR)
