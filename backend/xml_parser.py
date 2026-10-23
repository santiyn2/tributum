"""Parser de facturas electrónicas colombianas (DIAN · UBL 2.1).

Formatos soportados por detección automática:
- ``UBL_DIAN``: factura electrónica de venta y notas del anexo técnico de la DIAN
  (``cac:AccountingSupplierParty``, ``cbc:PayableAmount``, ``cbc:UBLVersionID``).
- ``GENERICO``: cualquier XML con etiquetas reconocibles por nombre (``nit``, ``base``, ``iva``, ``total``).

La búsqueda de etiquetas se hace por nombre local (sin prefijo de namespace, sin
distinguir mayúsculas ni separadores), por lo que un mismo extractor cubre
``BaseImponible``, ``base_imponible`` o ``cac:TaxExclusiveAmount``.
"""

from __future__ import annotations

import html.entities
import logging
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Callable, Iterable, Iterator
from xml.etree import ElementTree

from errors import ComprobanteNoSoportadoError, SolicitudInvalidaError, XmlMalFormadoError

logger = logging.getLogger(__name__)

PATRON_NOMBRE = re.compile(r"[^a-z0-9]")
SIMBOLOS_MONETARIOS = ("cop", "usd", "u$s", "s/.", "us$", "$", "€")

FORMATO_UBL = "UBL_DIAN"
FORMATO_GENERICO = "GENERICO"

ETIQUETAS_UBL_CLAVE = frozenset(
    {"accountingsupplierparty", "legalmonetarytotal", "taxtotal", "payableamount", "ublversionid"}
)

TIPOS_COMPROBANTE_UBL: dict[str, str] = {
    "invoice": "Factura electrónica de venta",
    "creditnote": "Nota crédito electrónica",
    "debitnote": "Nota débito electrónica",
}

LIMITE_CONCEPTO = 200
TOLERANCIA_CUADRE = Decimal("0.05")


@dataclass(frozen=True)
class FacturaParseada:
    """Datos normalizados extraídos de una factura, sin importar su formato."""

    emisor_nit: str | None
    concepto: str | None
    base_gravable: float
    iva_monto: float
    total: float
    formato: str
    tipo_comprobante: str | None = None
    version: str | None = None
    numero: str | None = None
    fecha_emision: str | None = None
    cufe: str | None = None
    emisor_razon_social: str | None = None
    moneda: str | None = None
    advertencias: tuple[str, ...] = ()

    def como_dict(self) -> dict[str, Any]:
        """Devuelve exclusivamente las cinco claves del contrato del parser."""
        return {
            "emisor_nit": self.emisor_nit,
            "concepto": self.concepto,
            "base_gravable": self.base_gravable,
            "iva_monto": self.iva_monto,
            "total": self.total,
        }

    def como_dict_completo(self) -> dict[str, Any]:
        """Devuelve el detalle completo, incluyendo metadatos y advertencias."""
        return {
            **self.como_dict(),
            "formato": self.formato,
            "tipo_comprobante": self.tipo_comprobante,
            "version": self.version,
            "numero": self.numero,
            "fecha_emision": self.fecha_emision,
            "cufe": self.cufe,
            "emisor_razon_social": self.emisor_razon_social,
            "moneda": self.moneda,
            "advertencias": list(self.advertencias),
        }


@dataclass
class _Crudo:
    """Valores aún sin normalizar extraídos por cada extractor de formato."""

    emisor_nit: str | None = None
    emisor_razon_social: str | None = None
    concepto: str | None = None
    base: Decimal | None = None
    iva: Decimal | None = None
    total: Decimal | None = None
    moneda: str | None = None
    numero: str | None = None
    fecha: str | None = None
    cufe: str | None = None
    tipo_comprobante: str | None = None
    version: str | None = None
    advertencias: list[str] = field(default_factory=list)


def _norm_moneda(valor: str | None) -> str | None:
    """Normaliza la moneda declarada (``PESOS`` -> ``COP``, ``DOLAR`` -> ``USD``)."""
    if not valor:
        return None
    limpio = valor.strip()
    canonicas = {
        "peso": "COP",
        "pesos": "COP",
        "cop": "COP",
        "colombia": "COP",
        "dolar": "USD",
        "dolares": "USD",
        "usd": "USD",
        "us$": "USD",
        "u$s": "USD",
    }
    return canonicas.get(limpio.lower(), limpio.upper() if limpio.isalpha() else limpio)


def _nombre_local(etiqueta: str) -> str:
    """Normaliza una etiqueta XML: ``{ns}TotalSinImpuestos`` -> ``totalsinimpuestos``."""
    return PATRON_NOMBRE.sub("", etiqueta.rsplit("}", 1)[-1].lower())


def _texto_limpio(nodo: ElementTree.Element | None) -> str | None:
    if nodo is None or nodo.text is None:
        return None
    texto = nodo.text.strip()
    return texto or None


def _recortar(texto: str | None, limite: int = LIMITE_CONCEPTO) -> str | None:
    if texto is None:
        return None
    limpio = re.sub(r"\s+", " ", texto).strip()
    return limpio if len(limpio) <= limite else f"{limpio[: limite - 1]}…"


def _a_decimal(texto: str | None, campo: str) -> Decimal | None:
    """Convierte montos con separadores mixtos (``1.234,56`` / ``1,234.56``) a Decimal."""
    if texto is None:
        return None
    limpio = texto.strip().replace(" ", "").replace("\u00a0", "")
    for simbolo in SIMBOLOS_MONETARIOS:
        limpio = limpio.replace(simbolo, "").replace(simbolo.upper(), "")
    if not limpio:
        return None

    tiene_coma = "," in limpio
    tiene_punto = "." in limpio
    if tiene_coma and tiene_punto:
        if limpio.rfind(",") > limpio.rfind("."):
            limpio = limpio.replace(".", "").replace(",", ".")
        else:
            limpio = limpio.replace(",", "")
    elif tiene_coma:
        parte_decimal = limpio.rsplit(",", 1)[1]
        limpio = limpio.replace(",", ".") if len(parte_decimal) in (1, 2) else limpio.replace(",", "")
    elif tiene_punto and re.fullmatch(r"\d{1,3}(?:\.\d{3})+", limpio):
        # "2.000.000" o "2.000" al estilo colombiano: los puntos son separadores de miles.
        limpio = limpio.replace(".", "")

    try:
        valor = Decimal(limpio)
    except InvalidOperation as exc:
        raise XmlMalFormadoError(
            f"El campo '{campo}' no contiene un valor numérico válido.",
            contexto={"campo": campo, "valor_recibido": texto[:32]},
        ) from exc

    if not valor.is_finite():
        raise XmlMalFormadoError(
            f"El campo '{campo}' contiene un valor no finito.",
            contexto={"campo": campo},
        )
    return valor


class _IndiceXml:
    """Índice de un árbol XML por nombre local de etiqueta y profundidad."""

    def __init__(self, raiz: ElementTree.Element) -> None:
        self.raiz = raiz
        self._profundidad: dict[ElementTree.Element, int] = {}
        self._por_nombre: dict[str, list[ElementTree.Element]] = {}

        pendientes: list[tuple[ElementTree.Element, int]] = [(raiz, 0)]
        while pendientes:
            nodo, nivel = pendientes.pop()
            self._profundidad[nodo] = nivel
            self._por_nombre.setdefault(_nombre_local(nodo.tag), []).append(nodo)
            for hijo in nodo:
                pendientes.append((hijo, nivel + 1))

    def contiene(self, nombre: str) -> bool:
        return nombre in self._por_nombre

    def nodos(self, nombres: str | Iterable[str]) -> list[ElementTree.Element]:
        """Nodos con esos nombres, ordenados de menor a mayor profundidad."""
        lista = [nombres] if isinstance(nombres, str) else list(nombres)
        encontrados: list[ElementTree.Element] = []
        for nombre in lista:
            encontrados.extend(self._por_nombre.get(nombre, []))
        return sorted(encontrados, key=lambda nodo: self._profundidad.get(nodo, 0))

    def texto(self, *nombres: str) -> str | None:
        """Primer texto no vacío siguiendo el orden de prioridad de los nombres."""
        for nombre in nombres:
            for nodo in self.nodos(nombre):
                texto = _texto_limpio(nodo)
                if texto:
                    return texto
        return None

    def textos(self, *nombres: str) -> list[str]:
        valores: list[str] = []
        for nombre in nombres:
            for nodo in self.nodos(nombre):
                texto = _texto_limpio(nodo)
                if texto:
                    valores.append(texto)
        return valores

    def atributo(self, nombre_nodo: str, atributo: str) -> str | None:
        for nodo in self.nodos(nombre_nodo):
            valor = nodo.attrib.get(atributo)
            if valor and valor.strip():
                return valor.strip()
        return None


def _texto_hijo(nodo: ElementTree.Element | None, nombre: str) -> str | None:
    if nodo is None:
        return None
    buscado = _nombre_local(nombre)
    for hijo in nodo:
        if _nombre_local(hijo.tag) == buscado:
            texto = _texto_limpio(hijo)
            if texto:
                return texto
    return None


def _concepto_desde_detalles(indice: _IndiceXml, nombre_detalle: str = "detalle") -> str | None:
    descripciones: list[str] = []
    for detalle in indice.nodos(nombre_detalle):
        texto = _texto_hijo(detalle, "descripcion") or _texto_hijo(detalle, "name")
        if texto:
            descripciones.append(texto)
    if not descripciones:
        return None
    return _recortar("; ".join(descripciones[:3]))


def _detectar_formato(raiz: ElementTree.Element, indice: _IndiceXml) -> str:
    """Distingue una factura electrónica de la DIAN (UBL 2.1) de un XML genérico."""
    nombre_raiz = _nombre_local(raiz.tag)
    if nombre_raiz in TIPOS_COMPROBANTE_UBL or any(
        indice.contiene(etiqueta) for etiqueta in ETIQUETAS_UBL_CLAVE
    ):
        return FORMATO_UBL
    return FORMATO_GENERICO


def _version_ubl(indice: _IndiceXml) -> str | None:
    """Anexo técnico declarado en el documento (``cbc:UBLVersionID`` = ``UBL 2.1``)."""
    return _recortar(indice.texto("ublversionid", "customizationid"), 40)


def _iva_ubl(indice: _IndiceXml) -> Decimal | None:
    """IVA del comprobante UBL: suma los ``TaxSubtotal`` cuyo esquema sea IVA (``01``).

    Una factura puede traer varios ``cac:TaxTotal`` (IVA, INC, ICA…). Quedarse con el primer
    ``TaxAmount`` sumaría el impuesto equivocado, así que se prioriza el desglose por esquema
    y sólo si no existe se usa el total de impuestos declarado.
    """
    for nodo_total in indice.nodos("taxtotal"):
        subtotales = _IndiceXml(nodo_total)
        suma = Decimal("0")
        encontrados = 0
        for subtotal in subtotales.nodos("taxsubtotal"):
            detalle = _IndiceXml(subtotal)
            esquema = (detalle.texto("id") or "").strip()
            nombre = (detalle.texto("name") or "").strip().upper()
            if esquema != "01" and "IVA" not in nombre:
                continue
            valor = _a_decimal(detalle.texto("taxamount"), "cac:TaxSubtotal/cbc:TaxAmount")
            if valor is None:
                continue
            suma += valor
            encontrados += 1
        if encontrados:
            return suma

    for nodo_total in indice.nodos("taxtotal"):
        valor = _texto_hijo(nodo_total, "taxamount")
        if valor:
            return _a_decimal(valor, "cac:TaxTotal/cbc:TaxAmount")
    texto = indice.texto("taxamount")
    return _a_decimal(texto, "cbc:TaxAmount") if texto else None


def _extraer_ubl(indice: _IndiceXml, raiz: ElementTree.Element) -> _Crudo:
    """Extrae una factura electrónica de venta de la DIAN (UBL 2.1)."""
    tipo = TIPOS_COMPROBANTE_UBL.get(_nombre_local(raiz.tag))
    emisor_nit: str | None = None
    emisor_razon_social: str | None = None
    proveedor = indice.nodos("accountingsupplierparty")
    if proveedor:
        sub_indice = _IndiceXml(proveedor[0])
        emisor_nit = sub_indice.texto("companyid", "id")
        emisor_razon_social = sub_indice.texto("registrationname", "name", "partyname")

    total_iva = _iva_ubl(indice)

    crudo = _Crudo(
        emisor_nit=emisor_nit or indice.texto("companyid", "nit", "emisornit"),
        emisor_razon_social=emisor_razon_social or indice.texto("razonsocial"),
        concepto=_concepto_desde_detalles(indice, "invoiceline")
        or _concepto_desde_detalles(indice, "creditnoteline")
        or _concepto_desde_detalles(indice, "debitnoteline")
        or _recortar(indice.texto("description", "note")),
        base=_a_decimal(
            indice.texto("lineextensionamount", "taxexclusiveamount", "taxableamount"),
            "cbc:LineExtensionAmount",
        ),
        iva=total_iva,
        total=_a_decimal(
            indice.texto("payableamount", "taxinclusiveamount", "grandtotalamount"),
            "cbc:PayableAmount",
        ),
        moneda=indice.texto("documentcurrencycode")
        or indice.atributo("legalmonetarytotal", "currencyID"),
        numero=_texto_hijo(raiz, "id") or indice.texto("id"),
        fecha=indice.texto("issuedate", "issuedatetime", "fechaemision"),
        cufe=indice.texto("uuid", "cufe", "claveacceso"),
        tipo_comprobante=tipo,
        version=_version_ubl(indice),
        advertencias=[],
    )
    return crudo


def _extraer_generico(indice: _IndiceXml, raiz: ElementTree.Element) -> _Crudo:
    """Extractor de respaldo para XML que no siguen el anexo técnico de la DIAN."""
    tipo = TIPOS_COMPROBANTE_UBL.get(_nombre_local(raiz.tag))
    return _Crudo(
        emisor_nit=indice.texto("emisornit", "nit", "nitemisor", "companyid"),
        emisor_razon_social=indice.texto(
            "emisorrazonsocial", "razonsocial", "nombreemisor", "registrationname", "nombre"
        ),
        concepto=_recortar(
            indice.texto("concepto", "descripcion", "detalle", "glosa", "motivo", "description")
        ),
        base=_a_decimal(
            indice.texto(
                "basegravable", "baseimponible", "subtotal", "base",
                "lineextensionamount", "taxexclusiveamount",
            ),
            "base_gravable",
        ),
        iva=_a_decimal(indice.texto("ivamonto", "iva", "valoriva", "importeiva", "igv", "taxamount"), "iva"),
        total=_a_decimal(
            indice.texto(
                "total", "importetotal", "totalfactura", "montototal",
                "payableamount", "taxinclusiveamount", "grandtotalamount",
            ),
            "total",
        ),
        moneda=indice.texto("moneda", "documentcurrencycode", "currency"),
        numero=_texto_hijo(raiz, "numero") or _texto_hijo(raiz, "id") or indice.texto("numero", "id"),
        fecha=indice.texto("fechaemision", "fecha", "issuedate", "issuedatetime"),
        cufe=indice.texto("cufe", "uuid", "claveacceso"),
        tipo_comprobante=tipo,
        version=_version_ubl(indice),
        advertencias=["Formato XML no reconocido como UBL 2.1 de la DIAN: se aplicó extracción genérica."],
    )


_EXTRACTORES: dict[str, Callable[[_IndiceXml, ElementTree.Element], _Crudo]] = {
    FORMATO_UBL: _extraer_ubl,
    FORMATO_GENERICO: _extraer_generico,
}


_PATRON_ENTIDAD = re.compile(r"&(#\d+|#x[0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]*);")
_PATRON_CARACTERES_INVALIDOS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")
_PATRON_DECLARACION_XML = re.compile(r"^\s*<\?xml[^>]*\?>", re.IGNORECASE)
_ENTIDADES_XML = frozenset({"amp", "lt", "gt", "apos", "quot"})


def _preparar_xml(xml_content: str) -> str:
    if not isinstance(xml_content, str) or not xml_content.strip():
        raise SolicitudInvalidaError("El contenido XML está vacío o no es una cadena de texto.")

    contenido = xml_content.lstrip("\ufeff").strip()
    minusculas = contenido.lower()
    if "<!doctype" in minusculas or "<!entity" in minusculas:
        raise XmlMalFormadoError(
            "El XML contiene declaraciones DOCTYPE/ENTITY, no permitidas por seguridad.",
            contexto={"motivo": "posible ataque de expansión de entidades"},
        )
    # El contenido ya viene decodificado a texto: la declaración de encoding no aporta y
    # puede contradecir la cadena si el proveedor etiquetó mal el archivo.
    return _PATRON_DECLARACION_XML.sub("", contenido, count=1).strip()


def _tokens_xml(contenido: str) -> Iterator[tuple[str, str]]:
    """Tokeniza XML de forma tolerante, respetando comillas, comentarios y CDATA."""
    indice, total = 0, len(contenido)
    while indice < total:
        inicio = contenido.find("<", indice)
        if inicio < 0:
            yield ("texto", contenido[indice:])
            return
        if inicio > indice:
            yield ("texto", contenido[indice:inicio])

        if contenido.startswith("<!--", inicio):
            fin = contenido.find("-->", inicio + 4)
            if fin < 0:
                yield ("texto", contenido[inicio:])
                return
            yield ("especial", contenido[inicio : fin + 3])
            indice = fin + 3
            continue

        if contenido.startswith("<![CDATA[", inicio):
            fin = contenido.find("]]>", inicio + 9)
            if fin < 0:
                yield ("texto", contenido[inicio:])
                return
            yield ("especial", contenido[inicio : fin + 3])
            indice = fin + 3
            continue

        if contenido.startswith("<?", inicio):
            fin = contenido.find("?>", inicio + 2)
            if fin < 0:
                yield ("texto", contenido[inicio:])
                return
            yield ("especial", contenido[inicio : fin + 2])
            indice = fin + 2
            continue

        fin = inicio + 1
        comilla: str | None = None
        while fin < total:
            caracter = contenido[fin]
            if comilla:
                if caracter == comilla:
                    comilla = None
            elif caracter in "\"'":
                comilla = caracter
            elif caracter == ">":
                break
            fin += 1
        if fin >= total:
            yield ("texto", contenido[inicio:])
            return
        yield ("etiqueta", contenido[inicio : fin + 1])
        indice = fin + 1


def _sanear_entidades(contenido: str) -> tuple[str, list[str]]:
    """Convierte entidades HTML a numéricas y escapa los ``&`` sueltos."""
    avisos: list[str] = []

    def reemplazar(coincidencia: re.Match[str]) -> str:
        entidad = coincidencia.group(1)
        if entidad in _ENTIDADES_XML or entidad.startswith("#"):
            return coincidencia.group(0)
        punto = html.entities.name2codepoint.get(entidad)
        if punto is None:
            avisos.append(f"se escapó la entidad desconocida &{entidad};")
            return f"&amp;{entidad};"
        avisos.append(f"se normalizó la entidad HTML &{entidad};")
        return f"&#{punto};"

    saneado = _PATRON_ENTIDAD.sub(reemplazar, contenido)
    antes = saneado
    saneado = re.sub(r"&(?!#\d+;|#x[0-9A-Fa-f]+;|[A-Za-z][A-Za-z0-9]*;)", "&amp;", saneado)
    if saneado != antes:
        avisos.append("se escaparon ampersands sin entidad válida")
    return saneado, avisos


def _reparar_balance(contenido: str) -> tuple[str, list[str]]:
    """Cierra etiquetas desbalanceadas y descarta cierres huérfanos.

    Los proveedores suelen emitir ``</cbc:id>`` para abrir ``<cbc:ID>`` o dejar una
    etiqueta sin cerrar. ElementTree aborta con ``mismatched tag``; aquí se reconstruye
    una versión balanceada conservando los nombres originales de apertura.
    """
    salida: list[str] = []
    pila: list[str] = []
    avisos: list[str] = []
    raices = 0

    for tipo, bruto in _tokens_xml(contenido):
        if tipo != "etiqueta":
            salida.append(bruto)
            continue

        interior = bruto[1:-1].strip()
        if not interior or interior.startswith(("!", "?")):
            salida.append(bruto)
            continue

        if interior.startswith("/"):
            nombre = interior[1:].strip().split()[0] if interior[1:].strip() else ""
            if not nombre:
                avisos.append("se descartó una etiqueta de cierre vacía")
                continue
            posicion = next(
                (pos for pos in range(len(pila) - 1, -1, -1) if pila[pos].casefold() == nombre.casefold()),
                None,
            )
            if posicion is None:
                avisos.append(f"se descartó el cierre huérfano </{nombre}>")
                continue
            for abierta in reversed(pila[posicion + 1 :]):
                salida.append(f"</{abierta}>")
                avisos.append(f"se cerró automáticamente <{abierta}>")
            if pila[posicion] != nombre:
                avisos.append(f"se corrigió el cierre </{nombre}> como </{pila[posicion]}>")
            salida.append(f"</{pila[posicion]}>")
            del pila[posicion:]
            continue

        autocierre = interior.endswith("/")
        cuerpo = interior[:-1].strip() if autocierre else interior
        nombre = cuerpo.split()[0] if cuerpo else ""
        if not nombre:
            avisos.append("se descartó una etiqueta de apertura vacía")
            continue
        if not pila:
            raices += 1
        salida.append(bruto)
        if not autocierre:
            pila.append(nombre)

    for abierta in reversed(pila):
        salida.append(f"</{abierta}>")
        avisos.append(f"se cerró automáticamente <{abierta}> al final del documento")

    reparado = "".join(salida)
    if raices > 1:
        # Un documento con varios elementos raíz no es XML válido. Se envuelve para poder
        # leerlo, replicando las declaraciones xmlns del documento original en el wrapper.
        declaraciones = " ".join(
            re.findall(r'xmlns(?::[A-Za-z_][\w.-]*)?="[^"]*"', contenido)
        )
        atributos = f" {declaraciones}" if declaraciones else ""
        reparado = f"<reparado{atributos}>{reparado}</reparado>"
        avisos.append(f"se envolvieron {raices} elementos raíz en <reparado>")
    return reparado, avisos


def _inyectar_namespaces(contenido: str) -> tuple[str, list[str]]:
    """Declara los prefijos usados pero no declarados (proveedores con XML incompleto)."""
    usados: set[str] = set()
    for tipo, bruto in _tokens_xml(contenido):
        if tipo != "etiqueta":
            continue
        interior = bruto[1:-1].strip()
        if not interior or interior.startswith(("!", "?")):
            continue
        if interior.startswith("/"):
            interior = interior[1:]
        for coincidencia in re.finditer(r"(?:^|\s)([A-Za-z_][\w.-]*):", interior):
            usados.add(coincidencia.group(1))

    declarados = set(re.findall(r"xmlns:([A-Za-z_][\w.-]*)\s*=", contenido))
    faltantes = sorted(usados - declarados - {"xml", "xmlns"})
    if not faltantes:
        return contenido, []

    raiz = re.search(r"<(?![!?/])([A-Za-z_][\w:.\-]*)", contenido)
    if not raiz:
        return contenido, []
    declaraciones = "".join(f' xmlns:{prefijo}="urn:reparado:{prefijo}"' for prefijo in faltantes)
    reparado = contenido[: raiz.end()] + declaraciones + contenido[raiz.end() :]
    return reparado, [f"se declararon los prefijos ausentes: {', '.join(faltantes)}"]


def _reparar_xml(contenido: str) -> tuple[str, list[str]]:
    """Aplica las reparaciones tolerantes en orden y devuelve el detalle de los cambios."""
    avisos: list[str] = []
    limpio = _PATRON_CARACTERES_INVALIDOS.sub("", contenido)
    if limpio != contenido:
        avisos.append("se eliminaron caracteres de control inválidos")
    limpio, avisos_entidades = _sanear_entidades(limpio)
    avisos.extend(avisos_entidades)
    limpio, avisos_balance = _reparar_balance(limpio)
    avisos.extend(avisos_balance)
    limpio, avisos_namespaces = _inyectar_namespaces(limpio)
    avisos.extend(avisos_namespaces)
    return limpio, avisos


def _parsear_xml(contenido: str) -> tuple[ElementTree.Element, list[str]]:
    """Parsea el XML; ante una variación de proveedor intenta una reparación tolerante."""
    try:
        return ElementTree.fromstring(contenido), []
    except ElementTree.ParseError as error_original:
        detalle_original = str(error_original)

    reparado, avisos = _reparar_xml(contenido)
    try:
        raiz = ElementTree.fromstring(reparado)
    except ElementTree.ParseError as error_reparacion:
        raise XmlMalFormadoError(
            f"El XML no pudo interpretarse: {detalle_original}. La reparación automática "
            f"tampoco fue suficiente: {error_reparacion}.",
            contexto={
                "detalle_parseo": detalle_original,
                "detalle_reparacion": str(error_reparacion),
            },
        ) from error_reparacion

    resumen = "; ".join(avisos[:6]) + ("; …" if len(avisos) > 6 else "")
    advertencia = (
        "El XML presentó variaciones del proveedor (etiquetas desbalanceadas, entidades o "
        f"prefijos) y se reparó automáticamente para poder leerlo: {resumen}. "
        "Verifica el documento original con tu proveedor."
    )
    logger.warning("XML reparado automáticamente: %s", resumen)
    return raiz, [advertencia]


def _ensamblar(crudo: _Crudo, formato: str) -> FacturaParseada:
    advertencias = list(crudo.advertencias)
    base, iva, total = crudo.base, crudo.iva, crudo.total

    if base is None and total is not None and iva is not None:
        base = total - iva
        advertencias.append("No se declaró la base imponible: se dedujo como total - IVA.")
    if base is None and total is not None:
        base = total
        advertencias.append("No se declaró la base imponible ni el IVA: se asumió base = total.")
    if iva is None:
        iva = Decimal("0")
        if base:
            advertencias.append("No se declaró IVA en el comprobante.")
    if total is None and base is not None:
        total = base + iva
        advertencias.append("No se declaró el total: se calculó como base + IVA.")

    if base is None or total is None:
        raise ComprobanteNoSoportadoError(
            "No fue posible determinar la base gravable ni el total del documento. "
            "Verifica que sea una factura electrónica de venta de la DIAN (UBL 2.1) o adjunta el XML completo.",
            contexto={"formato_detectado": formato, "tipo_comprobante": crudo.tipo_comprobante},
        )

    if base + iva != total and abs((base + iva) - total) > TOLERANCIA_CUADRE:
        advertencias.append(
            f"Los valores no cuadran: base + IVA = {base + iva} frente a un total declarado de {total}."
        )

    return FacturaParseada(
        emisor_nit=crudo.emisor_nit,
        concepto=_recortar(crudo.concepto),
        base_gravable=float(base.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        iva_monto=float(iva.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        total=float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        formato=formato,
        tipo_comprobante=crudo.tipo_comprobante,
        version=crudo.version,
        numero=crudo.numero,
        fecha_emision=crudo.fecha,
        cufe=crudo.cufe,
        emisor_razon_social=_recortar(crudo.emisor_razon_social),
        moneda=_norm_moneda(crudo.moneda),
        advertencias=tuple(advertencias),
    )


def parsear_factura(xml_content: str) -> FacturaParseada:
    """Interpreta una factura XML y devuelve el detalle completo normalizado."""
    contenido = _preparar_xml(xml_content)
    raiz, advertencias_parseo = _parsear_xml(contenido)
    indice = _IndiceXml(raiz)
    formato = _detectar_formato(raiz, indice)

    logger.info(
        "Factura recibida formato=%s raiz=%s nodos=%d",
        formato,
        _nombre_local(raiz.tag),
        len(indice.nodos(_nombre_local(raiz.tag))),
    )
    crudo = _EXTRACTORES[formato](indice, raiz)
    crudo.advertencias.extend(advertencias_parseo)
    factura = _ensamblar(crudo, formato)
    logger.debug(
        "Factura parseada nit=%s base=%s iva=%s total=%s advertencias=%s",
        factura.emisor_nit,
        factura.base_gravable,
        factura.iva_monto,
        factura.total,
        factura.advertencias,
    )
    return factura


def parsear_factura_xml(xml_content: str) -> dict[str, Any]:
    """Extrae ``emisor_nit``, ``concepto``, ``base_gravable``, ``iva_monto`` y ``total``."""
    return parsear_factura(xml_content).como_dict()
