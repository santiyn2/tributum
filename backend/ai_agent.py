"""Cerebro semántico del agente: extracción de intención con LLM en cascada.

Principio de diseño inquebrantable: **el modelo nunca calcula**.
Sólo devuelve semántica (``es_deducible``, ``tipo_concepto``, ``explicacion_legal``);
toda la aritmética vive en :mod:`tax_engine` con ``Decimal`` y redondeo tributario.

Cadena de proveedores (failover en cascada):

    1. Gemini (``GEMINI_API_KEY``)          — proveedor principal.
    2. Groq LLM (``GROQ_API_KEY``)          — respaldo ante 5xx/timeout/error de Gemini.
    3. OpenAI (``OPENAI_API_KEY``)          — respaldo opcional si está configurado.
    4. Analizador determinista por keywords — último recurso, nunca falla.

Si Gemini devuelve un ``503 Service Unavailable`` (alta demanda global), un timeout o una
respuesta que no cumple el esquema, la cadena continúa automáticamente con Groq. Sólo si
todos los proveedores fallan se degrada al analizador local; con ``IA_ESTRICTA=true`` en su
lugar se propaga un ``error_integracion_ia`` (502). El endpoint nunca tumba el cálculo.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from pydantic import AliasChoices, BaseModel, Field, ValidationError, field_validator

from errors import ErrorIntegracionIA, SolicitudInvalidaError
from montos import interpretar_cifra
from tax_engine import EXPRESIONES_NO_DEDUCIBLE, clasificar_concepto, normalizar_texto

logger = logging.getLogger(__name__)

# Alias estable: apunta al Flash más reciente. La cuota gratuita de Gemini es de
# 20 peticiones/día POR MODELO, así que conviene un alias con margen en vez de un
# identificador fijo que se agota (p. ej. gemini-2.5-flash).
MODELO_GEMINI_POR_DEFECTO = "gemini-flash-latest"
MODELO_GROQ_LLM_POR_DEFECTO = "openai/gpt-oss-120b"
MODELO_OPENAI_POR_DEFECTO = "gpt-4o-mini"
CLAVES_CONTRATO = ("es_deducible", "tipo_concepto", "explicacion_legal")

PROMPT_SISTEMA = (
    "Eres un analista tributario experto en Colombia (Estatuto Tributario y DIAN). Tu única tarea es "
    "LEER la consulta del usuario y la normativa recuperada, y clasificarla.\n"
    "PROHIBIDO: calcular montos, retenciones, totales, IVA, porcentajes aplicados o ahorros; no hagas "
    "aritmética, no conviertas unidades, no sumes y no inventes cifras. Otro motor hace los cálculos.\n"
    "Responde EXCLUSIVAMENTE un objeto JSON con este esquema exacto:\n"
    '{"es_deducible": true, "tipo_concepto": "texto breve del concepto", '
    '"explicacion_legal": "por qué aplica o no la deducción, citando el artículo", '
    '"base_gravable": null, "monto_gasto": null}\n'
    "- es_deducible: true sólo si el gasto descrito es deducible del impuesto sobre la renta.\n"
    '- tipo_concepto: el concepto principal de la consulta, por ejemplo "honorarios profesionales" o '
    '"servicios técnicos de desarrollo de software". Si el usuario menciona un ingreso (lo que '
    "facturó o cobró), describe ESE ingreso y no el gasto: de ese concepto depende la tarifa de "
    "retención en la fuente que aplica el motor.\n"
    "- explicacion_legal: máximo 400 caracteres, sin cifras monetarias ni porcentajes calculados.\n"
    "- base_gravable: COPIA literal del monto que el usuario dice haber FACTURADO, COBRADO, VENDIDO o "
    "RECIBIDO como ingreso (por ejemplo 'facturé 8 millones' -> 8000000). Si sólo describe un gasto, "
    "escribe null.\n"
    "- monto_gasto: COPIA literal del monto que el usuario dice haber GASTADO, PAGADO o COMPRADO "
    "(por ejemplo 'compré equipos por 2 millones' -> 2000000). Si sólo describe un ingreso, null.\n"
    "- Los dos campos numéricos son COPIAS, nunca cálculos: escríbelas como un número plano, sin "
    "símbolos de moneda y sin puntos de miles. Nunca las deduzcas, nunca las conviertas, nunca las "
    "sumes y nunca las inventes. Si el usuario no menciona la cifra, escribe null."
)

# Detecta intentos de cálculo del modelo (no porcentajes citados de la ley).
# No se aplica a ``base_gravable`` ni a ``monto_gasto_declarado``, que son copias explícitas autorizadas.
PATRON_MATEMATICA = re.compile(
    r"\d\s*[+\-*/×÷=]\s*\d"          # operación aritmética entre números
    r"|\b(?:usd|cop|eur|dólares|dolares|pesos)\s*\d"  # monto con moneda
    r"|\$\s*\d"
    r"|\b\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{2})?\b"       # cifra con separadores de miles
    r"|\b\d+[.,]\d{2}\b",                              # cifra decimal
    re.IGNORECASE,
)


class IntencionUsuario(BaseModel):
    """Esquema obligatorio de la respuesta del LLM (contrato mínimo del agente).

    Los tres primeros campos son el contrato semántico; los dos últimos son **copias
    literales** de las cifras que el usuario escribió, nunca resultados aritméticos. Sólo
    existen para que el motor determinista (``tax_engine.py``) pueda calcular cuando la
    consulta llega como texto libre, sin XML adjunto.
    """

    es_deducible: bool
    tipo_concepto: str = Field(min_length=1, max_length=120)
    explicacion_legal: str = Field(min_length=1, max_length=1500)
    # ``monto_gasto`` es el nombre del contrato de extracción; ``monto_gasto_declarado`` se
    # conserva como alias para no romper el resto del pipeline ni las llamadas ya existentes.
    monto_gasto_declarado: float | None = Field(
        default=None,
        validation_alias=AliasChoices("monto_gasto_declarado", "monto_gasto"),
    )
    # Ingreso declarado en texto libre ("facturé 8 millones y compré equipos por 2 millones").
    base_gravable: float | None = Field(
        default=None,
        validation_alias=AliasChoices("base_gravable", "monto_ingreso"),
    )

    @field_validator("monto_gasto_declarado", "base_gravable", mode="before")
    @classmethod
    def _coercionar_monto(cls, valor: Any) -> float | None:
        """Tolera cifras mal formadas: son campos informativos y nunca deben tumbar el análisis."""
        if valor is None or isinstance(valor, bool):
            return None
        if isinstance(valor, (int, float)):
            numero = float(valor)
        else:
            interpretado = interpretar_cifra(str(valor))
            numero = float(interpretado) if interpretado is not None else float("nan")
        if not (0 < numero <= 1_000_000_000_000):
            logger.warning("El LLM devolvió un monto no utilizable (%r): se descarta.", valor)
            return None
        return numero

    @field_validator("es_deducible", mode="before")
    @classmethod
    def _coercionar_booleano(cls, valor: Any) -> bool:
        if isinstance(valor, bool):
            return valor
        if isinstance(valor, (int, float)):
            return bool(valor)
        if isinstance(valor, str):
            normalizado = normalizar_texto(valor)
            # Las negaciones se revisan primero: "no es deducible" contiene "deducible".
            if any(
                negacion in normalizado
                for negacion in ("no deducible", "no es deducible", "no aplica", "no procede")
            ):
                return False
            if normalizado in {"false", "no", "0", "falso", "null", "none"}:
                return False
            if normalizado in {"true", "si", "yes", "1", "verdadero"} or "deducible" in normalizado:
                return True
        raise ValueError("es_deducible debe ser un booleano ('true'/'false').")

    @field_validator("tipo_concepto", "explicacion_legal", mode="before")
    @classmethod
    def _limpiar_texto(cls, valor: Any, info: Any) -> Any:
        """Normaliza y recorta el texto en lugar de rechazar la respuesta completa.

        Un modelo locuaz no debe tumbar todo el análisis semántico por exceder el
        ``max_length``: se recorta al límite del campo.
        """
        if not isinstance(valor, str):
            return valor
        limpio = re.sub(r"\s+", " ", valor).strip()
        limite = 120 if info.field_name == "tipo_concepto" else 1500
        return limpio[:limite].strip()


def _bandera_entorno(variable: str, por_defecto: bool) -> bool:
    crudo = os.getenv(variable)
    if crudo is None or not crudo.strip():
        return por_defecto
    return crudo.strip().lower() in {"1", "true", "si", "sí", "yes", "on"}


def _flotante_entorno(variable: str, por_defecto: float) -> float:
    crudo = os.getenv(variable)
    if crudo is None or not crudo.strip():
        return por_defecto
    try:
        return float(crudo.strip())
    except ValueError:
        logger.warning("La variable %s='%s' no es numérica: se usa %s.", variable, crudo, por_defecto)
        return por_defecto


def configuracion() -> dict[str, Any]:
    """Configuración del proveedor LLM (OpenAI) leída del entorno."""
    return {
        # Tributum corre siempre con el motor determinista local: si la variable no
        # está definida, el valor seguro es `false` (ninguna llamada externa a IA).
        "usar_llm": _bandera_entorno("USAR_LLM", False),
        "estricto": _bandera_entorno("IA_ESTRICTA", False),
        "api_key": (os.getenv("OPENAI_API_KEY") or "").strip(),
        "modelo": (os.getenv("OPENAI_MODEL") or MODELO_OPENAI_POR_DEFECTO).strip() or MODELO_OPENAI_POR_DEFECTO,
        "base_url": (os.getenv("OPENAI_BASE_URL") or "").strip() or None,
        "timeout": _flotante_entorno("OPENAI_TIMEOUT_S", 20.0),
        "intentos": max(1, int(_flotante_entorno("OPENAI_INTENTOS", 2))),
    }


def configuracion_gemini() -> dict[str, Any]:
    """Configuración del proveedor Gemini (Google) leída del entorno."""
    return {
        "api_key": (os.getenv("GEMINI_API_KEY") or "").strip(),
        "modelo": (os.getenv("GEMINI_MODEL") or MODELO_GEMINI_POR_DEFECTO).strip() or MODELO_GEMINI_POR_DEFECTO,
        "timeout": _flotante_entorno("GEMINI_TIMEOUT_S", 30.0),
        "intentos": max(1, int(_flotante_entorno("GEMINI_INTENTOS", 2))),
    }


def configuracion_groq_llm() -> dict[str, Any]:
    """Configuración del proveedor Groq LLM (respaldo) leída del entorno.

    Reutiliza ``GROQ_API_KEY`` (la misma que usa Whisper para audio), pero con
    variables propias para el modelo de chat (``GROQ_LLM_*``).
    """
    return {
        "api_key": (os.getenv("GROQ_API_KEY") or "").strip(),
        "modelo": (os.getenv("GROQ_LLM_MODEL") or MODELO_GROQ_LLM_POR_DEFECTO).strip() or MODELO_GROQ_LLM_POR_DEFECTO,
        "timeout": _flotante_entorno("GROQ_LLM_TIMEOUT_S", 20.0),
        "intentos": max(1, int(_flotante_entorno("GROQ_LLM_INTENTOS", 2))),
    }


_cliente_openai: Any = None
_cliente_gemini: Any = None
_cliente_groq_llm: Any = None


def _limpiar_variables_conflictivas() -> None:
    """Elimina ``GOOGLE_API_KEY`` del proceso para que el SDK no lo prefiera.

    ``google-genai`` advierte *"Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using
    GOOGLE_API_KEY."* y puede terminar autenticando con una clave distinta a la
    configurada en ``.env``. El proyecto estandariza en ``GEMINI_API_KEY``, así que si
    existe ``GOOGLE_API_KEY`` se retira del entorno (una única vez, sin afectar al resto
    del sistema) para que el cliente use siempre la clave correcta.
    """
    if os.environ.pop("GOOGLE_API_KEY", None) is not None:
        logger.info(
            "Se retiró GOOGLE_API_KEY del entorno para evitar conflicto con GEMINI_API_KEY."
        )


def _obtener_cliente_openai(api_key: str, base_url: str | None, timeout: float) -> Any:
    """Crea (una sola vez) el cliente de OpenAI de forma perezosa."""
    global _cliente_openai
    if _cliente_openai is None:
        from openai import OpenAI  # import perezoso

        _cliente_openai = OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=1)
        logger.info("Cliente OpenAI inicializado (base_url=%s).", base_url or "api.openai.com")
    return _cliente_openai


def _obtener_cliente_gemini(api_key: str, timeout: float = 30.0) -> Any:
    """Crea (una sola vez) el cliente de Google Gemini de forma perezosa.

    ``GEMINI_TIMEOUT_S`` se aplica en el cliente HTTP: sin este ajuste el SDK podía
    quedarse esperando indefinidamente y el failover a Groq nunca ocurría.
    """
    global _cliente_gemini
    if _cliente_gemini is None:
        _limpiar_variables_conflictivas()
        from google import genai  # import perezoso
        from google.genai import types  # import perezoso

        _cliente_gemini = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=max(1, int(timeout * 1000))),
        )
        logger.info(
            "Cliente Gemini inicializado (api_key explícita, sin GOOGLE_API_KEY, timeout=%.1fs).",
            timeout,
        )
    return _cliente_gemini


def _obtener_cliente_groq_llm(api_key: str) -> Any:
    """Crea (una sola vez) el cliente de Groq para el LLM de respaldo."""
    global _cliente_groq_llm
    if _cliente_groq_llm is None:
        from groq import Groq  # import perezoso

        _cliente_groq_llm = Groq(api_key=api_key, timeout=20.0, max_retries=1)
        logger.info("Cliente Groq LLM inicializado.")
    return _cliente_groq_llm


def _errores_proveedor_openai() -> tuple[type[BaseException], ...]:
    try:
        import openai
    except ImportError:
        return ()
    nombres = ("APIConnectionError", "APITimeoutError", "RateLimitError", "AuthenticationError", "APIError")
    return tuple(
        excepcion
        for nombre in nombres
        if isinstance((excepcion := getattr(openai, nombre, None)), type)
    )


def _errores_proveedor_groq() -> tuple[type[BaseException], ...]:
    try:
        import groq
    except ImportError:
        return ()
    nombres = (
        "APIConnectionError",
        "APITimeoutError",
        "APIStatusError",
        "RateLimitError",
        "AuthenticationError",
        "InternalServerError",
        "APIError",
    )
    return tuple(
        excepcion
        for nombre in nombres
        if isinstance((excepcion := getattr(groq, nombre, None)), type)
    )


def _errores_proveedor_gemini() -> tuple[type[BaseException], ...]:
    """Excepciones conocidas del SDK de Gemini (5xx, cuota, timeout, auth)."""
    errores: list[type[BaseException]] = []
    for modulo in ("google.genai.errors", "google.api_core.exceptions"):
        try:
            import importlib

            paquete = importlib.import_module(modulo)
        except ImportError:
            continue
        for nombre in (
            "APIError",
            "ServerError",
            "ClientError",
            "GoogleAPICallError",
            "DeadlineExceeded",
            "ServiceUnavailable",
            "ResourceExhausted",
            "TooManyRequests",
            "AuthenticationError",
            "InvalidArgument",
        ):
            candidato = getattr(paquete, nombre, None)
            if isinstance(candidato, type) and issubclass(candidato, BaseException):
                errores.append(candidato)
    return tuple(errores)


def _revisar_matematica(intencion: IntencionUsuario) -> list[str]:
    """Verifica que el modelo no haya hecho aritmética (el cálculo es del motor determinista)."""
    advertencias: list[str] = []
    for campo in ("tipo_concepto", "explicacion_legal"):
        texto = getattr(intencion, campo)
        coincidencia = PATRON_MATEMATICA.search(texto)
        if coincidencia:
            logger.warning(
                "El LLM incluyó cifras en '%s' (patrón '%s'): se ignoran, el cálculo es determinista.",
                campo,
                coincidencia.group(0),
            )
            advertencias.append(
                f"El modelo incluyó cifras en '{campo}': se ignoran para el cálculo, que lo realiza "
                "el motor determinista."
            )
    return advertencias


def _prompt_usuario(mensaje: str, fragmento_legal: str) -> str:
    return (
        "CONSULTA DEL USUARIO:\n"
        f"{mensaje}\n\n"
        "NORMATIVA RECUPERADA (RAG):\n"
        f"{fragmento_legal or 'sin normativa recuperada'}\n\n"
        "Recuerda: sólo extracción semántica. Los únicos números que puedes escribir son base_gravable "
        "y monto_gasto, copiados literalmente de lo que dijo el usuario. Responde en JSON."
    )


def _llamar_openai(cliente: Any, modelo: str, mensaje: str, fragmento_legal: str, timeout: float) -> str:
    respuesta = cliente.chat.completions.create(
        model=modelo,
        messages=[
            {"role": "system", "content": PROMPT_SISTEMA},
            {"role": "user", "content": _prompt_usuario(mensaje, fragmento_legal)},
        ],
        response_format={"type": "json_object"},
        temperature=0,
        timeout=timeout,
    )
    if not respuesta.choices:
        raise ErrorIntegracionIA("El modelo devolvió una respuesta vacía.")
    return respuesta.choices[0].message.content or ""


def _llamar_gemini(cliente: Any, modelo: str, mensaje: str, fragmento_legal: str, timeout: float) -> str:
    """Llama a Gemini forzando salida JSON estricto mediante response_mime_type."""
    from google.genai import types  # import local

    configuracion_generacion = types.GenerateContentConfig(
        system_instruction=PROMPT_SISTEMA,
        response_mime_type="application/json",
        temperature=0,
    )

    respuesta = cliente.models.generate_content(
        model=modelo,
        contents=_prompt_usuario(mensaje, fragmento_legal),
        config=configuracion_generacion,
    )

    if not respuesta or not respuesta.text:
        raise ErrorIntegracionIA("Gemini devolvió una respuesta vacía.")
    return respuesta.text.strip()


def _llamar_groq_llm(cliente: Any, modelo: str, mensaje: str, fragmento_legal: str, timeout: float) -> str:
    """Llama a Groq LLM (API compatible con OpenAI) forzando salida JSON estricto.

    Groq exige que la palabra "json" aparezca en los mensajes cuando se usa
    ``response_format={"type": "json_object"}``; el prompt del sistema la incluye.
    """
    respuesta = cliente.chat.completions.create(
        model=modelo,
        messages=[
            {"role": "system", "content": PROMPT_SISTEMA},
            {"role": "user", "content": _prompt_usuario(mensaje, fragmento_legal)},
        ],
        response_format={"type": "json_object"},
        temperature=0,
        timeout=timeout,
    )
    if not respuesta.choices:
        raise ErrorIntegracionIA("Groq LLM devolvió una respuesta vacía.")
    return respuesta.choices[0].message.content or ""


def _extraer_json(contenido: str) -> str:
    """Recorta cercas de código o texto alrededor del objeto JSON del modelo.

    Gemini/Groq devuelven JSON limpio cuando se les fuerza ``json``, pero algunos
    modelos lo envuelven en ```json … ``` o agregan una frase. Se extrae el primer
    objeto ``{…}`` para que el failover no dependa del formato exacto.
    """
    limpio = (contenido or "").strip()
    if limpio.startswith("```"):
        limpio = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", limpio)
        limpio = re.sub(r"\s*```$", "", limpio).strip()
    if not limpio.startswith("{"):
        inicio = limpio.find("{")
        fin = limpio.rfind("}")
        if inicio != -1 and fin > inicio:
            limpio = limpio[inicio : fin + 1]
    return limpio


def _interpretar_contenido(contenido: str, proveedor: str, modelo: str) -> dict[str, Any]:
    """Valida el JSON de un proveedor y arma el resultado trazable.

    ``json.loads`` puede lanzar ``json.JSONDecodeError`` y ``model_validate`` puede
    lanzar ``ValidationError``; ambos los maneja la cadena de proveedores.
    """
    intencion = IntencionUsuario.model_validate(json.loads(_extraer_json(contenido)))
    advertencias = _revisar_matematica(intencion)
    logger.info(
        "Análisis semántico ok proveedor=%s modelo=%s deducible=%s concepto=%s",
        proveedor,
        modelo,
        intencion.es_deducible,
        intencion.tipo_concepto,
    )
    return {
        **intencion.model_dump(),
        "origen": "llm",
        "proveedor": proveedor,
        "modelo": modelo,
        "advertencias": advertencias,
    }


def _resultado_fallback(mensaje: str, fragmento_legal: str, motivo: str) -> dict[str, Any]:
    """Análisis determinista por palabras clave cuando no hay LLM disponible."""
    normalizado = normalizar_texto(mensaje)
    es_deducible = not any(expresion in normalizado for expresion in EXPRESIONES_NO_DEDUCIBLE)
    categoria = clasificar_concepto(mensaje)
    tipo_concepto = (
        "honorarios profesionales"
        if categoria == "honorarios"
        else "servicios técnicos"
    )

    if fragmento_legal.strip():
        explicacion = f"{motivo} Criterio recuperado: {fragmento_legal.strip()[:600]}"
    else:
        explicacion = motivo

    logger.info("Análisis semántico en modo fallback: deducible=%s concepto=%s", es_deducible, tipo_concepto)
    return {
        "es_deducible": es_deducible,
        "tipo_concepto": tipo_concepto,
        "explicacion_legal": explicacion,
        "monto_gasto_declarado": None,
        "base_gravable": None,
        "origen": "fallback",
        "proveedor": "local",
        "modelo": None,
        "advertencias": [motivo],
    }


def _analizar_con_gemini(texto: str, fragmento: str, config: dict[str, Any]) -> dict[str, Any]:
    """Intenta el análisis con Gemini.

    Si tras ``intentos`` intentos no obtiene un JSON válido (p. ej. 503 por alta
    demanda global, timeout o cuota agotada), lanza :class:`ErrorIntegracionIA`
    para que la cadena de proveedores continúe con Groq LLM.
    """
    errores_gemini = _errores_proveedor_gemini()
    ultimo_error: Exception | None = None

    for intento in range(1, config["intentos"] + 1):
        try:
            cliente = _obtener_cliente_gemini(config["api_key"], config["timeout"])
            contenido = _llamar_gemini(cliente, config["modelo"], texto, fragmento, config["timeout"])
            return _interpretar_contenido(contenido, "gemini", config["modelo"])
        except (json.JSONDecodeError, ValidationError) as exc:
            ultimo_error = exc
            logger.warning(
                "Gemini devolvió JSON inválido (intento %d/%d): %s", intento, config["intentos"], exc
            )
        except errores_gemini as exc:
            ultimo_error = exc
            logger.error(
                "Falla de Gemini (intento %d/%d) tipo=%s: %s",
                intento,
                config["intentos"],
                type(exc).__name__,
                exc,
            )
        except ErrorIntegracionIA as exc:
            ultimo_error = exc
            logger.error("Respuesta inválida de Gemini: %s", exc)
        except Exception as exc:  # red de seguridad: nunca tumba el endpoint
            ultimo_error = exc
            logger.warning(
                "Error inesperado con Gemini (intento %d/%d): %s: %s",
                intento,
                config["intentos"],
                type(exc).__name__,
                exc,
            )

    raise ErrorIntegracionIA(
        f"Gemini no respondió correctamente ({type(ultimo_error).__name__ if ultimo_error else 'sin respuesta'}).",
        contexto={"proveedor": "gemini", "modelo": config["modelo"], "intentos": config["intentos"]},
    )


def _analizar_con_groq_llm(texto: str, fragmento: str, config: dict[str, Any]) -> dict[str, Any]:
    """Intenta el análisis con Groq LLM (respaldo de Gemini).

    Reutiliza ``GROQ_API_KEY`` (la misma del transcriptor Whisper) con el modelo de
    chat configurado en ``GROQ_LLM_MODEL``. Si falla, lanza
    :class:`ErrorIntegracionIA` para continuar la cadena.
    """
    errores_groq = _errores_proveedor_groq()
    ultimo_error: Exception | None = None

    for intento in range(1, config["intentos"] + 1):
        try:
            cliente = _obtener_cliente_groq_llm(config["api_key"])
            contenido = _llamar_groq_llm(cliente, config["modelo"], texto, fragmento, config["timeout"])
            return _interpretar_contenido(contenido, "groq", config["modelo"])
        except (json.JSONDecodeError, ValidationError) as exc:
            ultimo_error = exc
            logger.warning(
                "Groq LLM devolvió JSON inválido (intento %d/%d): %s", intento, config["intentos"], exc
            )
        except errores_groq as exc:
            ultimo_error = exc
            logger.error(
                "Falla de Groq LLM (intento %d/%d) tipo=%s: %s",
                intento,
                config["intentos"],
                type(exc).__name__,
                exc,
            )
        except ImportError as exc:
            ultimo_error = exc
            logger.error("La librería 'groq' no está instalada: %s", exc)
            break
        except ErrorIntegracionIA as exc:
            ultimo_error = exc
            logger.error("Respuesta inválida de Groq LLM: %s", exc)
        except Exception as exc:
            ultimo_error = exc
            logger.warning(
                "Error inesperado con Groq LLM (intento %d/%d): %s: %s",
                intento,
                config["intentos"],
                type(exc).__name__,
                exc,
            )

    raise ErrorIntegracionIA(
        f"Groq LLM no respondió correctamente ({type(ultimo_error).__name__ if ultimo_error else 'sin respuesta'}).",
        contexto={"proveedor": "groq", "modelo": config["modelo"], "intentos": config["intentos"]},
    )


def _analizar_con_openai(texto: str, fragmento: str, config: dict[str, Any]) -> dict[str, Any]:
    """Intenta el análisis con OpenAI (respaldo opcional de compatibilidad)."""
    errores_proveedor = _errores_proveedor_openai()
    ultimo_error: Exception | None = None

    for intento in range(1, config["intentos"] + 1):
        try:
            cliente = _obtener_cliente_openai(config["api_key"], config["base_url"], config["timeout"])
            contenido = _llamar_openai(cliente, config["modelo"], texto, fragmento, config["timeout"])
            return _interpretar_contenido(contenido, "openai", config["modelo"])
        except (json.JSONDecodeError, ValidationError) as exc:
            ultimo_error = exc
            if isinstance(exc, ValidationError):
                campos = ", ".join(str(error.get("loc", ("?",))[0]) for error in exc.errors())
                logger.warning(
                    "OpenAI no devolvió el esquema esperado (intento %d/%d): %d campo(s) inválido(s) [%s].",
                    intento,
                    config["intentos"],
                    exc.error_count(),
                    campos,
                )
            else:
                logger.warning(
                    "OpenAI devolvió JSON inválido (intento %d/%d): %s", intento, config["intentos"], exc
                )
        except errores_proveedor as exc:
            ultimo_error = exc
            logger.error(
                "Falla de OpenAI (intento %d/%d) tipo=%s: %s",
                intento,
                config["intentos"],
                type(exc).__name__,
                exc,
            )
        except ImportError as exc:
            ultimo_error = exc
            logger.error("La librería 'openai' no está instalada: %s", exc)
            break
        except ErrorIntegracionIA as exc:
            ultimo_error = exc
            logger.error("Respuesta inválida de OpenAI: %s", exc)
        except Exception as exc:
            ultimo_error = exc
            logger.warning(
                "Error inesperado con OpenAI (intento %d/%d): %s: %s",
                intento,
                config["intentos"],
                type(exc).__name__,
                exc,
            )

    raise ErrorIntegracionIA(
        f"OpenAI no respondió correctamente ({type(ultimo_error).__name__ if ultimo_error else 'sin respuesta'}).",
        contexto={"proveedor": "openai", "modelo": config["modelo"], "intentos": config["intentos"]},
    )


def analizar_intencion(mensaje: str, fragmento_legal: str) -> dict[str, Any]:
    """Extrae la intención tributaria del mensaje apoyándose en el fragmento legal.

    Cadena de proveedores (failover):
      A) Gemini (``GEMINI_API_KEY``) — proveedor principal.
      B) Groq LLM (``GROQ_API_KEY``) — respaldo ante 503/500/timeout de Gemini.
      C) OpenAI (``OPENAI_API_KEY``) — respaldo opcional de compatibilidad; sólo
         participa si hay clave configurada.
      D) Analizador determinista por palabras clave — último recurso.

    Args:
        mensaje: consulta del usuario (puede incluir datos del comprobante).
        fragmento_legal: sustento recuperado por :mod:`rag_legal`.

    Returns:
        Diccionario que siempre contiene ``es_deducible``, ``tipo_concepto`` y
        ``explicacion_legal``, más metadatos de trazabilidad (``origen``,
        ``proveedor``, ``modelo``, ``advertencias``).
    """
    texto = (mensaje or "").strip()
    fragmento = (fragmento_legal or "").strip()
    if not texto:
        raise SolicitudInvalidaError("No hay mensaje del usuario que analizar semánticamente.")

    config_gemini = configuracion_gemini()
    config_groq = configuracion_groq_llm()
    config_openai = configuracion()

    fallos: list[str] = []

    if not config_openai["usar_llm"]:
        fallos.append("USAR_LLM está desactivado")
    else:
        # --- A) Gemini ---
        if config_gemini["api_key"]:
            try:
                return _analizar_con_gemini(texto, fragmento, config_gemini)
            except ErrorIntegracionIA as exc:
                fallos.append(f"Gemini: {exc.detalle}")
                logger.warning("Gemini falló; se intenta con Groq LLM. Detalle: %s", exc.detalle)
        else:
            fallos.append("Gemini: sin GEMINI_API_KEY")

        # --- B) Groq LLM ---
        if config_groq["api_key"]:
            try:
                return _analizar_con_groq_llm(texto, fragmento, config_groq)
            except ErrorIntegracionIA as exc:
                fallos.append(f"Groq: {exc.detalle}")
                logger.warning("Groq LLM falló; se intenta con el siguiente proveedor. Detalle: %s", exc.detalle)
        else:
            fallos.append("Groq: sin GROQ_API_KEY")

        # --- C) OpenAI (opcional, sólo si hay clave) ---
        if config_openai["api_key"]:
            try:
                return _analizar_con_openai(texto, fragmento, config_openai)
            except ErrorIntegracionIA as exc:
                fallos.append(f"OpenAI: {exc.detalle}")
                logger.warning("OpenAI falló; se degrada al analizador local. Detalle: %s", exc.detalle)
        else:
            fallos.append("OpenAI: sin OPENAI_API_KEY")

    # --- D) Fallback determinista local ---
    if config_openai["estricto"]:
        raise ErrorIntegracionIA(
            "Ningún proveedor de lenguaje respondió correctamente y IA_ESTRICTA está activo.",
            contexto={"proveedores_intentados": fallos},
        )

    motivo = "Análisis determinista (respaldo local): " + "; ".join(fallos) + "."
    logger.warning("Se usa el analizador determinista local. %s", motivo)
    return _resultado_fallback(texto, fragmento, motivo)
