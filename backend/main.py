"""API del Agente Tributario (FastAPI).

Flujo del endpoint principal:
    archivo/mensaje -> xml_parser.parsear_factura -> tax_engine.calcular_impuesto_freelance
    -> respuesta JSON estructurada + mensaje explicativo.
"""

from __future__ import annotations

import asyncio
import codecs
import json
import logging
import os
import re
import sys
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

DIRECTORIO_BACKEND = Path(__file__).resolve().parent
if str(DIRECTORIO_BACKEND) not in sys.path:  # permite `uvicorn backend.main:app` desde la raíz
    sys.path.insert(0, str(DIRECTORIO_BACKEND))

from dotenv import load_dotenv  # noqa: E402
from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from ai_agent import analizar_intencion  # noqa: E402
from calendario import CalendarioInvalido, construir_calendario  # noqa: E402
from errors import (  # noqa: E402
    ArchivoDemasiadoGrandeError,
    ErrorIntegracionIA,
    SolicitudInvalidaError,
    XmlMalFormadoError,
    registrar_manejadores,
)
from excel_renta import construir_excel_renta  # noqa: E402
from logging_config import configurar_logging  # noqa: E402
from models import (  # noqa: E402
    AlertaTributaria,
    AnalisisSemantico,
    ArticuloExplicacion,
    CalculoImpuesto,
    ConsultaRequest,
    DatosFactura,
    ExplicacionCifra,
    ExportacionRentaRequest,
    FragmentoRAGExplicacion,
    RespuestaConsulta,
    RespuestaSalud,
    RiesgoFiscal,
    SimulacionRequest,
    SimulacionResponse,
    SustentoLegal,
    ValidacionCampo,
)
from rag_legal import buscar_sustento_legal_detallado  # noqa: E402
from montos import MontoDeclarado, extraer_montos_declarados  # noqa: E402
from riesgo_fiscal import ResultadoRiesgo, evaluar_riesgo_fiscal  # noqa: E402
from tax_engine import (  # noqa: E402
    CATEGORIA_HONORARIOS,
    ROL_GASTO,
    ROL_INGRESO,
    calcular_impuesto_freelance,
    comprobante_sustenta_gasto,
    normalizar_texto,
)
from validaciones import (  # noqa: E402
    normalizar_identificacion,
    validar_cufe,
    validar_nit,
)
from xml_parser import FacturaParseada, parsear_factura  # noqa: E402
from audio_transcriber import es_audio, transcribir_audio_groq  # noqa: E402
from trazas import BUS, Trazador  # noqa: E402

BASE_DIR = DIRECTORIO_BACKEND.parent
FRONTEND_DIR = BASE_DIR / "frontend"
load_dotenv(BASE_DIR / ".env")
load_dotenv(DIRECTORIO_BACKEND / ".env")

configurar_logging(os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger("agente_tributario")

VERSION = "0.6.0"
MAX_XML_BYTES = int(os.getenv("MAX_XML_MB", "2")) * 1024 * 1024
MEDIA_TYPE_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

app = FastAPI(
    title="Agente Tributario",
    description="Motor tributario colombiano para contribuyentes freelance: lectura de facturas "
    "electrónicas de la DIAN (UBL 2.1), retención en la fuente en COP y ahorro por deducción "
    "según el Estatuto Tributario.",
    version=VERSION,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

registrar_manejadores(app)


# --------------------------------------------------------------------------- #
# Entrada: JSON, multipart/form-data o XML crudo
# --------------------------------------------------------------------------- #
def _texto_formulario(valor: Any) -> str | None:
    if isinstance(valor, str) and valor.strip():
        return valor.strip()
    return None


def _bandera_formulario(valor: Any) -> bool:
    """Interpreta una bandera booleana venida de un formulario (``"true"``, ``"1"``, ``"on"``)."""
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, str):
        return valor.strip().lower() in {"1", "true", "si", "sí", "on", "yes"}
    return False


def _rol_formulario(valor: Any) -> str:
    """Normaliza el rol del comprobante; cualquier valor desconocido cae a ``ingreso``."""
    if isinstance(valor, str) and valor.strip().lower() in {ROL_INGRESO, ROL_GASTO}:
        return valor.strip().lower()
    return ROL_INGRESO


PATRON_TRACE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _trace_id_valido(valor: Any) -> str | None:
    """Acepta sólo identificadores seguros para la ruta SSE (uuid, guiones)."""
    texto = _texto_formulario(valor)
    if texto and PATRON_TRACE_ID.fullmatch(texto):
        return texto
    return None


def _decodificar_archivo(crudo: bytes, nombre: str | None) -> str:
    if not crudo:
        raise XmlMalFormadoError(
            "El archivo XML está vacío.",
            contexto={"nombre_archivo": nombre or "sin_nombre"},
        )
    if len(crudo) > MAX_XML_BYTES:
        raise ArchivoDemasiadoGrandeError(
            f"El archivo supera el límite permitido de {MAX_XML_BYTES // (1024 * 1024)} MB. "
            "Comprime o divide el XML antes de enviarlo.",
            contexto={"nombre_archivo": nombre or "sin_nombre", "bytes": len(crudo), "limite_bytes": MAX_XML_BYTES},
        )
    if nombre and not nombre.lower().endswith(".xml"):
        logger.warning("Se recibió un archivo con extensión distinta a .xml: %s", nombre)

    # Respeta el encoding declarado por el proveedor (muchos emiten ISO-8859-1 o
    # windows-1252). Decodificar todo como UTF-8 con reemplazo corrompía nombres y
    # descripciones con tildes/ñ.
    if crudo.startswith(codecs.BOM_UTF8):
        return crudo.decode("utf-8-sig")
    if crudo.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return crudo.decode("utf-16")

    cabecera = crudo[:256].decode("ascii", errors="ignore")
    coincidencia = re.search(
        r"<\?xml[^>]*encoding=[\"']([A-Za-z0-9._-]+)", cabecera, re.IGNORECASE
    )
    if coincidencia:
        codificacion = coincidencia.group(1)
        try:
            return crudo.decode(codificacion)
        except (LookupError, UnicodeDecodeError):
            logger.warning(
                "El archivo %s declara un encoding no utilizable (%s): se intenta UTF-8/latin-1.",
                nombre,
                codificacion,
            )

    try:
        return crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        logger.warning("El archivo %s no está en UTF-8: se decodifica como latin-1.", nombre)
        return crudo.decode("latin-1")


async def _extraer_entrada(
    request: Request,
    preparar_traza: Callable[[str], Any] | None = None,
) -> tuple[str | None, str | None, str | None, bool, str, Any]:
    """Devuelve ``(mensaje, xml, nombre_archivo, exportacion, rol, trazador)``.

    Si el archivo adjunto es de audio (.mp3, .wav, .m4a, .ogg), se transcribe con
    Groq Whisper y el texto resultante se devuelve como ``mensaje`` (sin XML).
    La bandera ``exportacion`` activa el régimen de exportación de servicios
    (IVA exento, sin retención en la fuente) en el motor determinista; ``rol``
    distingue si el comprobante es un ingreso propio o una compra.
    ``preparar_traza`` crea el trazador SSE cuando la petición trae ``trace_id``.
    """
    tipo_contenido = (request.headers.get("content-type") or "").lower()

    if "multipart/form-data" in tipo_contenido or "x-www-form-urlencoded" in tipo_contenido:
        formulario = await request.form()
        mensaje = _texto_formulario(formulario.get("mensaje"))
        exportacion = _bandera_formulario(formulario.get("exportacion"))
        rol = _rol_formulario(formulario.get("rol"))
        trace_id = _trace_id_valido(formulario.get("trace_id"))
        trazador = preparar_traza(trace_id) if (trace_id and preparar_traza) else None
        archivo = formulario.get("archivo") or formulario.get("xml") or formulario.get("file")
        if hasattr(archivo, "read"):
            nombre = getattr(archivo, "filename", None) or ""
            # Corta antes de leer: un archivo enorme no debe cargarse en memoria y luego rechazarse.
            tamano = getattr(archivo, "size", None)
            if isinstance(tamano, int) and not es_audio(nombre) and tamano > MAX_XML_BYTES:
                raise ArchivoDemasiadoGrandeError(
                    f"El archivo supera el límite permitido de {MAX_XML_BYTES // (1024 * 1024)} MB. "
                    "Comprime o divide el XML antes de enviarlo.",
                    contexto={"nombre_archivo": nombre, "bytes": tamano, "limite_bytes": MAX_XML_BYTES},
                )
            contenido = await archivo.read()

            if es_audio(nombre):
                if not contenido:
                    raise SolicitudInvalidaError("El archivo de audio está vacío.", contexto={"nombre_archivo": nombre})
                try:
                    texto_transcrito = transcribir_audio_groq(contenido, nombre)
                except RuntimeError as exc:
                    raise ErrorIntegracionIA(
                        "No se pudo transcribir el audio. Verifica que GROQ_API_KEY esté configurada "
                        "y que el archivo sea un audio válido y audible.",
                        contexto={"nombre_archivo": nombre},
                    ) from exc
                if not texto_transcrito.strip():
                    raise SolicitudInvalidaError(
                        "No se pudo obtener texto del audio: la transcripción quedó vacía. "
                        "Verifica que el archivo tenga voz audible y un formato soportado "
                        "(.mp3, .wav, .m4a, .ogg, .webm).",
                        contexto={"nombre_archivo": nombre},
                    )
                if trazador is not None:
                    trazador.traza(
                        "transcripcion",
                        "STT",
                        f"Whisper transcribió {len(texto_transcrito.strip())} caracteres de audio.",
                    )
                # Si además escribió un mensaje, se conserva: se une al texto transcrito
                # para que el cerebro semántico y el RAG tengan ambos aportes.
                if mensaje and mensaje.strip():
                    return f"{mensaje.strip()} {texto_transcrito.strip()}", None, nombre, exportacion, rol, trazador
                return texto_transcrito, None, nombre, exportacion, rol, trazador

            return mensaje, _decodificar_archivo(contenido, nombre), nombre, exportacion, rol, trazador
        return mensaje, _texto_formulario(archivo), None, exportacion, rol, trazador

    if "json" in tipo_contenido:
        try:
            cuerpo = await request.json()
        except json.JSONDecodeError as exc:
            raise SolicitudInvalidaError("El cuerpo JSON está mal formado.") from exc
        if not isinstance(cuerpo, dict):
            raise SolicitudInvalidaError("El cuerpo JSON debe ser un objeto con los campos 'mensaje' y/o 'xml'.")
        try:
            consulta = ConsultaRequest.model_validate(cuerpo)
        except ValidationError as exc:
            raise SolicitudInvalidaError(
                f"La solicitud JSON tiene {exc.error_count()} campo(s) con formato inválido.",
                contexto={"errores": [error.get("msg", "") for error in exc.errors()]},
            ) from exc
        trace_id = _trace_id_valido(consulta.trace_id)
        trazador = preparar_traza(trace_id) if (trace_id and preparar_traza) else None
        return (
            (consulta.mensaje or "").strip() or None,
            consulta.xml,
            None,
            consulta.exportacion,
            consulta.rol,
            trazador,
        )

    if "xml" in tipo_contenido:
        crudo = await request.body()
        return None, _decodificar_archivo(crudo, "cuerpo.xml"), "cuerpo.xml", False, ROL_INGRESO, None

    raise SolicitudInvalidaError(
        "Content-Type no soportado. Envía JSON, multipart/form-data con el archivo XML o XML crudo.",
        contexto={"content_type": tipo_contenido or "ausente"},
    )


# --------------------------------------------------------------------------- #
# Auditoría del comprobante
# --------------------------------------------------------------------------- #
def _auditar_factura(factura: FacturaParseada) -> tuple[list[ValidacionCampo], list[AlertaTributaria]]:
    validaciones: list[ValidacionCampo] = []
    alertas: list[AlertaTributaria] = []

    if factura.emisor_nit:
        resultado = validar_nit(factura.emisor_nit)
        if resultado.valido:
            validaciones.append(
                ValidacionCampo(
                    campo="emisor_nit",
                    estado="ok",
                    mensaje="NIT del emisor válido (módulo 11 · DIAN); dígito de verificación "
                    f"{resultado.metadatos.get('digito_verificacion')}.",
                )
            )
        else:
            motivo = resultado.motivo or "El NIT del emisor no es válido."
            validaciones.append(ValidacionCampo(campo="emisor_nit", estado="error", mensaje=motivo))
            alertas.append(
                AlertaTributaria(codigo="NIT_INVALIDO", severidad="alta", campo="emisor_nit", mensaje=motivo)
            )
    else:
        validaciones.append(
            ValidacionCampo(
                campo="emisor_nit",
                estado="error",
                mensaje="El comprobante no incluye la identificación del emisor.",
            )
        )
        alertas.append(
            AlertaTributaria(
                codigo="NIT_AUSENTE",
                severidad="alta",
                campo="emisor_nit",
                mensaje="No se encontró el NIT del emisor en el XML de la factura electrónica.",
            )
        )

    if factura.cufe:
        resultado_cufe = validar_cufe(factura.cufe)
        advertencias_cufe = resultado_cufe.advertencias
        validaciones.append(
            ValidacionCampo(
                campo="cufe",
                estado="advertencia" if advertencias_cufe else "ok",
                mensaje=" ".join(advertencias_cufe)
                or "CUFE presente con la estructura esperada (96 caracteres hexadecimales).",
            )
        )
        if not resultado_cufe.valido:
            alertas.append(
                AlertaTributaria(
                    codigo="CUFE_INVALIDO",
                    severidad="alta",
                    campo="cufe",
                    mensaje=resultado_cufe.motivo or "El CUFE no supera la validación.",
                )
            )
        for advertencia in advertencias_cufe:
            alertas.append(
                AlertaTributaria(codigo="CUFE_NO_ESTANDAR", severidad="baja", campo="cufe", mensaje=advertencia)
            )
    else:
        validaciones.append(
            ValidacionCampo(
                campo="cufe",
                estado="advertencia",
                mensaje="El documento no expone CUFE: no se pudo verificar la validación ante la DIAN.",
            )
        )

    diferencia = round(factura.base_gravable + factura.iva_monto - factura.total, 2)
    if abs(diferencia) > 0.05:
        validaciones.append(
            ValidacionCampo(
                campo="cuadre_montos",
                estado="error",
                mensaje=f"La base más el IVA difieren del total en {diferencia:.2f}.",
            )
        )
        alertas.append(
            AlertaTributaria(
                codigo="MONTOS_INCOHERENTES",
                severidad="alta",
                campo="total",
                mensaje=f"Base {factura.base_gravable:.2f} + IVA {factura.iva_monto:.2f} "
                f"≠ total {factura.total:.2f} (diferencia {diferencia:.2f}).",
            )
        )
    else:
        validaciones.append(
            ValidacionCampo(campo="cuadre_montos", estado="ok", mensaje="Base + IVA coincide con el total.")
        )

    if factura.iva_monto <= 0:
        validaciones.append(
            ValidacionCampo(
                campo="iva_monto",
                estado="advertencia",
                mensaje="El comprobante no declara IVA (tarifa 0%, exento o no declarado).",
            )
        )
        alertas.append(
            AlertaTributaria(
                codigo="IVA_NO_DECLARADO",
                severidad="baja",
                campo="iva_monto",
                mensaje="No se declaró IVA: verifica que el comprobante sea válido para sustentar el gasto.",
            )
        )

    for advertencia in factura.advertencias:
        alertas.append(
            AlertaTributaria(codigo="PARSER_ADVERTENCIA", severidad="baja", mensaje=advertencia)
        )

    return validaciones, alertas


def _calificar(alertas: list[AlertaTributaria]) -> tuple[int, str]:
    """Puntaje 0-100 y estado global a partir de las alertas encontradas."""
    penalizacion = {"alta": 25, "media": 12, "baja": 5}
    puntaje = max(0, 100 - sum(penalizacion.get(alerta.severidad, 5) for alerta in alertas))
    if puntaje >= 90:
        return puntaje, "valido"
    if puntaje >= 60:
        return puntaje, "con_observaciones"
    return puntaje, "invalido"


def _riesgo_modelo(riesgo: ResultadoRiesgo) -> RiesgoFiscal:
    """Convierte el reporte determinista al contrato de respuesta."""
    return RiesgoFiscal(**riesgo.como_dict())


def _alertas_riesgo(riesgo: ResultadoRiesgo) -> list[AlertaTributaria]:
    """Dos alertas de severidad alta: el radar del frontend se pinta rojo de inmediato."""
    if not riesgo.no_deducible:
        return []
    motivos = list(riesgo.motivos)
    alta_causalidad = motivos[0] if motivos else (
        "El gasto carece de relación de causalidad con la actividad productora de renta (Art. 107 ET)."
    )
    alta_sancion = motivos[1] if len(motivos) > 1 else (
        "La DIAN puede rechazar el costo y aplicar sanción por inexactitud (Arts. 647 y 648 ET)."
    )
    return [
        AlertaTributaria(
            codigo="GASTO_SIN_CAUSALIDAD",
            severidad="alta",
            campo="concepto",
            mensaje=alta_causalidad,
        ),
        AlertaTributaria(
            codigo="SANCION_INEXACTITUD",
            severidad="alta",
            campo="concepto",
            mensaje=alta_sancion,
        ),
    ]


def _moneda_configurada() -> str:
    """Moneda configurada por entorno (``COP`` por defecto)."""
    return os.getenv("MONEDA", "COP").strip().upper() or "COP"


def _formato_moneda(valor: float, moneda: str) -> str:
    """Formatea un monto según la moneda: el peso colombiano no usa centavos."""
    if moneda.upper() == "COP":
        return f"{moneda} {valor:,.0f}".replace(",", ".")
    return f"{moneda} {valor:,.2f}"


def _mensaje_explicativo(
    factura: FacturaParseada,
    calculo: dict[str, Any],
    motivo_deducibilidad: str,
    alertas: list[AlertaTributaria],
    sustento: str | None = None,
    riesgo: ResultadoRiesgo | None = None,
) -> str:
    moneda = calculo["moneda"]
    sello = " · ".join(
        parte for parte in (factura.version, "DIAN" if factura.formato == "UBL_DIAN" else None) if parte
    )
    partes = [
        f"Analicé la {factura.tipo_comprobante or 'factura'} "
        f"{factura.numero or 'sin número'} de {factura.emisor_razon_social or 'emisor no identificado'} "
        f"(NIT {factura.emisor_nit or 'no declarado'})"
        + (f" del formato {sello}." if sello else ".")
    ]
    partes.append(
        f"Base imponible {_formato_moneda(factura.base_gravable, moneda)}, "
        f"IVA {_formato_moneda(factura.iva_monto, moneda)} y total {_formato_moneda(factura.total, moneda)}."
    )
    if calculo.get("rol") == ROL_GASTO:
        if riesgo is not None and riesgo.no_deducible:
            partes.append(
                f"El comprobante acredita una compra tuya de {riesgo.descripcion}: no hay retención "
                "en la fuente a tu cargo (eres el pagador). Sin embargo, el gasto no es deducible de "
                "renta y el IVA no es descontable."
            )
        elif calculo["es_deducible"]:
            partes.append(
                f"El concepto se clasificó como {calculo['categoria_descripcion'].lower()} y el comprobante "
                "acredita una compra tuya: no hay retención en la fuente a tu cargo (eres el pagador). El "
                f"efecto fiscal es la deducción de renta y el IVA descontable "
                f"({_formato_moneda(factura.iva_monto, moneda)}) si eres responsable de IVA (Art. 485 ET)."
            )
        else:
            partes.append(
                f"El concepto se clasificó como {calculo['categoria_descripcion'].lower()} y el comprobante "
                "acredita una compra tuya: no hay retención en la fuente a tu cargo (eres el pagador). "
                "Sin embargo, el gasto no es deducible de renta y el IVA no es descontable."
            )
    else:
        partes.append(
            f"El concepto se clasificó como {calculo['categoria_descripcion'].lower()}, "
            f"por lo que la retención en la fuente es del {calculo['tasa_retencion']:.0f}% "
            f"({_formato_moneda(calculo['retencion_fuente'], moneda)})."
        )
    partes.append(f"Deducibilidad: {motivo_deducibilidad}")
    if calculo.get("iva_exento"):
        partes.append(
            "La operación está en régimen de exportación de servicios: se factura exenta de IVA "
            "(Art. 481 ET lit. c) y el pagador del exterior no practica retención en la fuente, "
            "por lo que el total neto equivale a la base imponible."
        )
    if calculo.get("rol") == ROL_GASTO:
        if calculo["es_deducible"]:
            partes.append(
                f"El ahorro estimado de renta es {_formato_moneda(calculo['ahorro_por_deduccion'], moneda)}, "
                f"calculado sobre el valor del gasto ({_formato_moneda(calculo['base_deducible'], moneda)})."
            )
        else:
            partes.append("No se estima ahorro por deducción sobre esta compra.")
        if calculo["es_deducible"]:
            partes.append(
                f"El desembolso sin IVA es {_formato_moneda(calculo['costo_neto'], moneda)} y el IVA "
                f"descontable asciende a {_formato_moneda(factura.iva_monto, moneda)} si eres responsable de IVA."
            )
        else:
            partes.append(
                f"El desembolso sin IVA es {_formato_moneda(calculo['costo_neto'], moneda)}; el IVA de "
                f"{_formato_moneda(factura.iva_monto, moneda)} no es descontable porque el gasto no tiene "
                "relación de causalidad (Art. 485 ET)."
            )
    elif calculo["es_deducible"]:
        if calculo.get("origen_gasto") == "declarado_por_usuario":
            partes.append(
                f"El ahorro estimado de renta es {_formato_moneda(calculo['ahorro_por_deduccion'], moneda)}, "
                f"calculado sobre el gasto de {_formato_moneda(calculo['base_deducible'], moneda)} que "
                "declaraste (no sobre la base de la factura adjunta)."
            )
        else:
            partes.append(
                f"El ahorro estimado de renta es {_formato_moneda(calculo['ahorro_por_deduccion'], moneda)}."
            )
        partes.append(
            f"El total neto que te llegaría a la cuenta es {_formato_moneda(calculo['costo_neto'], moneda)}."
        )
    else:
        partes.append(
            "No se estima ahorro por deducción y el flujo neto a recibir es "
            f"{_formato_moneda(calculo['costo_neto'], moneda)}."
        )

    if sustento:
        partes.append(f"Sustento legal: {sustento}.")

    if alertas:
        criticas = [alerta for alerta in alertas if alerta.severidad == "alta"]
        partes.append(
            f"Detecté {len(alertas)} observación(es)"
            + (f", {len(criticas)} de severidad alta." if criticas else ".")
        )
    else:
        partes.append("Sin observaciones: el comprobante es consistente.")
    return " ".join(partes)


def _componer_consulta(mensaje: str | None, factura: FacturaParseada, exportacion: bool = False) -> str:
    """Une el mensaje del usuario con los datos del comprobante para el análisis semántico."""
    partes = []
    if mensaje:
        partes.append(mensaje.strip())
    contexto = [
        f"comprobante: {factura.tipo_comprobante or 'no identificado'}",
        f"concepto: {factura.concepto or 'no declarado'}",
        f"emisor: {factura.emisor_razon_social or 'no identificado'}",
    ]
    if exportacion:
        contexto.append("regimen: exportacion de servicios al exterior (exento de IVA)")
    partes.append("Datos del comprobante -> " + " | ".join(contexto))
    return " ".join(partes)


def _resolver_gasto_declarado(
    mensaje: str | None,
    factura: FacturaParseada,
    intencion: dict[str, Any],
) -> dict[str, Any]:
    """Resuelve el gasto deducible que el usuario declaró, con triple control.

    Defensa en profundidad frente a cifras inventadas:
    1. El extractor **determinista** (``montos.py``) lista las cifras que el usuario dijo.
    2. La IA sólo puede *señalar* cuál de ellas es el gasto; si propone una cifra que no
       está en esa lista, se descarta y se deja constancia.
    3. Si la IA no señala nada, se usa la cifra declarada que no coincide con la base de la
       factura (el ingreso). Ante ambigüedad no se inventa nada.

    Returns:
        ``{"gasto", "origen", "alertas"}`` donde ``gasto`` es ``None`` si no hay certeza.
    """
    montos = extraer_montos_declarados(mensaje)
    propuesto = intencion.get("monto_gasto_declarado")
    alertas: list[AlertaTributaria] = []

    coincidencia = None
    if propuesto is not None:
        tolerancia = max(abs(float(propuesto)) * 0.01, 1.0)
        coincidencia = next(
            (monto for monto in montos if abs(float(monto.valor) - float(propuesto)) <= tolerancia), None
        )
        if coincidencia is None:
            alertas.append(
                AlertaTributaria(
                    codigo="MONTO_IA_DESCARTADO",
                    severidad="baja",
                    campo="monto_gasto_declarado",
                    mensaje=f"La IA propuso un gasto de {propuesto:.0f} que no aparece en tu mensaje: "
                    "se descartó y sólo se usan las cifras que declaraste explícitamente.",
                )
            )

    # Respaldo determinista: sólo una cifra introducida por una señal de gasto
    # ("compré/pagué/gasté…"). Un número de factura o un NIT suelto no es un gasto.
    elegido = coincidencia
    if elegido is None:
        candidatos = [
            monto for monto in montos if _senal_monto(mensaje or "", monto) == "gasto"
        ]
        elegido = candidatos[0] if len(candidatos) == 1 else None

    # La cifra señalada como gasto no puede venir introducida como ingreso ("facturé 8M").
    if elegido is not None and _senal_monto(mensaje or "", elegido) == "ingreso":
        alertas.append(
            AlertaTributaria(
                codigo="MONTO_AMBIGUO",
                severidad="media",
                campo="monto_gasto_declarado",
                mensaje="La cifra señalada como gasto está introducida como ingreso en tu mensaje: "
                "se ignoró para no duplicar el ahorro por deducción.",
            )
        )
        elegido = None

    # El gasto tampoco puede coincidir con la base de la factura adjunta (sería el mismo dinero
    # contado dos veces: ingreso y gasto), aunque la IA lo haya señalado.
    if elegido is not None:
        tolerancia_base = max(abs(float(factura.base_gravable)) * 0.01, 1.0)
        if abs(float(elegido.valor) - float(factura.base_gravable)) <= tolerancia_base:
            alertas.append(
                AlertaTributaria(
                    codigo="MONTO_AMBIGUO",
                    severidad="media",
                    campo="monto_gasto_declarado",
                    mensaje="La cifra señalada como gasto coincide con la base de la factura adjunta: "
                    "se ignoró para no contar el mismo dinero como ingreso y como gasto.",
                )
            )
            elegido = None

    if elegido is None:
        return {"gasto": None, "origen": None, "alertas": alertas}

    origen = "coincidencia" if coincidencia is not None else "determinista"
    logger.info(
        "Gasto declarado resuelto origen=%s valor=%s texto='%s' montos_detectados=%s",
        origen,
        elegido.valor,
        elegido.texto,
        [float(monto.valor) for monto in montos],
    )
    alertas.append(
        AlertaTributaria(
            codigo="GASTO_DECLARADO_NO_VERIFICADO",
            severidad="baja",
            campo="base_deducible",
            mensaje=f"El ahorro se calculó sobre un gasto de {elegido.valor:.0f} que declaraste "
            f"('{elegido.texto}'), no sobre la base de la factura adjunta: consérvalo soportado con "
            "factura electrónica de venta a tu nombre (Art. 771-2 ET).",
        )
    )
    return {"gasto": float(elegido.valor), "origen": origen, "alertas": alertas}


# --------------------------------------------------------------------------- #
# Consultas escritas con cifras: ingreso y gasto declarados en el mensaje
# --------------------------------------------------------------------------- #
# Señales lingüísticas que permiten clasificar una cifra escrita como ingreso o gasto sin
# ayuda del LLM (respaldo determinista y red de seguridad frente a cifras inventadas).
SENALES_INGRESO: tuple[str, ...] = (
    "factur",
    "cobr",
    "recib",
    "ingres",
    "me pag",
    "pagaron",
    "honorario",
    "vend",
    "contrat",
    "cotic",
)
SENALES_GASTO: tuple[str, ...] = ("gast", "compr", "pagu", "adquir", "invert", "arrend", "alquil")
VENTANA_CONTEXTO = 90  # caracteres previos a la cifra que se inspeccionan


def _senal_monto(mensaje: str, monto: MontoDeclarado, ventana: int = VENTANA_CONTEXTO) -> str | None:
    """Clasifica una cifra escrita como ``"ingreso"`` o ``"gasto"`` según la señal más cercana.

    Sólo se mira el texto que precede a la cifra: la frase que la introduce manda
    ("facturé **8 millones**" frente a "compré equipos por **2 millones**"). Ante un empate
    gana la lectura de ingreso, que es la conservadora (nunca inventa un gasto deducible).
    """
    inicio = max(0, monto.posicion - ventana)
    prefijo = normalizar_texto(mensaje[inicio : monto.posicion])
    mejor: tuple[int, str] | None = None
    for claves, tipo in ((SENALES_INGRESO, "ingreso"), (SENALES_GASTO, "gasto")):
        for clave in claves:
            posicion = prefijo.rfind(clave)
            if posicion != -1 and (mejor is None or posicion > mejor[0]):
                mejor = (posicion, tipo)
    return mejor[1] if mejor else None


def _cifra_propuesta(intencion: dict[str, Any], *claves: str) -> Any:
    """Primera cifra no nula que la IA propuso, tolerando nombres alternativos del campo."""
    for clave in claves:
        valor = intencion.get(clave)
        if valor is not None:
            return valor
    return None


def _resolver_montos_libres(mensaje: str | None, intencion: dict[str, Any]) -> dict[str, Any]:
    """Resuelve ingreso y gasto de una consulta escrita, con el mismo triple control.

    1. El extractor **determinista** (``montos.py``) lista las cifras que el usuario escribió.
    2. La IA sólo puede *señalar* cuáles de ellas son el ingreso y el gasto; si propone una cifra
       que no está en esa lista, se descarta y se deja constancia (``MONTO_IA_DESCARTADO``).
    3. Si la IA no señala nada, decide el contexto lingüístico de cada cifra (``_senal_monto``).
       Ante ambigüedad no se inventa un ingreso: la consulta queda informativa, sin cálculo.

    Returns:
        ``{"base", "gasto", "base_origen", "gasto_origen", "base_texto", "gasto_texto", "alertas"}``.
        ``base`` es ``None`` cuando no hay un ingreso cierto (y entonces no se calcula nada, aunque
        el gasto reconocido sí se devuelve para poder pedirle al usuario la base que falta).
    """
    montos = extraer_montos_declarados(mensaje)
    alertas: list[AlertaTributaria] = []
    vacio: dict[str, Any] = {
        "base": None,
        "gasto": None,
        "base_origen": None,
        "gasto_origen": None,
        "base_texto": None,
        "gasto_texto": None,
        "alertas": alertas,
    }

    def senalar(propuesto: Any, campo: str, etiqueta: str) -> MontoDeclarado | None:
        """Corrobora una cifra propuesta por la IA contra lo que el usuario escribió."""
        if propuesto is None:
            return None
        tolerancia = max(abs(float(propuesto)) * 0.01, 1.0)
        coincidencia = next(
            (monto for monto in montos if abs(float(monto.valor) - float(propuesto)) <= tolerancia), None
        )
        if coincidencia is None:
            alertas.append(
                AlertaTributaria(
                    codigo="MONTO_IA_DESCARTADO",
                    severidad="baja",
                    campo=campo,
                    mensaje=f"La IA propuso un {etiqueta} de {float(propuesto):.0f} que no aparece en tu "
                    "mensaje: se descartó y sólo se usan las cifras que declaraste explícitamente.",
                )
            )
        return coincidencia

    # Las cifras que la IA propone se corroboran siempre, incluso si el usuario no escribió
    # ninguna: así queda constancia (``MONTO_IA_DESCARTADO``) de cualquier cifra inventada.
    propuesta_base = _cifra_propuesta(intencion, "base_gravable", "monto_ingreso")
    propuesta_gasto = _cifra_propuesta(intencion, "monto_gasto_declarado", "monto_gasto")
    coincidencia_base = senalar(propuesta_base, "base_gravable", "ingreso")
    coincidencia_gasto = senalar(propuesta_gasto, "monto_gasto", "gasto")

    if not montos:
        logger.info("Consulta escrita sin cifras declaradas: no hay nada que calcular.")
        return vacio

    # Ingreso: la cifra señalada por la IA o, en su defecto, la que el contexto presenta como ingreso.
    elegido_base = coincidencia_base
    if elegido_base is None:
        candidatos = [monto for monto in montos if _senal_monto(mensaje or "", monto) == "ingreso"]
        elegido_base = candidatos[0] if len(candidatos) == 1 else None
    base = float(elegido_base.valor) if elegido_base is not None else None
    base_origen = (
        ("coincidencia" if coincidencia_base is not None else "determinista") if base is not None else None
    )

    # Gasto: la cifra señalada por la IA o la que el contexto presenta como gasto.
    elegido_gasto = coincidencia_gasto
    if elegido_gasto is None:
        candidatos = [
            monto
            for monto in montos
            if _senal_monto(mensaje or "", monto) == "gasto"
            and (base is None or abs(float(monto.valor) - base) > 1.0)
        ]
        elegido_gasto = candidatos[0] if len(candidatos) == 1 else None
    gasto = float(elegido_gasto.valor) if elegido_gasto is not None else None
    gasto_origen = (
        ("coincidencia" if coincidencia_gasto is not None else "determinista")
        if gasto is not None
        else None
    )

    # Coherencia: el ingreso y el gasto no pueden ser la misma cifra (duplicaría el ahorro).
    if base is not None and gasto is not None and abs(base - gasto) <= 1.0:
        alertas.append(
            AlertaTributaria(
                codigo="MONTO_AMBIGUO",
                severidad="media",
                campo="monto_gasto",
                mensaje="Tu mensaje apunta a la misma cifra como ingreso y como gasto: se ignoró el "
                "gasto para no duplicar el ahorro por deducción.",
            )
        )
        elegido_gasto, gasto, gasto_origen = None, None, None

    if base is None:
        # Sin ingreso no hay retención que liquidar, pero el gasto reconocido se expone para poder
        # pedirle al usuario el dato que falta (y no para calcular con una base inventada).
        logger.info(
            "Consulta escrita sin ingreso inequívoco: gasto detectado=%s montos=%s",
            gasto,
            [float(monto.valor) for monto in montos],
        )
        return {
            **vacio,
            "gasto": gasto,
            "gasto_origen": gasto_origen,
            "gasto_texto": elegido_gasto.texto if elegido_gasto is not None else None,
        }

    if gasto is not None:
        alertas.append(
            AlertaTributaria(
                codigo="GASTO_DECLARADO_NO_VERIFICADO",
                severidad="baja",
                campo="base_deducible",
                mensaje=f"El ahorro se calculó sobre el gasto de "
                f"{_formato_moneda(gasto, _moneda_configurada())} que declaraste "
                f"('{elegido_gasto.texto}'), no sobre la base de una factura adjunta: consérvalo "
                "soportado con factura electrónica de venta a tu nombre (Art. 771-2 ET).",
            )
        )

    logger.info(
        "Consulta escrita resuelta base=%s (origen=%s) gasto=%s (origen=%s) montos_detectados=%s",
        base,
        base_origen,
        gasto,
        gasto_origen,
        [float(monto.valor) for monto in montos],
    )
    return {
        "base": base,
        "gasto": gasto,
        "base_origen": base_origen,
        "gasto_origen": gasto_origen,
        "base_texto": elegido_base.texto if elegido_base is not None else None,
        "gasto_texto": elegido_gasto.texto if elegido_gasto is not None else None,
        "alertas": alertas,
    }


# --------------------------------------------------------------------------- #
# Explicaciones por cifra («¿por qué este número?»)
# --------------------------------------------------------------------------- #
TEXTOS_ARTICULOS: dict[str, str] = {
    "Art. 107 ET": "Deducción de gastos con relación de causalidad, necesidad y proporcionalidad "
    "con la actividad productora de renta.",
    "Art. 241 ET": "Tarifa marginal del impuesto sobre la renta para personas naturales.",
    "Art. 383 ET": "Retención en la fuente por servicios técnicos, prediales o mixtos.",
    "Art. 392 ET": "Retención en la fuente por honorarios y servicios profesionales.",
    "Art. 468 ET": "Tarifa general del IVA.",
    "Art. 481 ET": "Exención de IVA en la exportación de servicios (lit. c).",
    "Art. 485 ET": "IVA descontable en la adquisición de bienes y servicios.",
    "Art. 616-1 ET": "Factura electrónica de venta como soporte de la operación.",
    "Art. 771-2 ET": "Soportes que acreditan las deducciones.",
}


def _articulos(*referencias: str) -> list[ArticuloExplicacion]:
    return [
        ArticuloExplicacion(ref=referencia, texto=TEXTOS_ARTICULOS.get(referencia, ""))
        for referencia in referencias
    ]


def _formula_detalle(calculo: dict[str, Any], patron: str) -> str:
    """Busca en ``detalle_calculo`` la fórmula del concepto que coincide con ``patron``."""
    for paso in calculo.get("detalle_calculo") or []:
        if re.search(patron, str(paso.get("concepto", "")), re.IGNORECASE):
            return str(paso.get("formula", ""))
    return ""


def _fragmento_explicacion(sustento: Any) -> FragmentoRAGExplicacion | None:
    if sustento is None or not getattr(sustento, "fragmento", None):
        return None
    return FragmentoRAGExplicacion(
        titulo=getattr(sustento, "titulo", None),
        fuente=getattr(sustento, "fuente", None),
        puntaje=getattr(sustento, "puntaje", None),
        texto=str(sustento.fragmento),
    )


def _construir_explicaciones(
    calculo: dict[str, Any],
    factura: FacturaParseada | None = None,
    sustento: Any = None,
    exportacion: bool = False,
) -> dict[str, ExplicacionCifra]:
    """Arma la ficha de cada cifra: fórmula del motor, artículos ET y fragmento RAG.

    Las fórmulas salen de ``detalle_calculo`` (misma cadena que ve el usuario); los
    artículos justifican esa cifra concreta y el fragmento es el chunk recuperado.
    """
    moneda = calculo.get("moneda") or _moneda_configurada()
    base = float(getattr(factura, "base_gravable", calculo.get("base_gravable", 0.0)) or 0.0)
    iva = float(getattr(factura, "iva_monto", 0.0) or 0.0)
    total = float(getattr(factura, "total", base + iva) or (base + iva))
    es_gasto = calculo.get("rol") == ROL_GASTO
    tasa_iva = (iva / base * 100.0) if base > 0 and iva > 0 else 0.0
    fragmento = _fragmento_explicacion(sustento)

    if factura is not None:
        formula_base = f"Valor antes de IVA del comprobante: {_formato_moneda(base, moneda)}"
    else:
        formula_base = f"Cifra declarada en el mensaje: {_formato_moneda(base, moneda)}"

    if exportacion:
        formula_iva = "Exportación de servicios: IVA exento (0%) — Art. 481 ET lit. c"
    elif iva > 0:
        formula_iva = (
            f"{_formato_moneda(base, moneda)} × {tasa_iva:.0f}% = {_formato_moneda(iva, moneda)}"
        )
    else:
        formula_iva = "El comprobante no reporta IVA."

    if exportacion:
        articulos_retencion = _articulos("Art. 481 ET")
    elif es_gasto:
        articulos_retencion = _articulos("Art. 107 ET")
    elif calculo.get("categoria_concepto") == CATEGORIA_HONORARIOS:
        articulos_retencion = _articulos("Art. 392 ET")
    else:
        articulos_retencion = _articulos("Art. 383 ET")

    formula_deducible = (
        f"Gasto deducible: {_formato_moneda(calculo.get('base_deducible', 0.0), moneda)}"
        if calculo.get("base_deducible")
        else "No hay gasto deducible: no se reconoce ahorro de renta."
    )

    return {
        "base": ExplicacionCifra(formula=formula_base, articulos=_articulos("Art. 616-1 ET")),
        "iva": ExplicacionCifra(
            formula=formula_iva,
            articulos=(
                _articulos("Art. 481 ET")
                if exportacion
                else _articulos("Art. 468 ET", "Art. 485 ET")
            ),
            fragmento_rag=fragmento if exportacion else None,
        ),
        "total": ExplicacionCifra(
            formula=(
                f"{_formato_moneda(base, moneda)} + {_formato_moneda(iva, moneda)} (IVA) = "
                f"{_formato_moneda(total, moneda)}"
            ),
            articulos=_articulos("Art. 616-1 ET"),
        ),
        "retencion": ExplicacionCifra(
            formula=_formula_detalle(calculo, r"retenci") or "No aplica retención en la fuente.",
            articulos=articulos_retencion,
            fragmento_rag=fragmento,
        ),
        "deducible": ExplicacionCifra(
            formula=formula_deducible,
            articulos=_articulos("Art. 107 ET", "Art. 771-2 ET"),
            fragmento_rag=fragmento,
        ),
        "ahorro": ExplicacionCifra(
            formula=_formula_detalle(calculo, r"ahorro")
            or "Ahorro: gasto deducible × tarifa marginal (35%).",
            articulos=_articulos("Art. 107 ET", "Art. 241 ET"),
            fragmento_rag=fragmento,
        ),
        "neto": ExplicacionCifra(
            formula=_formula_detalle(calculo, r"neto|pagado")
            or "Neto: base − retención en la fuente.",
            articulos=articulos_retencion,
            fragmento_rag=fragmento,
        ),
    }



def _analizar_comprobante(
    xml: str,
    mensaje: str | None,
    exportacion: bool = False,
    rol: str = ROL_INGRESO,
    trazador: Trazador | None = None,
) -> RespuestaConsulta:
    factura = parsear_factura(xml)
    if trazador is not None:
        trazador.traza(
            "parseo",
            "UBL" if factura.formato == "UBL_DIAN" else "OK",
            f"{factura.formato} · {factura.tipo_comprobante or 'comprobante'} · "
            f"base {_formato_moneda(factura.base_gravable, factura.moneda or _moneda_configurada())}",
        )
        for advertencia in factura.advertencias:
            trazador.traza("parseo", "UBL", f"Reparación tolerante: {advertencia[:140]}")
    aviso_negativo: str | None = None
    if factura.base_gravable < 0:
        aviso_negativo = (
            "El comprobante tiene base negativa (nota crédito): se calculó sobre el valor absoluto."
        )
        logger.warning("Base negativa detectada: %s", factura.base_gravable)
        # El signo se normaliza en los tres montos: si sólo se invierte la base, el cuadre
        # base + IVA = total reporta una diferencia falsa.
        factura = FacturaParseada(
            **{
                **factura.__dict__,
                "base_gravable": abs(factura.base_gravable),
                "iva_monto": abs(factura.iva_monto),
                "total": abs(factura.total),
            }
        )

    # Riesgo determinista del concepto: no depende del LLM. Un spa, un viaje o un bien
    # personal se clasifican como riesgo alto antes de cualquier llamada semántica.
    riesgo_comprobante = evaluar_riesgo_fiscal(factura.concepto)
    if trazador is not None and riesgo_comprobante.no_deducible:
        trazador.traza(
            "clasificacion",
            "TAX",
            f"Riesgo fiscal {riesgo_comprobante.nivel}: {riesgo_comprobante.descripcion}",
        )

    # A) RAG legal -> B) cerebro semántico (el LLM sólo extrae intención, nunca calcula)
    consulta_semantica = _componer_consulta(mensaje, factura, exportacion)
    if riesgo_comprobante.no_deducible:
        # Refuerza la recuperación para que el RAG cite causalidad y sanción por inexactitud.
        consulta_semantica = (
            f"{consulta_semantica} gasto personal recreacion entretenimiento no deducible "
            "relacion de causalidad sancion por inexactitud rechazo de costos"
        )
    sustento = buscar_sustento_legal_detallado(consulta_semantica)
    if trazador is not None:
        trazador.traza(
            "rag",
            "RAG",
            f"RAG: {sustento.titulo or 'criterio general'} (puntaje {sustento.puntaje:.2f})",
        )
    intencion = analizar_intencion(consulta_semantica, sustento.fragmento)
    tipo_concepto = intencion["tipo_concepto"]
    if trazador is not None:
        trazador.traza(
            "interpretacion",
            "LLM" if intencion["origen"] == "llm" else "NLP",
            f"{intencion.get('proveedor') or 'local'} · "
            f"{intencion.get('modelo') or 'analizador determinista'} · {intencion['origen']}",
        )

    # C) Montos declarados: se resuelven determinísticamente y se contrastan con la IA,
    #    de modo que ninguna cifra inventada llegue al motor. Cuando el comprobante es una
    #    compra (rol gasto) no hay gasto adicional que resolver: las cifras del mensaje ya
    #    están dentro del propio recibo.
    if rol == ROL_GASTO:
        resolucion = {"gasto": None, "origen": None, "alertas": []}
    else:
        resolucion = _resolver_gasto_declarado(mensaje, factura, intencion)
    gasto_declarado = resolucion["gasto"]

    # D) Verificación estructural e inyección de la semántica en el motor determinista.
    if rol == ROL_GASTO:
        # El comprobante ES el gasto (p. ej. el recibo escaneado de un monitor): el usuario es
        # el comprador. No hay retención que practicar sobre su propia compra y las cifras que
        # mencione el mensaje son las del propio recibo, no un gasto adicional que declarar.
        gasto_declarado = None
        sustenta_comprobante, motivo_estructura = comprobante_sustenta_gasto(factura)
        es_deducible = bool(intencion["es_deducible"]) and sustenta_comprobante
        motivo_deducibilidad = (
            f"{motivo_estructura} (verificación del comprobante de compra)"
            if not sustenta_comprobante
            else f"{intencion['explicacion_legal']} El comprobante acredita la compra: su efecto "
            "fiscal es la deducción de renta (Art. 107 ET) y el IVA descontable (Art. 485 ET)."
        )
        rol_factura = ROL_GASTO
    elif gasto_declarado is None:
        # El comprobante es el INGRESO del usuario (rol ingreso por defecto) y no declaró un
        # gasto aparte: no hay nada que deducir. Deducir la propia factura de ingreso duplicaría
        # el ahorro y sería un error fiscal, así que el ahorro queda en cero.
        sustenta_comprobante = True
        motivo_estructura = "No hay gasto deducible asociado al comprobante."
        es_deducible = False
        motivo_deducibilidad = (
            "No declaraste un gasto deducible: la factura adjunta es tu ingreso y sólo se "
            "liquida la retención en la fuente. Para estimar el ahorro de renta dime cuánto "
            "gastaste (p. ej. 'facturé 8 millones y compré equipos por 2 millones')."
        )
        rol_factura = ROL_INGRESO
    else:
        # La factura adjunta es el ingreso; el gasto es lo que el usuario declaró aparte.
        # La verificación estructural del comprobante no aplica al gasto declarado (no viene en el XML),
        # así que se deja constancia con la alerta GASTO_DECLARADO_NO_VERIFICADO.
        sustenta_comprobante = True
        es_deducible = bool(intencion["es_deducible"])
        motivo_deducibilidad = (
            f"{intencion['explicacion_legal']} El ahorro se calculó sobre el gasto que declaraste, "
            "no sobre la base de la factura adjunta."
        )
        rol_factura = "ingreso"

    # El comprobante es una compra (rol gasto) con un concepto personal o de entretenimiento:
    # la ley no admite la deducción aunque exista factura electrónica válida (Art. 107 ET).
    if rol == ROL_GASTO and riesgo_comprobante.no_deducible:
        es_deducible = False
        motivo_deducibilidad = (
            f"El concepto corresponde a {riesgo_comprobante.descripcion} y no tiene relación de "
            "causalidad con la actividad productora de renta (Art. 107 ET): no es deducible. "
            "La DIAN puede rechazar el costo y aplicar sanción por inexactitud (Arts. 647 y 648 ET)."
        )

    calculo = calcular_impuesto_freelance(
        factura.base_gravable,
        es_deducible,
        tipo_concepto,
        moneda=factura.moneda,
        gasto_deducible=gasto_declarado,
        exportacion=exportacion,
        rol=rol,
    )
    if trazador is not None:
        trazador.traza(
            "clasificacion",
            "TAX",
            f"Concepto: {calculo['categoria_concepto']} · retención {calculo['tasa_retencion']:.0f}%",
        )
        trazador.traza(
            "motor",
            "TAX",
            f"tax_engine.py: retención {_formato_moneda(calculo['retencion_fuente'], calculo['moneda'])} · "
            f"ahorro {_formato_moneda(calculo['ahorro_por_deduccion'], calculo['moneda'])} · "
            f"neto {_formato_moneda(calculo['costo_neto'], calculo['moneda'])}",
        )

    # El motor determinista calcula; el reporte legal del riesgo se agrega sin alterar la
    # aritmética (el ahorro ya quedó en cero cuando la deducción se rechazó).
    if riesgo_comprobante.no_deducible:
        for referencia in riesgo_comprobante.referencias_legales:
            if referencia not in calculo["referencias_legales"]:
                calculo["referencias_legales"].append(referencia)
        calculo["advertencias"].append(
            "Riesgo alto: el concepto carece de relación de causalidad (Art. 107 ET); "
            "no se reconoce deducción ni IVA descontable."
        )

    validaciones, alertas = _auditar_factura(factura)
    alertas.extend(_alertas_riesgo(riesgo_comprobante))
    if aviso_negativo:
        alertas.append(
            AlertaTributaria(codigo="BASE_NEGATIVA", severidad="media", campo="base_gravable", mensaje=aviso_negativo)
        )
    for advertencia in calculo["advertencias"]:
        alertas.append(AlertaTributaria(codigo="CALCULO_ADVERTENCIA", severidad="baja", mensaje=advertencia))

    if not sustenta_comprobante and bool(intencion["es_deducible"]):
        alertas.append(
            AlertaTributaria(
                codigo="DEDUCIBILIDAD_SOBRESCRITA",
                severidad="media",
                campo="es_deducible",
                mensaje=f"El análisis semántico consideró el gasto deducible, pero la verificación del "
                f"comprobante lo descartó: {motivo_estructura}",
            )
        )
    for advertencia in intencion.get("advertencias", []):
        alertas.append(
            AlertaTributaria(codigo="ANALISIS_SEMANTICO", severidad="baja", mensaje=advertencia)
        )
    alertas.extend(resolucion["alertas"])

    explicacion_legal = intencion["explicacion_legal"]
    if riesgo_comprobante.no_deducible:
        explicacion_legal = f"{explicacion_legal} {riesgo_comprobante.mensaje}".strip()

    puntaje, estado = _calificar(alertas)
    resumen = [
        f"Formato detectado: {factura.formato}"
        + (f" · {factura.version}" if factura.version else "")
        + (f" · {factura.tipo_comprobante}" if factura.tipo_comprobante else ""),
        f"Rol del comprobante adjunto: {rol_factura}",
        "Régimen tributario: "
        + ("exportación de servicios (Art. 481 ET lit. c — IVA exento, sin retención)" if exportacion else "local"),
        f"Emisor: {factura.emisor_razon_social or 'n/d'} — NIT {factura.emisor_nit or 'n/d'}",
        f"Concepto analizado: {tipo_concepto} ({calculo['categoria_descripcion']})",
        f"Análisis semántico: {intencion['origen']}"
        + (f" · {intencion['proveedor']}" if intencion.get("proveedor") else "")
        + (f" · {intencion['modelo']}" if intencion.get("modelo") else ""),
        f"Base: {_formato_moneda(factura.base_gravable, calculo['moneda'])} | "
        f"IVA: {_formato_moneda(factura.iva_monto, calculo['moneda'])} | "
        f"Total: {_formato_moneda(factura.total, calculo['moneda'])}",
        f"Retención {calculo['tasa_retencion']:.0f}%: {_formato_moneda(calculo['retencion_fuente'], calculo['moneda'])}",
        f"Ahorro por deducción: {_formato_moneda(calculo['ahorro_por_deduccion'], calculo['moneda'])}",
        f"Sustento legal: {sustento.titulo or 'criterio general de deducibilidad'} ({sustento.fuente})",
    ]
    if gasto_declarado is not None:
        resumen.append(
            f"Gasto declarado por el usuario: {_formato_moneda(gasto_declarado, calculo['moneda'])} "
            f"(origen del monto: {resolucion['origen']})"
        )
    if rol_factura == ROL_GASTO:
        resumen.append(
            f"IVA del comprobante de compra: {_formato_moneda(factura.iva_monto, calculo['moneda'])} "
            "(descontable si eres responsable de IVA — Art. 485 ET)"
        )
    if riesgo_comprobante.no_deducible:
        resumen.append(
            f"Radar DIAN: RIESGO ALTO — {riesgo_comprobante.descripcion}. El gasto carece de relación "
            "de causalidad (Art. 107 ET); la DIAN puede rechazar el costo y aplicar sanción por "
            "inexactitud (Arts. 647 y 648 ET)."
        )
        resumen.extend(f"Riesgo: {motivo}" for motivo in riesgo_comprobante.motivos[:2])
        resumen.append("Referencias: " + " | ".join(riesgo_comprobante.referencias_legales))

    logger.info(
        "Análisis completado estado=%s puntaje=%d alertas=%d origen_semantico=%s rag=%s",
        estado,
        puntaje,
        len(alertas),
        intencion["origen"],
        sustento.titulo,
    )
    if trazador is not None:
        trazador.traza(
            "calculo",
            "NET",
            f"Estado {estado} · puntaje {puntaje}/100 · {len(alertas)} alerta(s)",
        )

    return RespuestaConsulta(
        status="ok",
        mensaje=_mensaje_explicativo(
            factura,
            calculo,
            motivo_deducibilidad,
            alertas,
            sustento=sustento.titulo,
            riesgo=riesgo_comprobante,
        )
        + (f" {riesgo_comprobante.mensaje}" if riesgo_comprobante.no_deducible else ""),
        tipo_consulta="comprobante",
        estado=estado,
        puntaje=puntaje,
        factura=DatosFactura(
            formato=factura.formato,
            tipo_comprobante=factura.tipo_comprobante,
            version=factura.version,
            numero=factura.numero,
            fecha_emision=factura.fecha_emision,
            cufe=factura.cufe,
            emisor_nit=factura.emisor_nit,
            emisor_razon_social=factura.emisor_razon_social,
            concepto=factura.concepto,
            base_gravable=factura.base_gravable,
            iva_monto=factura.iva_monto,
            total=factura.total,
            moneda=factura.moneda,
            advertencias=list(factura.advertencias),
        ),
        calculo=CalculoImpuesto(**{**calculo, "tipo_concepto": tipo_concepto}),
        sustento_legal=SustentoLegal(
            fuente=sustento.fuente,
            titulo=sustento.titulo,
            fragmento=sustento.fragmento,
            puntaje=sustento.puntaje,
            coincide=sustento.coincide,
        ),
        analisis_semantico=AnalisisSemantico(
            es_deducible=calculo["es_deducible"],
            tipo_concepto=tipo_concepto,
            explicacion_legal=explicacion_legal,
            monto_gasto_declarado=gasto_declarado,
            origen_gasto=resolucion["origen"],
            origen=intencion["origen"],
            proveedor=intencion.get("proveedor"),
            modelo=intencion.get("modelo"),
            advertencias=list(intencion.get("advertencias", [])),
        ),
        riesgo_fiscal=_riesgo_modelo(riesgo_comprobante),
        explicacion_legal=explicacion_legal,
        explicaciones=_construir_explicaciones(calculo, factura, sustento, exportacion),
        validaciones=validaciones,
        alertas=alertas,
        resumen=resumen,
    )


# --------------------------------------------------------------------------- #
# Consultas en lenguaje natural (sin XML)
# --------------------------------------------------------------------------- #
REGLAS_CONSULTA_LIBRE: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("exportacion", "exporto", "exterior", "exento", "trm", "divisas", "nomada", "nómada"),
        "Si facturas al exterior operas en el régimen de exportación de servicios: el servicio se "
        "factura exento de IVA (Art. 481 ET lit. c) y el pagador domiciliado en el exterior no "
        "practica retención en la fuente colombiana, así que el neto equivale a la base imponible. "
        "Requisitos: inscripción como exportador de servicios en el RUT, contrato u orden de compra "
        "y certificación de uso exclusivo en el exterior (DUR 1080, art. 2.10.2.6.12).",
    ),
    (
        ("honorario", "profesional", "consultoria", "asesoria", "contador", "abogado"),
        "Los honorarios y servicios profesionales se sujetan a una retención en la fuente del 10% "
        "sobre la base imponible. Adjunta el XML de la factura y calculo el valor exacto, el ahorro "
        "por deducción y el flujo neto que recibirías.",
    ),
    (
        ("tecnico", "predial", "mixto", "mantenimiento", "software", "suministro"),
        "Los servicios técnicos, prediales o mixtos se sujetan a una retención en la fuente del 11%. "
        "Sube la factura XML y te entrego el desglose exacto del cálculo.",
    ),
    (
        ("retencion", "rete"),
        "La retención en la fuente se aplica sobre la base imponible (sin IVA): 10% para honorarios y "
        "servicios profesionales, 11% para servicios técnicos, prediales o mixtos. Adjunta el XML de la "
        "factura para calcular el monto exacto y el ahorro por deducción.",
    ),
    (
        ("iva",),
        "El IVA no forma parte de la base de la retención en la fuente, pero sí es impuesto descontable. "
        "Adjunta la factura XML: valido el IVA declarado, el CUFE y el NIT del emisor.",
    ),
    (
        ("deduc", "deduccion", "deducciones"),
        "Un gasto es deducible si tiene relación de causalidad con tu actividad y está respaldado con "
        "factura electrónica de venta a tu nombre (Art. 107 ET). El ahorro estimado es gasto deducible × "
        "tasa marginal (35% por defecto, configurable). Sube el XML y lo calculo.",
    ),
    (
        ("nit", "identificacion", "cufe"),
        "Valido el NIT del emisor con el dígito de verificación de la DIAN (módulo 11) y la estructura "
        "del CUFE (96 caracteres). Adjunta el XML de la factura electrónica y lo verifico.",
    ),
)

MENSAJE_AYUDA = (
    "Soy tu agente tributario para freelances en Colombia. Puedo: (1) leer facturas electrónicas de "
    "venta de la DIAN (UBL 2.1) o XML genérico; (2) calcular la retención en la fuente en COP "
    "(10% honorarios, 11% servicios técnicos); (3) estimar el ahorro por deducción de renta. Adjunta tu "
    "factura XML, dicta una nota de voz o pregúntame por retenciones, IVA, NIT/CUFE o gastos deducibles."
)


def _mensaje_calculo_libre(
    calculo: dict[str, Any],
    montos: dict[str, Any],
    exportacion: bool,
    riesgo: ResultadoRiesgo | None = None,
) -> str:
    """Explica en lenguaje natural el cálculo hecho sobre las cifras que el usuario escribió."""
    moneda = calculo["moneda"]
    partes = [
        f"Tomé las cifras de tu mensaje y las pasé por el motor determinista "
        f"(concepto: {calculo['tipo_concepto']}; {calculo['categoria_descripcion']}).",
        f"Ingreso declarado: {_formato_moneda(calculo['base_gravable'], moneda)} "
        f"(origen del monto: {montos['base_origen']}).",
    ]
    if montos["gasto"] is not None:
        partes.append(
            f"Gasto declarado: {_formato_moneda(montos['gasto'], moneda)} "
            f"(origen del monto: {montos['gasto_origen']})."
        )
    if exportacion:
        partes.append(
            "Régimen de exportación de servicios: el ingreso se factura exento de IVA (Art. 481 ET "
            "lit. c) y el pagador domiciliado en el exterior no practica retención, así que el neto "
            "equivale a la base imponible."
        )
    else:
        partes.append(
            f"Retención en la fuente ({calculo['tasa_retencion']:.0f}%): "
            f"{_formato_moneda(calculo['retencion_fuente'], moneda)}."
        )
        partes.append(f"Neto estimado a recibir: {_formato_moneda(calculo['costo_neto'], moneda)}.")
    partes.append(
        f"Ahorro por deducción de renta ({calculo['tasa_marginal_renta']:.0f}% marginal): "
        f"{_formato_moneda(calculo['ahorro_por_deduccion'], moneda)}."
    )
    if not calculo["es_deducible"]:
        if calculo.get("origen_gasto") == "sin_gasto":
            partes.append(
                "No declaraste un gasto deducible, así que el ahorro por deducción queda en cero: "
                "una factura de ingreso no se deduce a sí misma."
            )
        else:
            partes.append("El gasto no se consideró deducible, así que el ahorro queda en cero.")
    if riesgo is not None and riesgo.no_deducible:
        partes.append(riesgo.mensaje or "")
    partes.append(
        "Adjunta la factura electrónica (XML) si quieres que además valide NIT, CUFE e IVA del "
        "comprobante."
    )
    return " ".join(parte for parte in partes if parte)


def _respuesta_informativa(
    mensaje: str,
    exportacion: bool = False,
    trazador: Trazador | None = None,
) -> RespuestaConsulta:
    """Responde consultas sin comprobante (texto o audio transcrito).

    Sigue el mismo espíritu que el flujo del comprobante: primero el RAG recupera el sustento,
    luego el cerebro IA (Gemini -> OpenRouter -> local) clasifica la consulta. Si el mensaje declara
    cifras, se resuelven determinísticamente y se inyectan en ``calcular_impuesto_freelance``,
    de modo que la consulta escrita devuelva el mismo desglose exacto que una factura adjunta.
    Sin cifras verificables, ``calculo`` queda vacío y la respuesta es informativa.
    """
    normalizado = normalizar_texto(mensaje)
    consulta = mensaje if not exportacion else f"{mensaje} exportacion de servicios al exterior exento de IVA"
    sustento = buscar_sustento_legal_detallado(consulta)
    if trazador is not None:
        trazador.traza(
            "rag",
            "RAG",
            f"RAG: {sustento.titulo or 'criterio general'} (puntaje {sustento.puntaje:.2f})",
        )

    intencion: dict[str, Any] | None = None
    try:
        intencion = analizar_intencion(consulta, sustento.fragmento)
    except ErrorIntegracionIA as exc:
        logger.warning("Consulta libre sin análisis semántico (%s).", exc.detalle)
    if trazador is not None and intencion is not None:
        trazador.traza(
            "interpretacion",
            "LLM" if intencion["origen"] == "llm" else "NLP",
            f"{intencion.get('proveedor') or 'local'} · "
            f"{intencion.get('modelo') or 'analizador determinista'} · {intencion['origen']}",
        )

    # C) Cifras escritas: ``montos.py`` las lista, la IA sólo puede señalarlas y, si no señala
    #    nada, decide el contexto lingüístico. Ninguna cifra inventada llega al motor.
    montos = _resolver_montos_libres(mensaje, intencion or {})
    # Un gasto declarado con concepto personal/entretenimiento se clasifica con la misma
    # regla determinista que una factura: no depende del LLM ni del texto que escriba.
    riesgo_texto = (
        evaluar_riesgo_fiscal(mensaje) if montos["gasto"] is not None else ResultadoRiesgo()
    )
    calculo: dict[str, Any] | None = None
    alertas: list[AlertaTributaria] = list(montos["alertas"])
    alertas.extend(_alertas_riesgo(riesgo_texto))
    if intencion is not None and montos["base"] is not None:
        # La deducción sólo existe si el usuario declaró un gasto: sin gasto, el ahorro es cero y
        # ``es_deducible`` no debe describir un gasto que nadie mencionó.
        es_deducible = (
            bool(intencion["es_deducible"])
            if montos["gasto"] is not None
            else False
        ) and not riesgo_texto.no_deducible
        calculo = calcular_impuesto_freelance(
            base_gravable=montos["base"],
            es_deducible=es_deducible,
            tipo_concepto=intencion["tipo_concepto"],
            gasto_deducible=montos["gasto"],
            exportacion=exportacion,
        )
        if riesgo_texto.no_deducible:
            for referencia in riesgo_texto.referencias_legales:
                if referencia not in calculo["referencias_legales"]:
                    calculo["referencias_legales"].append(referencia)
            calculo["advertencias"].append(
                "Riesgo alto: el gasto carece de relación de causalidad (Art. 107 ET); "
                "no se reconoce deducción."
            )
        for advertencia in calculo["advertencias"]:
            alertas.append(
                AlertaTributaria(codigo="CALCULO_ADVERTENCIA", severidad="baja", mensaje=advertencia)
            )
        if trazador is not None:
            trazador.traza(
                "clasificacion",
                "TAX",
                f"Concepto: {calculo['categoria_concepto']} · retención {calculo['tasa_retencion']:.0f}%",
            )
            trazador.traza(
                "motor",
                "TAX",
                f"tax_engine.py: retención {_formato_moneda(calculo['retencion_fuente'], calculo['moneda'])} · "
                f"ahorro {_formato_moneda(calculo['ahorro_por_deduccion'], calculo['moneda'])} · "
                f"neto {_formato_moneda(calculo['costo_neto'], calculo['moneda'])}",
            )

    # Trazabilidad del gasto: con cálculo se expone el monto ya resuelto y verificado; sin
    # cálculo no hay ahorro que sustentar, pero se deja constancia de lo que la IA entendió.
    propuesta_gasto = _cifra_propuesta(intencion or {}, "monto_gasto_declarado", "monto_gasto")
    if calculo is not None or montos["gasto"] is not None:
        gasto_expuesto: float | None = montos["gasto"]
        origen_gasto_expuesto: str | None = montos["gasto_origen"]
    elif propuesta_gasto is not None:
        gasto_expuesto = float(propuesta_gasto)
        origen_gasto_expuesto = "llm"
    else:
        gasto_expuesto = None
        origen_gasto_expuesto = None

    analisis_semantico: AnalisisSemantico | None = None
    explicacion_legal: str | None = None
    if intencion is not None:
        explicacion_legal = intencion["explicacion_legal"]
        if riesgo_texto.no_deducible:
            explicacion_legal = f"{explicacion_legal} {riesgo_texto.mensaje}".strip()
        # La deducibilidad expuesta debe describir un gasto real: sin gasto declarado no se
        # muestra "deducible" (el motor ya reporta el ahorro en cero).
        es_deducible_expuesto = (
            bool(calculo["es_deducible"])
            if calculo is not None
            else bool(intencion["es_deducible"])
            and montos["gasto"] is not None
            and not riesgo_texto.no_deducible
        )
        analisis_semantico = AnalisisSemantico(
            es_deducible=es_deducible_expuesto,
            tipo_concepto=intencion["tipo_concepto"],
            explicacion_legal=explicacion_legal,
            monto_gasto_declarado=gasto_expuesto,
            base_gravable=montos["base"],
            origen_gasto=origen_gasto_expuesto,
            origen=intencion["origen"],
            proveedor=intencion.get("proveedor"),
            modelo=intencion.get("modelo"),
            advertencias=list(intencion.get("advertencias", [])),
        )

    resumen = [f"Sustento legal recuperado: {sustento.titulo or 'criterio general'}"]
    if exportacion:
        resumen.append(
            "Régimen tributario: exportación de servicios (Art. 481 ET lit. c — IVA exento, sin retención)"
        )
    if intencion is not None:
        proveedor = intencion.get("proveedor") or intencion["origen"]
        resumen.append(
            f"Análisis semántico ({proveedor}): "
            f"{'deducible' if analisis_semantico and analisis_semantico.es_deducible else 'no deducible'} "
            f"— {intencion['tipo_concepto']}"
        )
    if riesgo_texto.no_deducible:
        resumen.append(
            f"Radar DIAN: RIESGO ALTO — {riesgo_texto.descripcion}. El gasto carece de relación "
            "de causalidad (Art. 107 ET); la DIAN puede rechazar el costo y aplicar sanción por "
            "inexactitud (Arts. 647 y 648 ET)."
        )
        resumen.extend(f"Riesgo: {motivo}" for motivo in riesgo_texto.motivos[:2])
        resumen.append("Referencias: " + " | ".join(riesgo_texto.referencias_legales))

    comun: dict[str, Any] = {
        "sustento_legal": SustentoLegal(
            fuente=sustento.fuente,
            titulo=sustento.titulo,
            fragmento=sustento.fragmento,
            puntaje=sustento.puntaje,
            coincide=sustento.coincide,
        ),
        "analisis_semantico": analisis_semantico,
        "riesgo_fiscal": (
            _riesgo_modelo(riesgo_texto) if montos["gasto"] is not None else None
        ),
        "explicacion_legal": explicacion_legal,
        "alertas": alertas,
    }

    if calculo is not None:
        moneda = calculo["moneda"]
        resumen.append(
            f"Cifras tomadas de tu mensaje: ingreso declarado como '{montos['base_texto']}' "
            f"(origen del monto: {montos['base_origen']})"
        )
        if montos["gasto"] is not None:
            resumen.append(
                f"Gasto declarado como '{montos['gasto_texto']}' (origen del monto: {montos['gasto_origen']})"
            )
        resumen.append(
            f"Motor determinista: base {_formato_moneda(calculo['base_gravable'], moneda)} · "
            f"retención {calculo['tasa_retencion']:.0f}% "
            f"{_formato_moneda(calculo['retencion_fuente'], moneda)} · "
            f"neto {_formato_moneda(calculo['costo_neto'], moneda)}"
        )
        resumen.append(f"Ahorro por deducción: {_formato_moneda(calculo['ahorro_por_deduccion'], moneda)}")

        puntaje, estado = _calificar(alertas)
        logger.info(
            "Consulta escrita calculada estado=%s puntaje=%d alertas=%d base=%s gasto=%s",
            estado,
            puntaje,
            len(alertas),
            calculo["base_gravable"],
            montos["gasto"],
        )
        if trazador is not None:
            trazador.traza(
                "calculo",
                "NET",
                f"Estado {estado} · puntaje {puntaje}/100 · {len(alertas)} alerta(s)",
            )
        return RespuestaConsulta(
            status="ok",
            mensaje=_mensaje_calculo_libre(calculo, montos, exportacion, riesgo=riesgo_texto),
            tipo_consulta="calculo_texto",
            estado=estado,
            puntaje=puntaje,
            calculo=CalculoImpuesto(**calculo),
            explicaciones=_construir_explicaciones(calculo, None, sustento, exportacion),
            resumen=resumen,
            **comun,
        )

    resumen.append("Sugerencia: adjunta el XML de la factura para obtener el cálculo exacto.")
    comun["resumen"] = resumen

    for palabras, respuesta in REGLAS_CONSULTA_LIBRE:
        # Coincidencia por inicio de palabra: evita falsos positivos como "mo*nit*or" -> "nit".
        if any(re.search(rf"\b{palabra}", normalizado) for palabra in palabras):
            logger.info("Consulta libre respondida por regla: %s", palabras[0])
            return RespuestaConsulta(
                status="ok",
                mensaje=respuesta,
                tipo_consulta="consulta_libre",
                estado="informativo",
                **comun,
            )

    if montos["gasto"] is not None:
        # El usuario declaró un gasto pero ningún ingreso: sin base imponible no hay retención
        # que liquidar, así que se pide el dato que falta en lugar de inventarlo.
        moneda = _moneda_configurada()
        logger.info("Consulta escrita con gasto pero sin ingreso: se solicita la base.")
        return RespuestaConsulta(
            status="ok",
            mensaje=(
                f"Registré un gasto de {_formato_moneda(montos['gasto'], moneda)} "
                f"('{montos['gasto_texto']}'), pero para liquidar la retención en la fuente y el ahorro "
                "por deducción necesito también cuánto facturaste o cobraste. Dime, por ejemplo: "
                "'facturé 8 millones y gasté 2 millones' (Arts. 107 y 383 ET)."
                + (f" {riesgo_texto.mensaje}" if riesgo_texto.no_deducible else "")
            ),
            tipo_consulta="consulta_libre",
            estado="informativo",
            **comun,
        )

    logger.info("Consulta libre sin regla específica; se devuelve ayuda general.")
    return RespuestaConsulta(
        status="ok",
        mensaje=MENSAJE_AYUDA,
        tipo_consulta="consulta_libre",
        estado="informativo",
        **comun,
    )


# --------------------------------------------------------------------------- #
# Endpoints
# --------------------------------------------------------------------------- #
@app.post(
    "/api/consultar_agente",
    response_model=RespuestaConsulta,
    summary="Analiza una factura XML y calcula retenciones y ahorro fiscal",
)
async def consultar_agente(request: Request) -> RespuestaConsulta:
    identificador = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    logger.info("Consulta %s recibida content_type=%s", identificador, request.headers.get("content-type"))

    loop = asyncio.get_running_loop()
    trazadores: list[Trazador] = []

    def preparar_traza(trace_id: str) -> Trazador:
        trazador = Trazador(trace_id, loop)
        trazadores.append(trazador)
        return trazador

    try:
        mensaje, xml, nombre_archivo, exportacion, rol, trazador = await _extraer_entrada(
            request, preparar_traza
        )
        logger.debug(
            "Consulta %s entrada mensaje=%s xml_bytes=%s archivo=%s exportacion=%s rol=%s traza=%s",
            identificador,
            bool(mensaje),
            len(xml) if xml else 0,
            nombre_archivo,
            exportacion,
            rol,
            bool(trazador),
        )

        if trazador is not None and nombre_archivo and "recibo_escaneado" in nombre_archivo.lower():
            # El escáner del frontend reconstruye el recibo como UBL 2.1 antes de enviarlo.
            trazador.traza(
                "reconstruccion",
                "OCR",
                "Recibo escaneado recibido: reconstruido como factura UBL 2.1.",
            )

        if not xml:
            if not mensaje:
                raise SolicitudInvalidaError("Envía un mensaje o adjunta una factura XML para consultar al agente.")
            if trazador is not None:
                # El pipeline es síncrono y hace llamadas de red: fuera del event loop las
                # trazas se entregan en vivo mientras el motor trabaja.
                respuesta = await asyncio.to_thread(_respuesta_informativa, mensaje, exportacion, trazador)
            else:
                respuesta = _respuesta_informativa(mensaje, exportacion=exportacion)
        else:
            if trazador is not None:
                respuesta = await asyncio.to_thread(
                    _analizar_comprobante, xml, mensaje, exportacion, rol, trazador
                )
            else:
                respuesta = _analizar_comprobante(xml, mensaje, exportacion=exportacion, rol=rol)
    except Exception:
        if trazadores:
            trazadores[0].fin(False)
        raise

    if trazador is not None:
        trazador.fin(True)
    return respuesta


@app.get(
    "/api/trazas/{trace_id}",
    summary="Traza en vivo (SSE) de una consulta",
    response_class=StreamingResponse,
)
async def trazas_sse(trace_id: str) -> StreamingResponse:
    """Reenvía los eventos de una consulta como ``text/event-stream``.

    Si la consulta ya empezó, el buffer interno hace *replay* de lo emitido; los
    eventos nuevos llegan en vivo. El stream termina con ``event: fin``.
    """
    if not PATRON_TRACE_ID.fullmatch(trace_id):
        raise SolicitudInvalidaError(
            "trace_id inválido: usa entre 1 y 64 caracteres alfanuméricos, guion o guion bajo."
        )
    return StreamingResponse(
        BUS.transmitir(trace_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.api_route(
    "/api/calendario",
    methods=["GET", "POST"],
    response_model=dict[str, Any],
    summary="Devuelve los hitos del calendario tributario por NIT y año",
)
async def calendario(
    nit: str,
    anio: int = 2026,
    desde: date | None = None,
    valor: float = 0.0,
    meses: int = 0,
) -> dict[str, Any]:
    """Devuelve las fechas límite del contribuyente y la sanción estimada.

    Args:
        nit: NIT colombiano sin dígito de verificación (``900123456``). Si llega
            como ``900123456-7`` se separa el DV automáticamente.
        anio: Ejercicio fiscal. El calendario cargado es el de 2026.
        desde: Fecha de referencia para el «próximo vencimiento» (ISO). Por
            defecto, hoy.
        valor: Impuesto a cargo sobre el que se estima la sanción.
        meses: Meses o fracción de retardo (0 desactiva la estimación).

    Returns:
        Fechas de renta (dos últimos dígitos del NIT), retención e IVA (último
        dígito), el próximo vencimiento y ``sancion_estimada`` (Arts. 639/641 ET).
    """
    try:
        return construir_calendario(
            nit, anio, desde=desde, valor=valor, meses=meses
        )
    except CalendarioInvalido as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/api/exportar_renta",
    summary="Descarga la Declaración de Renta consolidada de la sesión en Excel",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "Libro .xlsx con el resumen (Formulario 210) y el detalle de movimientos.",
            "content": {MEDIA_TYPE_XLSX: {}},
        }
    },
)
async def exportar_renta(cuerpo: ExportacionRentaRequest) -> StreamingResponse:
    """Genera al vuelo el Excel de la declaración consolidada del historial.

    El archivo se construye **íntegramente en memoria** (``io.BytesIO``): no se
    escribe nada en el disco del servidor ni se persiste el historial, de modo
    que las cifras financieras del usuario no quedan almacenadas. El navegador
    es el único dueño del historial y lo envía en cada descarga.

    Acepta el contrato explícito (``base_ingreso``, ``gasto_deducible``…) o las
    claves crudas de ``datos.calculo`` (``base_gravable``, ``retencion_fuente``…).
    """
    if not cuerpo.movimientos:
        raise SolicitudInvalidaError(
            "El historial está vacío: analiza al menos un comprobante antes de "
            "descargar la Declaración de Renta."
        )

    contenido = construir_excel_renta(
        cuerpo.movimientos,
        contribuyente=cuerpo.contribuyente,
        nit=cuerpo.nit,
        anio_gravable=cuerpo.anio_gravable,
    )
    nombre = f"declaracion_renta_tributum_{date.today():%Y%m%d}.xlsx"
    logger.info(
        "Declaración Excel generada movimientos=%d bytes=%d",
        len(cuerpo.movimientos),
        len(contenido),
    )
    return StreamingResponse(
        iter([contenido]),
        media_type=MEDIA_TYPE_XLSX,
        headers={
            "Content-Disposition": f'attachment; filename="{nombre}"',
            "Content-Length": str(len(contenido)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


LOTE_MAX_BYTES = 10 * 1024 * 1024  # 10 MB para todo el lote
LOTE_MAX_ARCHIVOS = 50


def _nombre_adjunto(entrada: Any, indice: int) -> str:
    nombre = getattr(entrada, "filename", None) or getattr(entrada, "name", None)
    return str(nombre) if nombre else f"factura_{indice}.xml"


async def _archivos_del_lote(request: Request) -> tuple[list[tuple[str, bytes]], str]:
    """Recoge los adjuntos del lote desde multipart (varios XML/ZIP) o cuerpo crudo.

    Returns:
        ``(archivos, rol)`` con cada ``(nombre, bytes)`` en el orden recibido.
    """
    tipo_contenido = (request.headers.get("content-type") or "").lower()
    limite_mb = LOTE_MAX_BYTES // (1024 * 1024)

    if "multipart/form-data" in tipo_contenido or "x-www-form-urlencoded" in tipo_contenido:
        formulario = await request.form()
        rol = _rol_formulario(formulario.get("rol"))
        adjuntos: list[Any] = []
        for campo in ("archivos", "archivo", "files", "xml"):
            adjuntos.extend(formulario.getlist(campo))
        if not adjuntos:
            raise SolicitudInvalidaError(
                "Adjunta al menos un XML o un ZIP en el campo 'archivos'."
            )

        archivos: list[tuple[str, bytes]] = []
        total = 0
        for indice, entrada in enumerate(adjuntos, 1):
            if not hasattr(entrada, "read"):
                texto = _texto_formulario(entrada)
                if not texto:
                    continue
                contenido = texto.encode("utf-8")
                nombre = f"factura_{indice}.xml"
            else:
                contenido = await entrada.read()
                nombre = _nombre_adjunto(entrada, indice)
            total += len(contenido)
            if total > LOTE_MAX_BYTES:
                raise ArchivoDemasiadoGrandeError(
                    f"El lote supera el límite permitido de {limite_mb} MB en total.",
                    contexto={"bytes": total, "limite_bytes": LOTE_MAX_BYTES},
                )
            archivos.append((nombre, contenido))
        return archivos, rol

    contenido = await request.body()
    if not contenido:
        raise SolicitudInvalidaError("El cuerpo de la petición está vacío.")
    if len(contenido) > LOTE_MAX_BYTES:
        raise ArchivoDemasiadoGrandeError(
            f"El lote supera el límite permitido de {limite_mb} MB.",
            contexto={"bytes": len(contenido), "limite_bytes": LOTE_MAX_BYTES},
        )
    rol = _rol_formulario(request.query_params.get("rol"))
    return [("lote", contenido)], rol


def _expandir_lote(
    archivos: list[tuple[str, bytes]],
) -> tuple[list[tuple[str, bytes]], list[dict[str, Any]]]:
    """Descomprime los ZIP del lote y deja sólo las entradas ``.xml``.

    Cada XML se valida contra ``MAX_XML_BYTES`` (2 MB por comprobante). Los archivos
    que no son XML o que están corruptos se devuelven en ``ignorados``.
    """
    from io import BytesIO
    from zipfile import BadZipFile, ZipFile

    expandidos: list[tuple[str, bytes]] = []
    ignorados: list[dict[str, Any]] = []
    expandido_total = 0
    limite_expandido = 20 * 1024 * 1024  # 20 MB descomprimidos por lote

    for nombre, contenido in archivos:
        if contenido[:2] != b"PK":
            expandidos.append((nombre, contenido))
            expandido_total += len(contenido)
            continue
        try:
            with ZipFile(BytesIO(contenido)) as comprimido:
                for entrada in comprimido.infolist():
                    if entrada.is_dir() or not entrada.filename.lower().endswith(".xml"):
                        continue
                    if entrada.file_size > MAX_XML_BYTES:
                        ignorados.append(
                            {
                                "nombre": entrada.filename,
                                "codigo": "archivo_demasiado_grande",
                                "motivo": f"Supera el límite de {MAX_XML_BYTES // (1024 * 1024)} MB.",
                            }
                        )
                        continue
                    # Lectura acotada: no confía en el tamaño declarado en el ZIP.
                    with comprimido.open(entrada) as flujo:
                        datos = flujo.read(MAX_XML_BYTES + 1)
                    if len(datos) > MAX_XML_BYTES:
                        ignorados.append(
                            {
                                "nombre": entrada.filename,
                                "codigo": "archivo_demasiado_grande",
                                "motivo": f"Supera el límite de {MAX_XML_BYTES // (1024 * 1024)} MB.",
                            }
                        )
                        continue
                    expandido_total += len(datos)
                    if expandido_total > limite_expandido:
                        raise SolicitudInvalidaError(
                            "El lote descomprimido supera el límite permitido de "
                            f"{limite_expandido // (1024 * 1024)} MB.",
                            contexto={"bytes": expandido_total, "limite_bytes": limite_expandido},
                        )
                    expandidos.append((entrada.filename, datos))
        except (BadZipFile, OSError) as exc:
            ignorados.append(
                {
                    "nombre": nombre,
                    "codigo": "zip_invalido",
                    "motivo": f"No se pudo abrir el ZIP: {exc}",
                }
            )

    if len(expandidos) > LOTE_MAX_ARCHIVOS:
        raise SolicitudInvalidaError(
            f"El lote supera el máximo de {LOTE_MAX_ARCHIVOS} comprobantes por consulta.",
            contexto={"archivos": len(expandidos), "limite": LOTE_MAX_ARCHIVOS},
        )
    return expandidos, ignorados


def _procesar_factura_lote(
    nombre: str, crudo: bytes, rol: str
) -> dict[str, Any]:
    """Analiza un comprobante del lote con el motor determinista (sin LLM ni RAG)."""
    xml = _decodificar_archivo(crudo, nombre)
    factura = parsear_factura(xml)
    riesgo = evaluar_riesgo_fiscal(factura.concepto)

    if rol == ROL_GASTO:
        # El comprobante ES el gasto: deducción sujeta a la verificación estructural
        # (Art. 107 ET) y al radar determinista de gastos personales.
        sustenta, motivo = comprobante_sustenta_gasto(factura)
        es_deducible = bool(sustenta) and not riesgo.no_deducible
    else:
        es_deducible = False
        motivo = "Rol ingreso: el comprobante liquida retención; no se deduce a sí mismo."

    calculo = calcular_impuesto_freelance(
        base_gravable=factura.base_gravable,
        es_deducible=es_deducible,
        tipo_concepto=factura.concepto or "",
        moneda=factura.moneda,
        gasto_deducible=None,
        exportacion=False,
        rol=rol,
    )

    _, alertas = _auditar_factura(factura)
    alertas.extend(_alertas_riesgo(riesgo))
    for advertencia in calculo.get("advertencias", []):
        alertas.append(
            AlertaTributaria(
                codigo="CALCULO_ADVERTENCIA", severidad="baja", mensaje=advertencia
            )
        )

    return {
        "nombre": nombre,
        "numero": factura.numero,
        "fecha_emision": factura.fecha_emision,
        "concepto": factura.concepto,
        "base_gravable": factura.base_gravable,
        "iva_monto": factura.iva_monto,
        "total": factura.total,
        "moneda": calculo["moneda"],
        "categoria_concepto": calculo["categoria_concepto"],
        "es_deducible": calculo["es_deducible"],
        "motivo_deducibilidad": motivo,
        "retencion_fuente": calculo["retencion_fuente"],
        "ahorro_por_deduccion": calculo["ahorro_por_deduccion"],
        "costo_neto": calculo["costo_neto"],
        "riesgo": {
            "nivel": riesgo.nivel,
            "categoria": riesgo.categoria,
            "no_deducible": riesgo.no_deducible,
        },
        "alertas": [
            {"codigo": alerta.codigo, "severidad": alerta.severidad, "mensaje": alerta.mensaje}
            for alerta in alertas
        ],
    }


@app.post(
    "/api/consultar_lote",
    response_model=dict[str, Any],
    summary="Consulta múltiple de facturas electrónicas (varios XML o un ZIP)",
)
async def consultar_lote(request: Request) -> dict[str, Any]:
    """Analiza varios comprobantes y devuelve el agregado del periodo.

    Acepta ``multipart/form-data`` con varios archivos (``archivos``) o un ZIP, y
    también un ZIP/XML como cuerpo crudo. El campo ``rol`` (``ingreso`` | ``gasto``)
    decide si los comprobantes son ingresos o compras. Todo se calcula con
    ``tax_engine.py`` y ``riesgo_fiscal.py``: no se llama al LLM ni al RAG.

    Returns:
        ``total_archivos``, ``total_base``, ``total_iva``, ``total_retenciones``,
        ``total_ahorros``, ``total_neto``, ``distribucion_riesgo``, ``alertas``
        (códigos únicos), el detalle por factura y los archivos ignorados.
    """
    archivos, rol = await _archivos_del_lote(request)
    expandidos, ignorados = _expandir_lote(archivos)

    total_base = Decimal("0")
    total_iva = Decimal("0")
    total_retenciones = Decimal("0")
    total_ahorros = Decimal("0")
    total_neto = Decimal("0")
    distribucion_riesgo: dict[str, int] = {"verde": 0, "ambar": 0, "rojo": 0}
    alertas_unicas: set[str] = set()
    facturas: list[dict[str, Any]] = []

    for nombre, crudo in expandidos:
        try:
            detalle = _procesar_factura_lote(nombre, crudo, rol)
        except ArchivoDemasiadoGrandeError:
            # Un XML suelto por encima del límite es un rechazo explícito (413),
            # no un archivo corrupto que se pueda ignorar en silencio.
            raise
        except Exception as exc:
            logger.warning("Archivo del lote ignorado (nombre=%s): %s", nombre, exc)
            ignorados.append(
                {"nombre": nombre, "codigo": "xml_invalido", "motivo": str(exc)[:200]}
            )
            continue

        facturas.append(detalle)
        total_base += Decimal(str(detalle["base_gravable"]))
        total_iva += Decimal(str(detalle["iva_monto"]))
        total_retenciones += Decimal(str(detalle["retencion_fuente"]))
        total_ahorros += Decimal(str(detalle["ahorro_por_deduccion"]))
        total_neto += Decimal(str(detalle["costo_neto"]))
        nivel = detalle["riesgo"]["nivel"]
        distribucion_riesgo[nivel] = distribucion_riesgo.get(nivel, 0) + 1
        alertas_unicas.update(alerta["codigo"] for alerta in detalle["alertas"])

    if not facturas:
        raise SolicitudInvalidaError(
            "El lote no contiene facturas XML procesables."
            if not ignorados
            else "Ningún archivo del lote pudo procesarse como factura electrónica.",
            contexto={"ignorados": ignorados[:10]},
        )

    return {
        "rol": rol,
        "total_archivos": len(facturas),
        "total_base": float(total_base),
        "total_iva": float(total_iva),
        "total_retenciones": float(total_retenciones),
        "total_ahorros": float(total_ahorros),
        "total_neto": float(total_neto),
        "distribucion_riesgo": distribucion_riesgo,
        "alertas": sorted(alertas_unicas),
        "facturas": facturas,
        "ignorados": ignorados,
    }


@app.post(
    "/api/simular",
    response_model=SimulacionResponse,
    summary="Simula retención y ahorro con el motor determinista (sin LLM ni RAG)",
)
async def simular(cuerpo: SimulacionRequest) -> SimulacionResponse:
    """Calcula las tres cifras del simulador «¿Y si…?» con ``tax_engine.py``.

    Mismos redondeos que ``/api/consultar_agente``: el simulador nunca estima por
    su cuenta ni consulta al modelo de lenguaje.
    """
    # En una compra (rol gasto) el comprobante ES el gasto: la base del motor es el
    # gasto y el ahorro sale de deducir ese mismo valor. En un ingreso, la base es
    # el ingreso y el gasto es el deducible declarado.
    base_simulada = cuerpo.gasto if cuerpo.rol == ROL_GASTO else cuerpo.ingreso
    calculo = calcular_impuesto_freelance(
        base_gravable=base_simulada,
        es_deducible=cuerpo.es_deducible,
        tipo_concepto=cuerpo.categoria_concepto or "servicios técnicos",
        moneda="COP",
        gasto_deducible=None if cuerpo.rol == ROL_GASTO else (cuerpo.gasto or None),
        exportacion=cuerpo.exportacion,
        rol=cuerpo.rol,
    )
    return SimulacionResponse(
        retencion_fuente=calculo["retencion_fuente"],
        ahorro_por_deduccion=calculo["ahorro_por_deduccion"],
        costo_neto=calculo["costo_neto"],
    )


@app.get("/api/salud", response_model=RespuestaSalud, summary="Estado del servicio")
async def salud() -> RespuestaSalud:
    return RespuestaSalud(
        servicio="agente-tributario",
        version=VERSION,
        entorno=os.getenv("ENTORNO", "local"),
        trazas=True,
        simulador=True,
    )


@app.get("/", include_in_schema=False)
async def raiz() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=True,
    )
