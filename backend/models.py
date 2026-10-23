"""Contratos de datos (request/response) del Agente Tributario."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


class ConsultaRequest(BaseModel):
    """Cuerpo JSON aceptado por POST /api/consultar_agente."""

    mensaje: str | None = Field(
        default=None,
        max_length=4000,
        description="Consulta del usuario en lenguaje natural.",
    )
    xml: str | None = Field(
        default=None,
        description="Contenido del comprobante electrónico en formato XML.",
    )
    exportacion: bool = Field(
        default=False,
        description="Activa el régimen de exportación de servicios: IVA exento (Art. 481 ET lit. c) "
        "y sin retención en la fuente en Colombia.",
    )
    rol: Literal["ingreso", "gasto"] = Field(
        default="ingreso",
        description="Rol del comprobante adjunto: 'ingreso' si es una factura que emites tú, "
        "'gasto' si es una compra tuya (p. ej. el recibo escaneado de un monitor).",
    )
    trace_id: str | None = Field(
        default=None,
        max_length=64,
        description="Identificador opcional para seguir la consulta por SSE en /api/trazas/{trace_id}.",
    )


class DatosFactura(BaseModel):
    """Resultado del parser XML normalizado a un único contrato."""

    formato: str
    tipo_comprobante: str | None = None
    version: str | None = None
    numero: str | None = None
    fecha_emision: str | None = None
    cufe: str | None = None
    emisor_nit: str | None = None
    emisor_razon_social: str | None = None
    concepto: str | None = None
    base_gravable: float
    iva_monto: float
    total: float
    moneda: str | None = None
    advertencias: list[str] = Field(default_factory=list)


class DetalleCalculo(BaseModel):
    concepto: str
    formula: str
    resultado: float


class CalculoImpuesto(BaseModel):
    """Resultado del motor tributario, con cada valor desglosado."""

    base_gravable: float
    tipo_concepto: str
    categoria_concepto: str
    categoria_descripcion: str
    tasa_retencion: float
    retencion_fuente: float
    es_deducible: bool
    base_deducible: float
    origen_gasto: Literal["factura", "declarado_por_usuario", "sin_gasto"] = "factura"
    tasa_marginal_renta: float
    ahorro_por_deduccion: float
    costo_neto: float
    saldo_a_favor_estimado: float = Field(
        description="Ahorro por deducción menos retención: efecto neto estimado del periodo "
        "(negativo cuando la retención supera el ahorro)."
    )
    moneda: str
    rol: Literal["ingreso", "gasto"] = "ingreso"
    regimen: Literal["local", "exportacion_servicios"] = "local"
    iva_exento: bool = False
    referencias_legales: list[str] = Field(default_factory=list)
    detalle_calculo: list[DetalleCalculo] = Field(default_factory=list)
    advertencias: list[str] = Field(default_factory=list)


class SustentoLegal(BaseModel):
    """Fragmento de normativa recuperado por el RAG legal."""

    fuente: str
    titulo: str | None = None
    fragmento: str
    puntaje: float | None = None
    coincide: bool = True


class AnalisisSemantico(BaseModel):
    """Resultado del cerebro semántico (LLM o analizador determinista de respaldo)."""

    es_deducible: bool
    tipo_concepto: str
    explicacion_legal: str
    monto_gasto_declarado: float | None = None
    base_gravable: float | None = None
    origen_gasto: Literal["llm", "determinista", "coincidencia"] | None = None
    origen: Literal["llm", "fallback"] = "fallback"
    proveedor: Literal["gemini", "groq", "openai", "local"] | None = None
    modelo: str | None = None
    advertencias: list[str] = Field(default_factory=list)


class RiesgoFiscal(BaseModel):
    """Reporte determinista del radar de auditoría (independiente del LLM)."""

    nivel: Literal["verde", "ambar", "rojo"] = "verde"
    categoria: str | None = None
    descripcion: str | None = None
    no_deducible: bool = False
    motivos: list[str] = Field(default_factory=list)
    recomendaciones: list[str] = Field(default_factory=list)
    referencias_legales: list[str] = Field(default_factory=list)


class ValidacionCampo(BaseModel):
    campo: str
    estado: Literal["ok", "advertencia", "error"]
    mensaje: str


class AlertaTributaria(BaseModel):
    codigo: str
    severidad: Literal["alta", "media", "baja"]
    campo: str | None = None
    mensaje: str


class ArticuloExplicacion(BaseModel):
    """Artículo del Estatuto Tributario que sustenta una cifra concreta."""

    ref: str
    texto: str = ""


class FragmentoRAGExplicacion(BaseModel):
    """Fragmento de normativa recuperado por el RAG para una cifra."""

    titulo: str | None = None
    fuente: str | None = None
    puntaje: float | None = None
    texto: str


class ExplicacionCifra(BaseModel):
    """«¿Por qué este número?»: fórmula, artículos y soporte RAG de una cifra."""

    formula: str
    articulos: list[ArticuloExplicacion] = Field(default_factory=list)
    fragmento_rag: FragmentoRAGExplicacion | None = None


class RespuestaConsulta(BaseModel):
    """Respuesta del agente: mensaje explicativo + datos estructurados."""

    status: Literal["ok", "error"] = "ok"
    mensaje: str
    tipo_consulta: Literal["comprobante", "consulta_libre", "calculo_texto"] = "consulta_libre"
    estado: Literal["valido", "con_observaciones", "invalido", "informativo"] = "informativo"
    puntaje: int | None = None
    factura: DatosFactura | None = None
    calculo: CalculoImpuesto | None = None
    sustento_legal: SustentoLegal | None = None
    analisis_semantico: AnalisisSemantico | None = None
    riesgo_fiscal: RiesgoFiscal | None = None
    explicacion_legal: str | None = None
    explicaciones: dict[str, ExplicacionCifra] | None = Field(
        default=None,
        description="Explicación por cifra (base, iva, total, retencion, deducible, ahorro, neto).",
    )
    validaciones: list[ValidacionCampo] = Field(default_factory=list)
    alertas: list[AlertaTributaria] = Field(default_factory=list)
    resumen: list[str] = Field(default_factory=list)
    generado_en: datetime = Field(default_factory=_ahora_utc)


class SimulacionRequest(BaseModel):
    """Cuerpo de POST /api/simular: cifras del simulador «¿Y si…?»."""

    ingreso: float = Field(ge=0, le=1_000_000_000_000, description="Ingreso anual o mensual a simular.")
    gasto: float = Field(default=0.0, ge=0, le=1_000_000_000_000, description="Gasto deducible a simular.")
    rol: Literal["ingreso", "gasto"] = "ingreso"
    exportacion: bool = False
    categoria_concepto: str | None = Field(default=None, max_length=200)
    es_deducible: bool = True


class SimulacionResponse(BaseModel):
    """Resultado del simulador, calculado sólo con tax_engine.py."""

    retencion_fuente: float
    ahorro_por_deduccion: float
    costo_neto: float


_ALIASES_MOVIMIENTO: dict[str, tuple[str, ...]] = {
    "fecha": ("fecha", "fecha_emision"),
    "concepto": ("concepto", "tipo_concepto"),
    "base_ingreso": ("base_ingreso", "base_gravable", "ingreso"),
    "gasto_deducible": ("gasto_deducible", "base_deducible", "gasto"),
    "retencion": ("retencion", "retencion_fuente"),
    "ahorro": ("ahorro", "ahorro_por_deduccion"),
    "total_neto": ("total_neto", "costo_neto", "neto"),
}


class MovimientoRenta(BaseModel):
    """Una fila normalizada del historial de la sesión para la declaración.

    Acepta tanto el contrato explícito (``base_ingreso``, ``gasto_deducible``…)
    como las claves crudas del motor (``base_gravable``, ``base_deducible``,
    ``retencion_fuente``, ``ahorro_por_deduccion``, ``costo_neto``), de modo que
    un cliente puede enviar ``datos.calculo`` sin transformarlo.
    """

    fecha: str | None = Field(default=None, max_length=40)
    concepto: str = Field(default="Comprobante sin concepto", max_length=300)
    base_ingreso: float = Field(default=0.0, ge=0, le=1_000_000_000_000)
    gasto_deducible: float = Field(default=0.0, ge=0, le=1_000_000_000_000)
    retencion: float = Field(default=0.0, ge=0, le=1_000_000_000_000)
    ahorro: float = Field(default=0.0, ge=0, le=1_000_000_000_000)
    total_neto: float = Field(default=0.0, ge=0, le=1_000_000_000_000)
    rol: Literal["ingreso", "gasto"] = "ingreso"
    moneda: str = Field(default="COP", max_length=8)

    @model_validator(mode="before")
    @classmethod
    def _normalizar_entrada(cls, valor: Any) -> Any:
        """Acepta alias del motor y sanea los nulos antes de validar."""
        if not isinstance(valor, dict):
            return valor
        datos = dict(valor)

        for destino, alias in _ALIASES_MOVIMIENTO.items():
            if datos.get(destino) not in (None, ""):
                continue
            for nombre in alias:
                if datos.get(nombre) not in (None, ""):
                    datos[destino] = datos[nombre]
                    break

        if datos.get("concepto") in (None, ""):
            datos["concepto"] = "Comprobante sin concepto"
        if datos.get("rol") not in ("ingreso", "gasto"):
            datos["rol"] = "ingreso"
        if datos.get("rol") == "gasto":
            # Una compra no aporta ingreso bruto: su base vive en el gasto deducible.
            datos["base_ingreso"] = 0
        if datos.get("moneda") in (None, ""):
            datos["moneda"] = "COP"
        for campo in ("base_ingreso", "gasto_deducible", "retencion", "ahorro", "total_neto"):
            if datos.get(campo) in (None, ""):
                datos[campo] = 0.0
        return datos


class ExportacionRentaRequest(BaseModel):
    """Cuerpo de POST /api/exportar_renta: el historial de la sesión."""

    movimientos: list[MovimientoRenta] = Field(
        default_factory=list,
        max_length=500,
        description="Comprobantes ya calculados por el motor; se envían sólo desde el navegador.",
    )
    contribuyente: str | None = Field(default=None, max_length=200)
    nit: str | None = Field(default=None, max_length=40)
    anio_gravable: int | None = Field(default=None, ge=2000, le=2100)

    @model_validator(mode="before")
    @classmethod
    def _aceptar_lista_o_alias(cls, valor: Any) -> Any:
        """Permite enviar la lista sola o bajo ``historial``/``calculos``."""
        if isinstance(valor, list):
            return {"movimientos": valor}
        if isinstance(valor, dict) and "movimientos" not in valor:
            for alias in ("historial", "calculos", "comprobantes"):
                if isinstance(valor.get(alias), list):
                    datos = dict(valor)
                    datos["movimientos"] = datos[alias]
                    return datos
        return valor



class RespuestaSalud(BaseModel):
    status: Literal["ok"] = "ok"
    servicio: str
    version: str
    entorno: str
    trazas: bool = True
    simulador: bool = True


class ProblemDetails(BaseModel):
    """Cuerpo de error RFC 7807 devuelto por los manejadores de excepciones."""

    type: str
    title: str
    status: int
    detail: str
    instance: str
    codigo: str
    contexto: dict[str, Any] | None = None
