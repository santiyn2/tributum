"use strict";

/* ==========================================================================
 * Agente Tributario · frontend del demo
 * - Envío por FormData (factura XML o nota de voz + mensaje) al backend FastAPI.
 * - Grabación de voz con MediaRecorder → Blob → se adjunta en el campo "archivo".
 * - "Caja de cristal": pipeline de etapas visible mientras responde el servidor.
 * - Respuesta en tres bloques: A) Análisis legal · B) Matemática · C) Alertas.
 * ========================================================================== */

const API_URL = "/api/consultar_agente";
const SALUD_URL = "/api/salud";
const MAX_XML_BYTES = 2 * 1024 * 1024;
const MAX_AUDIO_BYTES = 25 * 1024 * 1024;
const DURACION_MAX_GRABACION_MS = 60000;
const PISTA_POR_DEFECTO =
  "XML 2 MB · varios XML o ZIP → tablero anual · audio 25 MB · multipart/form-data a /api/consultar_agente";

/* Formatos que puede producir MediaRecorder y que el backend acepta (Groq Whisper).
 * Se elige el primero soportado por el navegador; la extensión acompaña al MIME porque
 * Groq detecta el formato por el sufijo del nombre de archivo. */
const FORMATOS_GRABACION = [
  { mime: "audio/ogg;codecs=opus", extension: "ogg" },
  { mime: "audio/webm;codecs=opus", extension: "webm" },
  { mime: "audio/webm", extension: "webm" },
  { mime: "audio/mp4", extension: "m4a" },
  { mime: "audio/wav", extension: "wav" },
];

const EXTENSIONES_AUDIO = [".mp3", ".wav", ".m4a", ".ogg", ".webm", ".mp4", ".mpeg", ".mpga", ".opus", ".flac"];

/* Latencia simulada del demo: el backend real responde en milisegundos, así que
 * esperamos este mínimo para que el pipeline sea visible. Ponlo en 0 para verlo al instante. */
const LATENCIA_SIMULADA_MS = 7500;
/* Cada etapa dura 2 s; la última se queda activa el resto hasta completar ~7,5 s (pitch: se lee cada fase). */
const DURACION_ETAPA_MS = 2000;

/* Acelerón de la barra de la Caja de Cristal: avanza despacio y, al acercarse al cierre
 * (fracción TURBO_INICIO del tiempo total), sube de golpe para dar sensación de velocidad. */
const TURBO_INICIO = 0.74;

/* Funciones opcionales del backend. Se activan solo si /api/salud las anuncia
 * ("trazas": true, "simulador": true); sin ellas el frontend usa su modo local. */
const TRAZAS_URL = "/api/trazas";
const SIMULAR_URL = "/api/simular";
const EXPORTAR_RENTA_URL = "/api/exportar_renta";
const MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
const TEXTO_BOTON_EXCEL = "Descargar Declaración Excel";
const MAX_HISTORIAL = 500;
let backendTrazas = false;
let backendSimulador = false;

/* Carga por lotes (varios XML o un ZIP). */
const MAX_ZIP_BYTES = 25 * 1024 * 1024;
const MAX_LOTE = 60;
const CONCURRENCIA_LOTE = 3;

/* UVT 2025 (Resolución DIAN 000193 de 2024) y sanción mínima (Art. 639 ET: 10 UVT). */
const UVT_2025 = 49799;
const SANCION_MINIMA_UVT = 10;

const TEXTO_ADJUNTAR = "Subir XML o ZIP";
const CLAVE_AHORRO = "tributun:ahorro";
const CLAVE_NIT = "tributun:nit";

/* Privacidad primero: al evaluar script.js se borran las claves heredadas de
 * ahorro/historial. La purga se repite en limpiarSesionFinanciera() (arranque y
 * botón «reiniciar») para cubrir restauraciones desde bfcache. */
limpiarAlmacenFinanciero();

/* Etapas del pipeline visible ("caja de cristal"). La primera cambia si el usuario dicta
 * una nota de voz en vez de adjuntar el XML de la factura electrónica. */
const ETAPAS = [
  { ms: 0, clave: "parseo", icono: "file-code", texto: "Parseando factura electrónica DIAN · UBL 2.1…" },
  { ms: 2000, clave: "clasificacion", icono: "sparkle", texto: "Interpretando con Gemini 2.5 Flash…" },
  { ms: 4000, clave: "rag", icono: "magnifying-glass", texto: "Consultando RAG Legal · Arts. 107 y 383 ET…" },
  { ms: 6000, clave: "motor", icono: "calculator", texto: "Ejecutando Motor Determinista en COP…" },
];

const ETAPAS_AUDIO = [
  { ms: 0, clave: "transcripcion", icono: "microphone", texto: "Transcribiendo la nota de voz (Groq Whisper)…" },
  { ms: 2000, clave: "clasificacion", icono: "sparkle", texto: "Interpretando con Gemini 2.5 Flash…" },
  { ms: 4000, clave: "rag", icono: "magnifying-glass", texto: "Consultando RAG Legal · Arts. 107 y 383 ET…" },
  { ms: 6000, clave: "motor", icono: "calculator", texto: "Ejecutando Motor Determinista en COP…" },
];

/* Etapas cuando la consulta va solo en texto: no hay XML que parsear ni audio que transcribir. */
const ETAPAS_TEXTO = [
  { ms: 0, clave: "clasificacion", icono: "sparkle", texto: "Interpretando con Gemini 2.5 Flash…" },
  { ms: 2000, clave: "rag", icono: "magnifying-glass", texto: "Consultando RAG Legal · Arts. 107 y 383 ET…" },
  { ms: 4000, clave: "motor", icono: "calculator", texto: "Ejecutando Motor Determinista en COP…" },
  { ms: 6000, clave: "calculo", icono: "check-circle", texto: "Consolidando el cálculo final…" },
];

/* Chips de consulta rápida. El texto usa cifras en palabras porque montos.py las extrae
 * sin ambigüedad; el XML sale de /static y el audio de /static si el ponente dejó uno. */
const CONSULTA_RAPIDA_TEXTO =
  "Facturé 8 millones de pesos por desarrollo de software y compré equipos de cómputo por 2 millones";
const TRANSCRIPCION_DEMO =
  "Facturé 8 millones de pesos por servicios de desarrollo de software y compré equipos por 2 millones";
const XML_DEMO = {
  ruta: "/static/ejemplo_factura_ubl.xml",
  nombre: "factura_ubl_dian.xml",
  tipo: "application/xml",
};
const AUDIO_DEMO = {
  ruta: "/static/nota_de_voz_demo.mp3",
  nombre: "nota_de_voz_demo.mp3",
  tipo: "audio/mpeg",
};

/* Etapas del escáner de recibos físicos (visión simulada en el cliente). */
const ETAPAS_ESCANEO = [
  { ms: 0, clave: "ocr", icono: "camera", texto: "Extrayendo datos con Visión (OCR)…" },
  { ms: 2000, clave: "reconstruccion", icono: "receipt", texto: "Reconstruyendo el recibo como factura electrónica…" },
  { ms: 4000, clave: "clasificacion", icono: "sparkle", texto: "Interpretando con Gemini 2.5 Flash…" },
  { ms: 6000, clave: "calculo", icono: "calculator", texto: "Calculando base gravable e IVA…" },
];

/* Bitácora de la Caja de Cristal: líneas [etiqueta, texto] que se van escribiendo mientras
 * cada etapa está activa. Son ilustrativas del trabajo que hace el pipeline (el backend no
 * emite trazas en vivo); usan datos reales de la consulta: archivo, tamaño y longitud. */
function contextoLog() {
  const archivo = adjunto
    ? adjunto.archivo
    : inputEscaneo && inputEscaneo.files && inputEscaneo.files[0]
      ? inputEscaneo.files[0]
      : null;
  return { archivo, mensaje: textoUltimaConsulta || "", exportacion };
}

const LOGS_ETAPA = {
  parseo: (c) => [
    ["UBL", c.archivo ? `abrir ${recortar(c.archivo.name, 28)} · ${bytesLegibles(c.archivo.size)}` : "abrir comprobante XML"],
    ["UBL", "detectar espacio de nombres Invoice-2 · UBL 2.1"],
    ["UBL", "extraer cbc:ID · cbc:UUID · emisor · totales"],
    ["UBL", "verificar NIT del emisor · dígito de verificación (módulo 11)"],
    ["UBL", "validar estructura del CUFE · SHA-384 · 96 hex"],
  ],
  transcripcion: (c) => [
    ["STT", c.archivo ? `subir ${recortar(c.archivo.name, 28)} · ${bytesLegibles(c.archivo.size)}` : "subir nota de voz"],
    ["STT", "enviar audio a Groq Whisper"],
    ["STT", "decodificar señal · detectar idioma (es)"],
    ["STT", "texto transcrito → entra al pipeline"],
  ],
  interpretacion: (c) => [
    ["NLP", `leer consulta · ${c.mensaje.length} caracteres`],
    ["NLP", "normalizar cifras en palabras (montos.py)"],
    ["NLP", "separar ingreso facturado y gasto declarado"],
    ["NLP", "sin comprobante adjunto: no hay IVA que auditar"],
  ],
  ocr: (c) => [
    ["OCR", c.archivo ? `leer ${recortar(c.archivo.name, 28)} · ${bytesLegibles(c.archivo.size)}` : "leer imagen del recibo"],
    ["OCR", "detectar regiones de texto y totales"],
    ["OCR", "extraer emisor · NIT · concepto · base · IVA"],
  ],
  reconstruccion: () => [
    ["UBL", "armar Invoice UBL 2.1 con los datos leídos"],
    ["UBL", "asignar número, fecha de emisión y CUFE"],
    ["UBL", "serializar XML y adjuntarlo al FormData"],
  ],
  clasificacion: () => [
    ["LLM", "armar prompt de clasificación semántica"],
    ["LLM", "consultar modelo · tipo de concepto y rol"],
    ["LLM", "validar JSON de respuesta contra el esquema"],
    ["LLM", "descartar cifras del modelo: la IA no calcula"],
  ],
  rag: () => [
    ["RAG", "vectorizar la consulta · 384 dimensiones"],
    ["RAG", "buscar en el índice del Estatuto Tributario"],
    ["RAG", "Art. 107 ET · relación de causalidad · similitud alta"],
    ["RAG", "Art. 383 ET · retención en la fuente"],
    ["RAG", "ordenar fragmentos por similitud coseno"],
  ],
  motor: (c) => [
    ["TAX", "tax_engine.py · cargar tarifas vigentes"],
    c.exportacion
      ? ["TAX", "régimen exportación de servicios · IVA exento (Art. 481 ET)"]
      : ["TAX", "retención = base × tasa del concepto"],
    ["TAX", "ahorro = gasto deducible × tasa marginal"],
    ["TAX", "neto = base − retención · aritmética decimal"],
    ["TAX", "auditar cuadre de montos y evaluar radar DIAN"],
  ],
  calculo: () => [
    ["TAX", "calcular base gravable del recibo"],
    ["TAX", "calcular IVA descontable (Art. 485 ET)"],
    ["TAX", "cuadrar base + IVA = total pagado"],
  ],
};


/* -------------------------------------------------------------------------- */
/* Visión simulada: recibos que el escáner puede "leer". NO hay OCR real en el */
/* backend: el cliente reconstruye el recibo como XML UBL 2.1 y lo envía para  */
/* que el motor determinista calcule de verdad. Elige por nombre de archivo    */
/* (p. ej. "monitor.jpg", "viaje.png") o rota entre los tecnológicos.          */
/* -------------------------------------------------------------------------- */
const CATALOGO_ESCANEO = [
  {
    claves: ["monitor", "ultrawide", "pantalla", "display", "equipos", "hardware", "setup"],
    emisor: "TECNOSTORE COLOMBIA SAS",
    nit: "9001234568",
    concepto: "Monitor ultrawide 34 pulgadas y teclado mecánico para desarrollo de software",
    base: 2000000,
    iva: 380000,
    fecha: "2026-03-08",
    numero: "SETP-8800421",
    cufe: "af72a337905c5416d3df042a0d3b56521e06891fd840e6b5bf010fde0acc95c043d8b45a305b1fc6a6efc313a9d56269",
  },
  {
    claves: ["hosting", "servidor", "cloud", "nube", "internet", "dominio", "saas"],
    emisor: "CLOUD ANDINA SOLUTIONS SAS",
    nit: "9009876547",
    concepto: "Servicios de cómputo en la nube y hosting para el despliegue del aplicativo",
    base: 560000,
    iva: 106400,
    fecha: "2026-03-05",
    numero: "SETP-9912087",
    cufe: "af72a337905c5416d3df042a0d3b56521e06891fd840e6b5bf010fde0acc95c043d8b45a305b1fc6a6efc313a9d56269",
  },
  {
    claves: ["viaje", "vuelo", "hotel", "turismo", "vacacion", "playa", "cartagena", "personal"],
    emisor: "AGENCIA DE VIAJES CARIBE LTDA",
    nit: "9014552212",
    concepto: "Paquete turístico familiar a Cartagena: gasto personal no deducible",
    base: 2450000,
    iva: 465500,
    fecha: "2026-03-09",
    numero: "SETP-7700311",
    cufe: "af72a337905c5416d3df042a0d3b56521e06891fd840e6b5bf010fde0acc95c043d8b45a305b1fc6a6efc313a9d56269",
  },
];

/* Palabras del mensaje que encienden el radar de auditoría (gastos personales). */
const PALABRAS_RIESGO = [
  "viaje",
  "turismo",
  "turístico",
  "turistica",
  "vacacion",
  "hotel",
  "playa",
  "personal",
  "no deducible",
  "sin factura",
  "ropa",
  "restaurante",
  "supermercado",
  "gimnasio",
  "cine",
  "regalo",
  "mascota",
  "licor",
];

/* TRM de referencia para el Modo Exportador (COP por 1 USD). Cámbiala el día de la demo. */
const TRM_COP_USD = 4050;

const MAX_IMAGEN_BYTES = 8 * 1024 * 1024;
const EXTENSIONES_IMAGEN = [".jpg", ".jpeg", ".png"];

const NIVELES_RIESGO = { verde: 0, ambar: 1, rojo: 2 };

const MONEDA_POR_DEFECTO = "COP";
const ETIQUETAS_CONCEPTO = {
  honorarios: "Honorarios / servicios profesionales",
  servicios_tecnicos: "Servicios técnicos, prediales o mixtos",
};
const ETIQUETAS_FORMATO = {
  UBL_DIAN: "UBL 2.1 · DIAN",
  GENERICO: "XML genérico",
};

/* El peso colombiano no usa centavos; otras divisas sí. */
const formatoCop = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 0 });
const formatoDecimalMoneda = new Intl.NumberFormat("es-CO", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const formatoDecimal = new Intl.NumberFormat("es-CO", { maximumFractionDigits: 2 });

/* ============================== Ayudas de DOM ============================== */

const $ = (id) => document.getElementById(id);

/** Devuelve el primer id que exista en el DOM.
 *  El rediseño renombra ids con frecuencia (p. ej. `sugerencias` → `sugerencias-inicio`):
 *  localizarlos por lista evita que una feature quede muerta por un renombrado. */
function porIds(...ids) {
  for (const id of ids) {
    const nodo = document.getElementById(id);
    if (nodo) return nodo;
  }
  return null;
}

/* Iconos Phosphor: cualquier cadena puede llevar tokens {ph-nombre} (p. ej. "{ph-camera} Recibo").
 * crear() y escribir() los convierten en <i class="ph ph-nombre"> construyendo nodos DOM
 * (nunca innerHTML), así que el texto del usuario o del XML sigue tratándose como texto plano. */
const RE_TOKEN_ICONO = /\{ph-([a-z0-9-]+)\}/g;

function iconoPh(nombre) {
  const icono = document.createElement("i");
  icono.className = `ph ph-${nombre}`;
  icono.setAttribute("aria-hidden", "true");
  return icono;
}

/** Escapa HTML y convierte **negrita** en <strong>. El texto del usuario o del XML nunca se inyecta crudo. */
function formatearMarkdown(texto) {
  const escapado = String(texto)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  return escapado.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
}

function llenarTexto(nodo, texto) {
  const cadena = String(texto);
  if (!cadena.includes("{ph-")) {
    nodo.innerHTML = formatearMarkdown(cadena);
    return;
  }
  // Con iconos: cada tramo de texto se formatea y los tokens {ph-x} pasan a <i class="ph ph-x">.
  const molde = document.createElement("template");
  let ultimo = 0;
  let html = "";
  for (const coincidencia of cadena.matchAll(RE_TOKEN_ICONO)) {
    html += formatearMarkdown(cadena.slice(ultimo, coincidencia.index));
    html += `<i class="ph ph-${coincidencia[1]}" aria-hidden="true"></i>`;
    ultimo = coincidencia.index + coincidencia[0].length;
  }
  html += formatearMarkdown(cadena.slice(ultimo));
  molde.innerHTML = html;
  nodo.replaceChildren(molde.content);
}

function crear(etiqueta, clase, texto) {
  const nodo = document.createElement(etiqueta);
  if (clase) nodo.className = clase;
  if (texto !== undefined && texto !== null && texto !== "") llenarTexto(nodo, texto);
  return nodo;
}

/* Escrituras tolerantes a nodos ausentes: el rediseño puede renombrar o eliminar un id y
 * el pipeline tributario NO debe caerse por un elemento visual que falte (ver auditoría
 * de ids en AGENTS.md). Nunca escribir en un nodo sin comprobarlo antes. */
function escribir(nodo, texto) {
  if (nodo) llenarTexto(nodo, texto);
}

function alternarClase(nodo, nombre, activo) {
  if (nodo) nodo.classList.toggle(nombre, activo);
}

function esperar(ms) {
  return new Promise((resolver) => setTimeout(resolver, ms));
}

function dinero(valor, moneda) {
  if (typeof valor !== "number" || Number.isNaN(valor)) return "n/d";
  const divisa = moneda || MONEDA_POR_DEFECTO;
  const numero = divisa === "COP" ? formatoCop.format(valor) : formatoDecimalMoneda.format(valor);
  return `${divisa} ${numero}`;
}

function etiquetaFormato(formato) {
  return ETIQUETAS_FORMATO[formato] || formato || "n/d";
}

/** Fases del pipeline según lo que el usuario adjuntó (XML, nota de voz o recibo). */
function etapasPara(archivo) {
  if (!archivo) return ETAPAS_TEXTO;
  if (esAudio(archivo.name)) return ETAPAS_AUDIO;
  if (esImagen(archivo.name)) return ETAPAS_ESCANEO;
  return ETAPAS;
}

function porcentaje(valor) {
  if (typeof valor !== "number" || Number.isNaN(valor)) return "n/d";
  return `${formatoDecimal.format(valor)}%`;
}

function bytesLegibles(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function recortar(texto, limite) {
  if (typeof texto !== "string") return "";
  return texto.length > limite ? `${texto.slice(0, limite - 1)}…` : texto;
}


/* ================= Animación, SVG y almacenamiento (utilidades) ================ */

const REDUCIR_MOVIMIENTO = Boolean(
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches,
);
const SVG_NS = "http://www.w3.org/2000/svg";

function svgEl(etiqueta, atributos = {}, texto) {
  const nodo = document.createElementNS(SVG_NS, etiqueta);
  Object.entries(atributos).forEach(([clave, valor]) => nodo.setAttribute(clave, String(valor)));
  if (texto !== undefined && texto !== null) nodo.textContent = texto;
  return nodo;
}

function suavizado(t) {
  return 1 - Math.pow(1 - t, 3);
}

function acotar(valor, minimo, maximo) {
  return Math.min(maximo, Math.max(minimo, valor));
}

function redondearArriba(valor, paso) {
  return Math.ceil(valor / paso) * paso;
}

const animacionesNumero = new WeakMap();

/** Cuenta de `desde` a `hasta` dentro de `nodo` (efecto count-up). Cancela la anterior del mismo nodo. */
function contarHasta(nodo, hasta, formatear, opciones = {}) {
  if (!nodo) return;
  const previa = animacionesNumero.get(nodo);
  if (previa) cancelAnimationFrame(previa);
  const desde = Number.isFinite(opciones.desde) ? opciones.desde : 0;
  const duracion = opciones.duracion || 900;
  const retraso = opciones.retraso || 0;
  if (REDUCIR_MOVIMIENTO || !Number.isFinite(hasta) || desde === hasta) {
    nodo.textContent = formatear(hasta);
    return;
  }
  const inicio = performance.now() + retraso;
  const paso = (ahora) => {
    const t = acotar((ahora - inicio) / duracion, 0, 1);
    nodo.textContent = formatear(desde + (hasta - desde) * suavizado(t));
    if (t < 1) animacionesNumero.set(nodo, requestAnimationFrame(paso));
    else animacionesNumero.delete(nodo);
  };
  if (retraso > 0) nodo.textContent = formatear(desde);
  animacionesNumero.set(nodo, requestAnimationFrame(paso));
}

/** Cuenta un monto en pesos desde el valor anterior del nodo (o desde 0). */
function animarDinero(nodo, valor, moneda, opciones = {}) {
  if (!nodo) return;
  if (typeof valor !== "number" || !Number.isFinite(valor)) {
    nodo.textContent = "n/d";
    delete nodo.dataset.valor;
    return;
  }
  const desde = opciones.desde !== undefined ? opciones.desde : Number(nodo.dataset.valor) || 0;
  nodo.dataset.valor = String(valor);
  contarHasta(nodo, valor, (v) => dinero(Math.round(v), moneda), { ...opciones, desde });
}

/** Anima todas las cifras marcadas con data-cifra dentro de un contenedor. */
function animarCifras(raiz) {
  if (!raiz) return;
  raiz.querySelectorAll("[data-cifra]").forEach((nodo, indice) => {
    const valor = Number(nodo.dataset.cifra);
    if (!Number.isFinite(valor)) return;
    contarHasta(nodo, valor, (v) => dinero(Math.round(v), nodo.dataset.moneda || MONEDA_POR_DEFECTO), {
      desde: 0,
      duracion: 1000,
      retraso: 120 + indice * 90,
    });
  });
}

/** Monto abreviado para etiquetas de gráficos: $8,0 M · $380 mil. */
function copCorto(valor) {
  const abs = Math.abs(valor);
  const signo = valor < 0 ? "−" : "";
  if (abs >= 1e6) return `${signo}$${(abs / 1e6).toLocaleString("es-CO", { maximumFractionDigits: 1 })} M`;
  if (abs >= 1e3) return `${signo}$${Math.round(abs / 1e3)} mil`;
  return `${signo}$${Math.round(abs)}`;
}

function conSigno(valor, moneda) {
  if (!Number.isFinite(valor) || Math.round(valor) === 0) return "sin cambio";
  return `${valor > 0 ? "+" : "−"}${dinero(Math.abs(Math.round(valor)), moneda)}`;
}

/* Almacenamiento local tolerante a fallos (modo privado, permisos, contexto no seguro). */
function almacenLeer(clave) {
  try {
    return window.localStorage.getItem(clave);
  } catch (error) {
    return null;
  }
}

function almacenGuardar(clave, valor) {
  try {
    window.localStorage.setItem(clave, valor);
  } catch (error) {
    /* sin almacenamiento: la función sigue funcionando en memoria */
  }
}

/** Hash corto y estable (djb2) para deduplicar análisis. */
function huellaDe(texto) {
  let h = 5381;
  for (let i = 0; i < texto.length; i += 1) h = ((h << 5) + h + texto.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

/** Tasas efectivas (en %) derivadas de las cifras del motor: sirven aunque cambie la unidad. */
function tasaPct(valor) {
  if (typeof valor !== "number" || !Number.isFinite(valor)) return 0;
  return valor > 0 && valor < 1 ? valor * 100 : valor;
}

function tasaRetencionPct(calculo) {
  const base = calculo.base_gravable;
  const retencion = calculo.retencion_fuente;
  if (calculo.rol !== "gasto" && base > 0 && retencion > 0) return (retencion / base) * 100;
  return tasaPct(calculo.tasa_retencion);
}

function tasaMarginalPct(calculo) {
  const deducible = calculo.base_deducible;
  const ahorro = calculo.ahorro_por_deduccion;
  if (deducible > 0 && ahorro > 0) return (ahorro / deducible) * 100;
  return tasaPct(calculo.tasa_marginal_renta);
}

/* ================================ Estado UI =============================== */

const historico = $("historico");
const formulario = $("formulario");
const inputArchivo = $("archivo");
const labelArchivo = $("archivo_label");
const textoArchivo = $("archivo_texto");
const inputMensaje = $("mensaje");
const botonEnviar = $("enviar");
const botonLimpiar = $("limpiar");
const pista = $("pista");
const botonGrabar = $("grabar");
const iconoGrabar = $("grabar_icono");
const textoGrabar = $("grabar_texto");
// Segundo micrófono del composer (junto a Enviar): el rediseño tiene los dos botones.
const botonGrabarEnviar = $("grabar_send");
const iconoGrabarEnviar = $("grabar_send_icono");
const textoGrabarEnviar = $("grabar_send_texto");
const inputEscaneo = $("escaneo");
const labelEscaneo = $("escanear_label");
const textoEscaneo = $("escanear_texto");
/* El switch de exportación se llamó `boton_exportador` y luego `modo_exportador`; se
 * localiza por lista para que un renombrado no tumbe el script al cargar (ReferenceError
 * silencioso que dejaba sin listeners a todo lo declarado más abajo). */
const botonExportador = porIds("modo_exportador", "boton_exportador", "exportador");
const modoExportador = botonExportador; /* alias histórico */
const badgeTrm = porIds("trm_badge", "trm");
/* Los chips de consulta rápida se localizan por id y, si el rediseño los renombra,
 * por su clase: el contenedor llegó a llamarse `sugerencias-inicio`. */
const sugerencias = porIds("sugerencias-inicio", "sugerencias") || document.querySelector(".sugerencias");

/* Adjunto único (XML o nota de voz). El backend recibe un solo campo "archivo". */
let adjunto = null;
let enviando = false;
let etapasForzadas = null; /* etapas que elige un chip de consulta rápida (audio simulado) */
  /* Controlador de aborto para cancelar la petición en curso. */
  let controladorAbort = null;
let exportacion = false;

/* Escáner de recibos físicos: estado y último recibo "leído" por la visión simulada. */
let escaneando = false;
let reciboEscaneado = null;
let urlMiniatura = null;
let textoUltimaConsulta = "";
let indiceEscaneo = 0;
/* Historial de la sesión: vive SÓLO en memoria (nunca en localStorage ni en el
 * servidor) y alimenta la descarga de la Declaración de Renta en Excel. */
let historialSesion = [];
let temporizadorExcel = null;

/* Estado de la grabación con MediaRecorder. */
let grabadora = null;
let flujoAudio = null;
let trozosAudio = [];
let temporizadorGrabacion = null;
let inicioGrabacion = 0;
let grabando = false;
let solicitandoMicrofono = false;

/* ============================ Burbujas del chat =========================== */

function desplazar() {
  if (historico) historico.scrollTop = historico.scrollHeight;
}

function burbujaUsuario(mensaje, archivo) {
  const burbuja = crear("article", "bubble bubble--user");
  const voz = archivo ? esAudio(archivo.name) : false;
  const porDefecto = voz ? "Transcribe y analiza esta nota de voz." : "Analiza esta factura electrónica de la DIAN.";
  burbuja.appendChild(crear("p", null, mensaje || porDefecto));
  if (archivo) {
    burbuja.appendChild(crear("span", "bubble__attach", `${voz ? "{ph-microphone}" : "{ph-paperclip}"} ${archivo.name}`));
  }
  if (historico) historico.appendChild(burbuja);
  desplazar();
}

function burbujaBot(nodo) {
  const burbuja = crear("article", "bubble bubble--bot");
  burbuja.appendChild(nodo);
  if (historico) historico.appendChild(burbuja);
  desplazar();
  return burbuja;
}

function burbujaError(mensaje, detalle) {
  const burbuja = crear("article", "bubble bubble--error");
  burbuja.appendChild(crear("p", null, mensaje));
  if (detalle) burbuja.appendChild(crear("span", "bubble__attach", detalle));
  if (historico) historico.appendChild(burbuja);
  desplazar();
}

/* ====================== Caja de cristal (estados de carga) ================= */

class CajaDeCristal {
  constructor({ contenedor, lista, barra, meta, log }) {
    this.contenedor = contenedor;
    this.lista = lista;
    this.barra = barra;
    this.meta = meta;
    this.log = log;
    this.inicio = 0;
    this.inicios = [];
    this.items = [];
    this.claves = [];
    this.temporizadores = [];
    this.temporizadoresLog = [];
    this.colaTrazas = [];
    this.ultimaLiberada = 0;
    this.reloj = null;
    this.cerrando = null;
    this.ultimoEco = 0;
    this.modoReal = false;
    this.trazaEnlazada = null;
    this.eventosReales = 0;
    this.ultimaTraza = 0;
    this.turboActivo = false;
  }

  abrir(etapas = ETAPAS) {
    clearTimeout(this.cerrando);
    clearTimeout(this.salida);
    if (this.contenedor) {
      this.contenedor.classList.remove("glass--saliendo");
      this.contenedor.style.height = "";
    }
    this.detener();
    this.inicio = performance.now();
    this.ultimoEco = this.inicio;
    this.inicios = [];
    this.claves = etapas.map((etapa) => etapa.clave);
    this.modoReal = false;
    this.trazaEnlazada = null;
    this.eventosReales = 0;
    this.colaTrazas = [];
    this.ultimaLiberada = 0;
    this.ultimaTraza = this.inicio;
    this.activarTurbo(false);
    // Cada nodo se comprueba antes de tocarlo: si el panel de telemetría no existe en el
    // HTML, la consulta debe seguir su curso y devolver el cálculo igualmente.
    if (this.meta) this.meta.textContent = "";
    if (this.contenedor) this.contenedor.hidden = false;
    if (this.lista) this.lista.replaceChildren();
    if (this.log) this.log.replaceChildren();
    if (this.barra) this.barra.style.width = "0%";

    this.items = etapas.map((etapa) => {
      const item = crear("li", "step");
      const icono = crear("span", "step__icon", "○");
      const texto = crear("span", "step__text", `{ph-${etapa.icono}} ${etapa.texto}`);
      const tiempo = crear("span", "step__time", "—");
      item.append(icono, texto, tiempo);
      if (this.lista) this.lista.appendChild(item);
      return item;
    });

    etapas.forEach((etapa, indice) => {
      this.temporizadores.push(setTimeout(() => this.activar(indice), etapa.ms));
    });
    this.programarBitacora(etapas);
    this.reloj = setInterval(() => this.tic(), 100);
    this.tic();
    desplazar();
  }

  /** «Acelerón»: el brillo y la barra se aceleran al acercarse al cierre. */
  activarTurbo(estado) {
    if (this.turboActivo === estado) return;
    this.turboActivo = estado;
    if (this.contenedor) this.contenedor.classList.toggle("glass--turbo", estado);
  }

  /** Si el backend emite trazas reales (SSE), la bitácora y las etapas se mueven con ellas. */
  enlazarTrazas() {
    if (this.trazaEnlazada || !trazas || trazas.creada < this.inicio - 400) return;
    this.trazaEnlazada = trazas;
    trazas.escuchador = (evento) => this.aplicarTraza(evento);
    trazas.eventos.forEach((evento) => this.aplicarTraza(evento));
  }

  /** Las etapas avanzan por reloj (2 s cada una); las trazas reales solo alimentan la bitácora. */
  aplicarTraza(evento) {
    if (!evento || typeof evento !== "object") return;
    if (!this.modoReal) {
      // Primera traza real: se descartan solo las líneas ilustrativas, no el reloj de etapas.
      this.modoReal = true;
      this.temporizadoresLog.forEach(clearTimeout);
      this.temporizadoresLog = [];
      if (this.log) this.log.replaceChildren();
    }
    this.eventosReales += 1;
    this.ultimaTraza = performance.now();
    this.colaTrazas.push(evento);
    this.liberarTrazas();
  }

  /** Escribe las trazas en orden, cada una cuando su etapa ya se alcanzó (o a goteo si no tiene etapa). */
  liberarTrazas(todas = false) {
    const ahora = performance.now();
    const alcanzada = this.inicios.length - 1;
    while (this.colaTrazas.length) {
      const evento = this.colaTrazas[0];
      const indice = this.claves.indexOf(evento.etapa);
      const lista = todas
        || (indice >= 0 ? indice <= alcanzada : ahora - this.ultimaLiberada > 700);
      if (!lista) break;
      this.colaTrazas.shift();
      this.ultimaLiberada = ahora;
      const etiqueta = String(evento.tag || "NET").toUpperCase().slice(0, 3);
      this.escribirLog(etiqueta, recortar(String(evento.mensaje || ""), 90));
      if (!todas && indice < 0) break; // las trazas sin etapa salen de una en una
    }
  }

  /** Reparte las líneas de la bitácora de cada etapa a lo largo del tiempo que dura. */
  programarBitacora(etapas) {
    if (!this.log) return;
    const contexto = contextoLog();
    etapas.forEach((etapa, indice) => {
      const generar = LOGS_ETAPA[etapa.clave];
      if (!generar) return;
      const lineas = generar(contexto);
      const siguiente = etapas[indice + 1];
      const hasta = siguiente ? siguiente.ms : LATENCIA_SIMULADA_MS - 250;
      const tramo = Math.max(300, hasta - etapa.ms - 150);
      lineas.forEach(([etiqueta, texto], k) => {
        const cuando = etapa.ms + 120 + (k * tramo) / lineas.length;
        this.temporizadoresLog.push(setTimeout(() => this.escribirLog(etiqueta, texto), cuando));
      });
    });
  }

  escribirLog(etiqueta, texto) {
    if (!this.log) return;
    const linea = crear("li", "glass__linea");
    const tiempo = crear("span", "glass__t", `+${this.transcurrido()}`);
    const tag = crear("span", "glass__tag", etiqueta);
    tag.dataset.tag = etiqueta;
    linea.append(tiempo, tag, crear("span", "glass__msg", texto));
    this.log.appendChild(linea);
    while (this.log.children.length > 8) this.log.removeChild(this.log.firstChild);
  }

  duracionEtapa(indice) {
    const desde = this.inicios[indice];
    if (desde === undefined) return this.transcurrido();
    return `${((performance.now() - desde) / 1000).toFixed(1)}s`;
  }

  activar(indice) {
    // Las etapas anteriores se cierran UNA vez, con su propia duración.
    this.items.forEach((item, posicion) => {
      if (posicion < indice && !item.classList.contains("step--hecha")) {
        this.marcar(posicion, "hecha", "✓");
      }
    });
    this.inicios[indice] = performance.now();
    this.marcar(indice, "activa", "◐");
  }

  marcar(indice, estado, icono) {
    const item = this.items[indice];
    if (!item) return;
    item.classList.remove("step--activa", "step--hecha", "step--error");
    item.classList.add(`step--${estado}`);
    const nodoIcono = item.querySelector(".step__icon");
    const nodoTiempo = item.querySelector(".step__time");
    if (nodoIcono) nodoIcono.textContent = icono;
    if (nodoTiempo) nodoTiempo.textContent = this.duracionEtapa(indice);
  }

  transcurrido() {
    return `${((performance.now() - this.inicio) / 1000).toFixed(1)}s`;
  }

  tic() {
    if (!this.barra && this.items.length === 0) return;
    this.enlazarTrazas();
    this.liberarTrazas();
    const ahora = performance.now();
    const activo = this.items.findIndex((item) => item.classList.contains("step--activa"));

    /* Barra con «acelerón»: arrastra despacio hasta ~58 % y, al acercarse al cierre, sube de golpe. */
    let avance;
    const t = (ahora - this.inicio) / LATENCIA_SIMULADA_MS;
    if (t < TURBO_INICIO) {
      avance = 4 + 54 * Math.pow(Math.max(0, t) / TURBO_INICIO, 0.85);
    } else {
      const u = acotar((t - TURBO_INICIO) / (1 - TURBO_INICIO), 0, 1);
      avance = 58 + 39 * (1 - Math.pow(1 - u, 3));
      this.activarTurbo(true);
    }
    if (this.barra) this.barra.style.width = `${Math.max(5, Math.min(97, avance))}%`;

    if (activo >= 0) {
      const nodoTiempo = this.items[activo].querySelector(".step__time");
      if (nodoTiempo) nodoTiempo.textContent = this.duracionEtapa(activo);
    }
    if (this.meta) {
      this.meta.textContent =
        `${this.transcurrido()} · etapa ${Math.max(1, activo + 1)}/${this.items.length}` +
        (this.modoReal ? " · trazas reales" : "");
    }
    // Si el servidor tarda más que el pipeline, la bitácora sigue viva.
    const sinNovedad = ahora - this.inicio > LATENCIA_SIMULADA_MS;
    if (sinNovedad && ahora - this.ultimoEco > 2500) {
      this.ultimoEco = ahora;
      this.escribirLog("NET", "esperando respuesta del servidor…");
    }
  }

  detener() {
    this.temporizadores.forEach(clearTimeout);
    this.temporizadores = [];
    this.temporizadoresLog.forEach(clearTimeout);
    this.temporizadoresLog = [];
    clearInterval(this.reloj);
    this.reloj = null;
  }

  async ejecutar(promesa, etapas = ETAPAS) {
    this.abrir(etapas);
    let datos;
    try {
      datos = await promesa;
    } catch (error) {
      if (this.meta) this.meta.textContent = `falló tras ${this.transcurrido()}`;
      this.items.forEach((item, indice) => {
        if (item.classList.contains("step--activa")) this.marcar(indice, "error", "✕");
      });
      this.escribirLog("ERR", recortar(error && error.message ? error.message : "error en el pipeline", 80));
      this.detener();
      this.activarTurbo(false);
      cerrarTrazas();
      if (this.contenedor) {
        const barra = this.contenedor.querySelector(".glass__bar span");
        if (barra) barra.style.width = "100%";
      }
      this.cerrando = setTimeout(() => this.ocultar(), 800);
      throw error;
    }

    const duracionReal = performance.now() - this.inicio;
    const restante = LATENCIA_SIMULADA_MS - duracionReal;
    // El pipeline dura exactamente LATENCIA_SIMULADA_MS (10 s), con o sin trazas reales.
    this.enlazarTrazas();
    if (restante > 0) await esperar(restante);
    this.liberarTrazas(true);

    this.detener();
    this.activarTurbo(true);
    this.items.forEach((item, indice) => {
      if (!item.classList.contains("step--hecha")) this.marcar(indice, "hecha", "✓");
    });
    this.escribirLog("OK", "respuesta lista · cifras verificadas por el motor determinista");
    if (this.barra) this.barra.style.width = "100%";
    if (this.meta) {
      this.meta.textContent = this.modoReal
        ? `trazas reales · ${this.eventosReales} eventos · ${Math.round(performance.now() - this.inicio)} ms`
        : `servidor: ${Math.round(duracionReal)} ms · pipeline simulado ${(LATENCIA_SIMULADA_MS / 1000).toFixed(1)}s`;
    }
    cerrarTrazas();
    this.cerrando = setTimeout(() => this.ocultar(), 350);
    return datos;
  }

  /** Cierra el panel con un colapso fluido (~240 ms) sin asumir que su nodo sigue existiendo. */
  ocultar() {
    const caja = this.contenedor;
    this.turboActivo = false;
    if (!caja || caja.hidden) return;
    clearTimeout(this.salida);
    const sinMovimiento = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (sinMovimiento) {
      this.finalizarSalida();
      return;
    }
    // Se fija la altura actual en px para poder animarla hasta 0.
    caja.style.height = `${caja.offsetHeight}px`;
    void caja.offsetHeight; // reflow: el navegador registra el punto de partida
    caja.classList.add("glass--saliendo");
    this.salida = setTimeout(() => this.finalizarSalida(), 250);
  }

  finalizarSalida() {
    const caja = this.contenedor;
    if (!caja) return;
    caja.hidden = true;
    caja.classList.remove("glass--turbo", "glass--saliendo");
    caja.style.height = "";
  }
}

const cajaDeCristal = new CajaDeCristal({
  contenedor: $("estados"),
  lista: $("glass_steps"),
  barra: $("glass_progress"),
  meta: $("glass_meta"),
  log: $("glass_log"),
});

/* ======================= Respuesta estructurada (A/B/C) =================== */

function bloque(tipo, etiqueta, titulo, chip) {
  const seccion = crear("section", `block block--${tipo}`);
  const cabecera = crear("header", "block__head");
  cabecera.append(crear("span", "block__tag", etiqueta), crear("h3", null, titulo));
  if (chip) cabecera.appendChild(chip);
  const cuerpo = crear("div", "block__body");
  seccion.append(cabecera, cuerpo);
  return { seccion, cuerpo };
}

function dato(etiqueta, valor, clase) {
  const caja = crear("div", clase ? `fact ${clase}` : "fact");
  caja.append(crear("dt", null, etiqueta));
  const contenido = crear("dd");
  if (valor instanceof Node) contenido.appendChild(valor);
  else contenido.textContent = valor ?? "n/d";
  caja.appendChild(contenido);
  return caja;
}

function chip(texto, variante) {
  return crear("span", variante ? `chip chip--${variante}` : "chip", texto);
}

/* ===================== Proveedor de IA que respondió ====================== */

/* El backend devuelve `proveedor` (gemini | groq | openai | local) y `origen`
 * (llm | fallback). El badge lo traduce a una etiqueta legible: la fuente del
 * análisis debe verse sin abrir la consola (redundancia visible a propósito). */
const PROVEEDORES_IA = {
  gemini: { icono: "{ph-sparkle}", nombre: "Gemini 2.5 Flash", fijo: true },
  groq: { icono: "{ph-lightning}", nombre: "Groq" },
  openai: { icono: "{ph-atom}", nombre: "OpenAI" },
  local: { icono: "{ph-gear-six}", nombre: "Motor Tributum", fijo: true },
};

/** Acorta el id del modelo para que quepa en el badge ("openai/gpt-oss-120b"). */
function modeloVisible(modelo) {
  return String(modelo || "")
    .replace(/^models\//, "")
    .replace(/^openai\//, "")
    .replace(/-latest$/, "");
}

/** { texto, plano, proveedor, detalle } del cerebro que resolvió la consulta. */
function datosProveedor(semantico) {
  const crudo = String((semantico && semantico.proveedor) || "").toLowerCase();
  const clave = PROVEEDORES_IA[crudo] ? crudo : "local";
  const meta = PROVEEDORES_IA[clave];
  const esLocal = clave === "local";
  const modelo = esLocal || meta.fijo ? "" : modeloVisible(semantico && semantico.modelo);
  const texto = modelo ? `${meta.icono} ${meta.nombre} · ${modelo}` : `${meta.icono} ${meta.nombre}`;
  return {
    texto,
    plano: modelo ? `${meta.nombre} (${modelo})` : meta.nombre,
    proveedor: clave,
    detalle: semantico
      ? `proveedor: ${clave} · origen: ${semantico.origen || "n/d"}${modelo ? ` · modelo: ${semantico.modelo}` : ""}`
      : "sin análisis semántico",
  };
}

function badgeProveedor(semantico) {
  const { texto, proveedor, detalle } = datosProveedor(semantico);
  const badge = crear("span", "badge-ia", texto);
  badge.dataset.proveedor = proveedor;
  badge.title = `Cerebro que resolvió la consulta — ${detalle}`;
  return badge;
}

/** A) Qué dijo la IA + la cita del RAG. */
function bloqueLegal(datos) {
  const semantico = datos.analisis_semantico;
  const sustento = datos.sustento_legal;
  // Badge del proveedor real (Gemini · Groq · local) con su icono, no el id crudo del modelo.
  const cabeceraChip = badgeProveedor(semantico);
  const { seccion, cuerpo } = bloque(
    "legal",
    "A",
    "Análisis legal · IA + RAG del Estatuto Tributario",
    cabeceraChip,
  );

  const hechos = crear("dl", "facts");
  hechos.append(
    dato("¿Es deducible?", semantico ? (semantico.es_deducible ? "Sí" : "No") : "n/d"),
    dato(
      "Concepto detectado por la IA",
      (semantico && semantico.tipo_concepto) || (datos.calculo && datos.calculo.categoria_descripcion) || "n/d",
    ),
    dato(
      "Categoría tributaria",
      datos.calculo ? ETIQUETAS_CONCEPTO[datos.calculo.categoria_concepto] || datos.calculo.categoria_descripcion : "n/d",
    ),
  );
  if (datos.calculo && datos.calculo.origen_gasto === "declarado_por_usuario") {
    const origenMonto = semantico && semantico.origen_gasto ? ` · ${semantico.origen_gasto}` : "";
    hechos.appendChild(
      dato(
        `Gasto extraído de tu mensaje${origenMonto}`,
        dinero(datos.calculo.base_deducible, datos.calculo.moneda || MONEDA_POR_DEFECTO),
        "fact--declarado",
      ),
    );
  }
  cuerpo.appendChild(hechos);

  const explicacion = datos.explicacion_legal || (semantico && semantico.explicacion_legal);
  if (explicacion) {
    const cita = crear("p", "quote", recortar(explicacion, 520));
    cuerpo.appendChild(cita);
  }

  if (sustento && sustento.fragmento) {
    const tarjeta = crear("div", "citation");
    const titulo = crear("p", "citation__title", `{ph-books} ${sustento.titulo || "Criterio general de deducibilidad"}`);
    titulo.appendChild(
      crear(
        "span",
        "citation__score",
        ` · ${sustento.fuente}${sustento.puntaje ? ` · similitud ${sustento.puntaje}` : ""}`,
      ),
    );
    tarjeta.appendChild(titulo);

    if (sustento.fragmento.length > 320) {
      tarjeta.appendChild(crear("p", "citation__body", recortar(sustento.fragmento, 320)));
      const detalle = crear("details");
      detalle.append(
        crear("summary", null, "Ver artículo completo"),
        crear("p", "citation__body", sustento.fragmento),
      );
      tarjeta.appendChild(detalle);
    } else {
      tarjeta.appendChild(crear("p", "citation__body", sustento.fragmento));
    }
    cuerpo.appendChild(tarjeta);
  }

  return seccion;
}

/** C) Alertas y validaciones, en rojo / amarillo. */
function bloqueAlertas(datos) {
  const alertas = Array.isArray(datos.alertas) ? datos.alertas : [];
  const hayAltas = alertas.some((alerta) => alerta.severidad === "alta");
  const { seccion, cuerpo } = bloque(
    "alertas",
    "C",
    "Alertas del comprobante",
    chip(`${alertas.length} observación(es)`, hayAltas ? "no" : "warn"),
  );
  seccion.dataset.nivel = hayAltas ? "alta" : "normal";

  if (alertas.length === 0) {
    cuerpo.appendChild(crear("p", "sin-alertas", "{ph-check-circle} Sin observaciones: el comprobante es consistente."));
  } else {
    const lista = crear("ul", "alertas");
    alertas.forEach((alerta) => {
      const icono = alerta.severidad === "alta" ? "{ph-warning-octagon}" : alerta.severidad === "media" ? "{ph-warning}" : "•";
      const item = crear("li", `alerta alerta--${alerta.severidad}`);
      const contenido = crear("div");
      contenido.appendChild(crear("span", null, `${icono} ${alerta.mensaje}`));
      contenido.appendChild(crear("span", "alerta__code", `${alerta.codigo}${alerta.campo ? ` · ${alerta.campo}` : ""}`));
      item.appendChild(contenido);
      lista.appendChild(item);
    });
    cuerpo.appendChild(lista);
  }

  if (Array.isArray(datos.validaciones) && datos.validaciones.length > 0) {
    const validaciones = crear("div", "validaciones");
    datos.validaciones.forEach((validacion) => {
      const icono = validacion.estado === "ok" ? "{ph-check}" : validacion.estado === "advertencia" ? "{ph-warning}" : "{ph-x}";
      const fila = crear("div", "validacion");
      fila.append(
        crear("span", null, icono),
        crear("span", "validacion__campo", validacion.campo),
        crear("span", null, recortar(validacion.mensaje, 130)),
      );
      validaciones.appendChild(fila);
    });
    cuerpo.appendChild(validaciones);
  }

  return seccion;
}

/* ================== Radar de auditoría DIAN (Art. 647 ET) ================= */

const ETIQUETAS_RIESGO = { verde: "RIESGO BAJO", ambar: "PRECAUCIÓN", rojo: "ALTO RIESGO" };
const POSICION_RIESGO = { verde: 12, ambar: 52, rojo: 92 };
const LEYENDA_RIESGO = "Verde = bajo · Ámbar = precaución · Rojo = alto riesgo";

function escalarRiesgo(actual, nuevo) {
  return NIVELES_RIESGO[nuevo] > NIVELES_RIESGO[actual] ? nuevo : actual;
}

/**
 * Evalúa el riesgo de auditoría a partir de la respuesta del backend.
 * Rojo: gastos personales/no deducibles o alertas de severidad alta.
 * Ámbar: gasto sin factura que lo respalde u observaciones medias.
 * Verde: tecnología con relación de causalidad y factura electrónica válida.
 */
function evaluarRiesgo(datos, textoConsulta) {
  let nivel = "verde";
  const motivos = [];
  const alertas = Array.isArray(datos.alertas) ? datos.alertas : [];
  const calculo = datos.calculo || {};
  const semantico = datos.analisis_semantico || {};
  const texto = `${textoConsulta || ""} ${semantico.tipo_concepto || ""}`.toLowerCase();

  const palabra = PALABRAS_RIESGO.find((termino) => texto.includes(termino));
  if (palabra) {
    nivel = escalarRiesgo(nivel, "rojo");
    motivos.push(
      `La consulta menciona «${palabra}»: sin relación de causalidad el gasto no es deducible ` +
        `de renta y la DIAN puede rechazarlo (Art. 107 ET).`,
    );
  }

  // Sólo hay riesgo de deducción improcedente si en la consulta hay un gasto en juego: un
  // comprobante adjunto o un gasto declarado por voz/texto. Una consulta que sólo declara
  // ingresos no arriesga deducción alguna.
  const gastoDeclarado =
    typeof semantico.monto_gasto_declarado === "number" && semantico.monto_gasto_declarado > 0;
  const hayGastoEnJuego = Boolean(datos.factura) || gastoDeclarado;

  if (hayGastoEnJuego && calculo.es_deducible === false) {
    nivel = escalarRiesgo(nivel, "rojo");
    motivos.push(
      "El gasto no es deducible: incluirlo en la declaración puede generar sanción por " +
        "improcedencia (Art. 647 ET).",
    );
  }

  const altas = alertas.filter((alerta) => alerta.severidad === "alta");
  if (altas.length > 0) {
    nivel = escalarRiesgo(nivel, "rojo");
    motivos.push(`${altas.length} alerta(s) de severidad alta: corrige el soporte antes de declarar.`);
  }

  if (calculo.origen_gasto === "declarado_por_usuario") {
    nivel = escalarRiesgo(nivel, "ambar");
    motivos.push("El gasto se declaró por voz o texto y no quedó respaldado con factura electrónica (Art. 771-2 ET).");
  }

  const medias = alertas.filter((alerta) => alerta.severidad === "media");
  if (medias.length > 0) {
    nivel = escalarRiesgo(nivel, "ambar");
    motivos.push(`${medias.length} observación(es) de severidad media: refuerza el soporte documental.`);
  }

  if (typeof datos.puntaje === "number" && datos.puntaje < 90) {
    nivel = escalarRiesgo(nivel, "ambar");
    motivos.push(`Puntaje de validez ${datos.puntaje}/100: por debajo del umbral recomendado (90).`);
  }

  if (nivel === "verde") {
    motivos.push(
      hayGastoEnJuego
        ? "Cumplimiento Legal: gasto de tecnología con relación de causalidad, soportado en factura " +
            "electrónica de venta válida (Arts. 107 y 616-1 ET)."
        : "Cumplimiento Legal: retención en la fuente liquidada sobre el ingreso declarado, sin gasto " +
            "deducible en juego (Arts. 383 y 392 ET).",
    );
  }

  return { nivel, motivos };
}

function bloqueRadar(datos, textoConsulta) {
  const { nivel, motivos } = evaluarRiesgo(datos, textoConsulta);
  const { seccion, cuerpo } = bloque(
    "radar",
    "{ph-scales}",
    "Radar de Auditoría DIAN (Art. 647 ET)",
    chip(ETIQUETAS_RIESGO[nivel], nivel === "verde" ? "ok" : nivel === "rojo" ? "no" : "warn"),
  );
  seccion.dataset.nivel = nivel;

  const radar = crear("div", "radar");
  radar.dataset.nivel = nivel;
  const escala = crear("div", "radar__escala");
  const marca = crear("span", "radar__marca");
  escala.appendChild(marca);
  const lectura = crear("div", "radar__lectura");
  lectura.append(
    crear("span", "radar__nivel", `${ETIQUETAS_RIESGO[nivel]} · ${nivel.toUpperCase()}`),
    crear("span", null, LEYENDA_RIESGO),
  );
  radar.append(escala, lectura);

  const lista = crear("ul", "radar__motivos");
  motivos.forEach((motivo) => lista.appendChild(crear("li", null, motivo)));
  radar.appendChild(lista);
  cuerpo.appendChild(radar);

  // La aguja se desliza hasta su posición para que el semáforo se lea como animación.
  requestAnimationFrame(() => {
    marca.style.left = `${POSICION_RIESGO[nivel]}%`;
  });

  return seccion;
}

/* ============== Exportador de servicios: exportación de servicios ============== */

function bloqueExportacion(datos) {
  const calculo = datos.calculo;
  const moneda = calculo.moneda || MONEDA_POR_DEFECTO;
  const { seccion, cuerpo } = bloque(
    "export",
    "{ph-globe-hemisphere-west}",
    "Exportador de servicios · Exportación de servicios (Art. 481 ET)",
    chip("IVA exento · sin retención"),
  );

  const hechos = crear("dl", "facts");
  hechos.append(
    dato("Régimen tributario", "Exportación de servicios"),
    dato("IVA facturado", "Exento (0%) — Art. 481 ET lit. c"),
    dato("Retención en la fuente", "No aplica: el pagador está domiciliado en el exterior"),
    dato("TRM de referencia", `COP ${formatoCop.format(TRM_COP_USD)} / USD 1`),
    dato("Neto a recibir", dinero(calculo.costo_neto, moneda), "fact--destacado"),
    dato(
      "Equivalente en dólares",
      `USD ${formatoDecimal.format(calculo.costo_neto / TRM_COP_USD)}`,
      "fact--declarado",
    ),
  );
  cuerpo.appendChild(hechos);
  cuerpo.appendChild(
    crear(
      "p",
      "quote",
      "Para acreditar la exención: inscripción como exportador de servicios en el RUT, contrato u " +
        "orden de compra y certificación de uso exclusivo en el exterior (DUR 1080, art. 2.10.2.6.12).",
    ),
  );

  return seccion;
}

/** Evidencia del recibo físico "leído" por la visión simulada. */
function bloqueRecibo(evidencia) {
  if (!evidencia) return null;
  const { recibo, nombre, miniatura } = evidencia;
  const caja = crear("div", "recibo");
  const imagen = crear("img", "recibo__mini");
  imagen.src = miniatura;
  imagen.alt = `Recibo escaneado: ${nombre}`;
  const datos = crear("div", "recibo__datos");
  datos.append(
    crear("strong", null, `{ph-camera} ${recibo.emisor}`),
    crear("span", null, recibo.concepto),
    crear(
      "span",
      null,
      `Base ${dinero(recibo.base, "COP")} · IVA ${dinero(recibo.iva, "COP")} · ` +
        `Total ${dinero(recibo.base + recibo.iva, "COP")}`,
    ),
    crear("span", null, `Visión simulada (demo) · archivo ${nombre}`),
  );
  caja.append(imagen, datos);
  return caja;
}

function cabeceraComprobante(datos) {
  const factura = datos.factura;
  const fila = crear("div", "doc");
  if (factura) {
    const piezas = [
      ["Documento", [factura.tipo_comprobante, factura.numero].filter(Boolean).join(" ") || "—"],
      ["Emisor", recortar(factura.emisor_razon_social || "no identificado", 34)],
      ["NIT", factura.emisor_nit || "n/d"],
      ["Formato", [etiquetaFormato(factura.formato), factura.version].filter(Boolean).join(" · ")],
      ["Fecha", factura.fecha_emision || "n/d"],
    ];
    piezas.forEach(([etiqueta, valor]) => {
      const span = crear("span");
      span.append(crear("strong", null, `${etiqueta}: `), document.createTextNode(valor));
      fila.appendChild(span);
    });
  } else {
    // Consulta escrita con cifras: no hay XML que auditar, sólo el mensaje del usuario.
    const span = crear("span");
    span.append(
      crear("strong", null, "Origen: "),
      document.createTextNode("cifras de tu mensaje · sin comprobante adjunto"),
    );
    fila.appendChild(span);
  }
  // Badge del cerebro de IA + estado del comprobante, agrupados a la derecha para que la
  // cabecera no se fragmente cuando la columna es estrecha. El badge es la misma fuente
  // que el de "Análisis Legal": redundancia deliberada para la demo.
  const grupo = crear("div", "doc__estado");
  grupo.append(badgeProveedor(datos.analisis_semantico), chip(
    `${datos.estado}${typeof datos.puntaje === "number" ? ` · ${datos.puntaje}/100` : ""}`,
    datos.estado === "valido" ? "ok" : datos.estado === "invalido" ? "no" : "warn",
  ));
  fila.appendChild(grupo);
  return fila;
}

/* ============== Resumen fiscal exportable (copiar para el contador) ======= */

function fechaHumana() {
  const ahora = new Date();
  const dos = (valor) => String(valor).padStart(2, "0");
  return (
    `${dos(ahora.getDate())}/${dos(ahora.getMonth() + 1)}/${ahora.getFullYear()} ` +
    `${dos(ahora.getHours())}:${dos(ahora.getMinutes())}`
  );
}

/** Texto limpio y autosuficiente: montos en COP, retenciones y artículos citados. */
function resumenFiscal(datos) {
  const calculo = datos.calculo || {};
  const factura = datos.factura || null;
  const semantico = datos.analisis_semantico || {};
  const moneda = calculo.moneda || MONEDA_POR_DEFECTO;
  const riesgo = evaluarRiesgo(datos, textoUltimaConsulta);
  const lineas = [];
  const separar = () => lineas.push("");

  lineas.push("RESUMEN FISCAL · TRIBUTUN (Colombia)");
  lineas.push(`Fecha del análisis: ${fechaHumana()}`);
  lineas.push(
    factura
      ? "Origen: factura electrónica DIAN adjunta"
      : "Origen: cifras declaradas en el mensaje (sin comprobante adjunto)",
  );
  lineas.push(`Cerebro de IA: ${datosProveedor(semantico).plano}`);

  if (factura) {
    separar();
    lineas.push("COMPROBANTE");
    lineas.push(`Documento: ${[factura.tipo_comprobante, factura.numero].filter(Boolean).join(" ") || "n/d"}`);
    lineas.push(`Emisor: ${factura.emisor_razon_social || "n/d"} · NIT ${factura.emisor_nit || "n/d"}`);
    if (factura.fecha_emision) lineas.push(`Fecha de emisión: ${factura.fecha_emision}`);
    if (factura.cufe) lineas.push(`CUFE: ${factura.cufe}`);
    lineas.push(`Formato: ${etiquetaFormato(factura.formato)}${factura.version ? ` · ${factura.version}` : ""}`);
  }

  separar();
  lineas.push("CONCEPTO Y RÉGIMEN");
  lineas.push(`Concepto (ingreso): ${semantico.tipo_concepto || calculo.tipo_concepto || "n/d"}`);
  lineas.push(
    `Categoría tributaria: ${
      ETIQUETAS_CONCEPTO[calculo.categoria_concepto] || calculo.categoria_descripcion || "n/d"
    }`,
  );
  lineas.push(`Rol del comprobante: ${calculo.rol === "gasto" ? "compra propia (gasto)" : "ingreso propio"}`);
  lineas.push(
    `Régimen: ${
      calculo.regimen === "exportacion_servicios"
        ? "exportación de servicios · IVA exento (Art. 481 ET lit. c)"
        : "local"
    }`,
  );
  if (calculo.regimen === "exportacion_servicios") {
    lineas.push(`TRM de referencia: COP ${formatoCop.format(TRM_COP_USD)} / USD 1`);
  }

  separar();
  lineas.push(`VALORES (${moneda})`);
  lineas.push(`Base gravable: ${dinero(calculo.base_gravable, moneda)}`);
  if (factura) {
    lineas.push(`IVA: ${dinero(factura.iva_monto, moneda)}`);
    lineas.push(`Total del comprobante: ${dinero(factura.total, moneda)}`);
  }
  lineas.push(
    `Retención en la fuente (${porcentaje(calculo.tasa_retencion)}): ${dinero(calculo.retencion_fuente, moneda)}`,
  );
  if (calculo.origen_gasto === "declarado_por_usuario") {
    lineas.push(`Gasto deducible declarado: ${dinero(calculo.base_deducible, moneda)}`);
  }
  lineas.push(
    `Ahorro por deducción (${porcentaje(calculo.tasa_marginal_renta)} marginal): ` +
      `${dinero(calculo.ahorro_por_deduccion, moneda)}`,
  );
  if (calculo.rol !== "gasto") {
    lineas.push(`Neto a recibir: ${dinero(calculo.costo_neto, moneda)}`);
  }

  separar();
  lineas.push("SUSTENTO LEGAL (Estatuto Tributario)");
  const referencias = Array.isArray(calculo.referencias_legales) ? calculo.referencias_legales : [];
  referencias.forEach((referencia) => lineas.push(`- ${referencia}`));
  if (datos.sustento_legal && datos.sustento_legal.fragmento) {
    const titulo = datos.sustento_legal.titulo || "Criterio recuperado por el RAG legal";
    lineas.push(`- ${titulo} · fuente: ${datos.sustento_legal.fuente}`);
  }
  if (referencias.length === 0 && !(datos.sustento_legal && datos.sustento_legal.fragmento)) {
    lineas.push("- Sin referencias recuperadas para esta consulta.");
  }

  separar();
  lineas.push("ALERTAS Y VALIDACIONES");
  const alertas = Array.isArray(datos.alertas) ? datos.alertas : [];
  if (alertas.length === 0) {
    lineas.push("- Sin observaciones.");
  } else {
    alertas.forEach((alerta) => {
      lineas.push(`- [${alerta.severidad}] ${alerta.codigo}${alerta.campo ? ` (${alerta.campo})` : ""}: ${alerta.mensaje}`);
    });
  }

  separar();
  lineas.push(
    `Radar de auditoría DIAN (Art. 647 ET): ${ETIQUETAS_RIESGO[riesgo.nivel]}` +
      `${typeof datos.puntaje === "number" ? ` · puntaje ${datos.puntaje}/100` : ""}`,
  );
  separar();
  lineas.push("Aritmética: motor determinista de Tributum (tax_engine.py); la IA no calcula cifras.");
  lineas.push("Documento de apoyo tributario: no sustituye la declaración firmada por el contador.");
  return lineas.join("\n");
}

/** Copia al portapapeles con respaldo para contextos sin permiso o sin HTTPS. */
async function copiarTexto(texto) {
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(texto);
      return true;
    }
  } catch (error) {
    /* Permiso denegado o contexto no seguro: se intenta el respaldo clásico. */
  }
  try {
    if (!document.body) return false;
    const area = crear("textarea");
    area.value = texto;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const copiado = typeof document.execCommand === "function" && document.execCommand("copy");
    document.body.removeChild(area);
    return Boolean(copiado);
  } catch (error) {
    return false;
  }
}

function botonResumenFiscal(datos) {
  const boton = crear("button", "btn-resumen", "{ph-file-text} Copiar Resumen para Contador");
  boton.type = "button";
  boton.title = "Copia un resumen limpio en COP con retenciones y artículos del Estatuto Tributario";
  let temporizador = null;

  boton.addEventListener("click", async () => {
    const copiado = await copiarTexto(resumenFiscal(datos));
    boton.classList.toggle("btn-resumen--ok", copiado);
    escribir(boton, copiado ? "{ph-check} Resumen copiado" : "{ph-warning} No se pudo copiar");
    if (temporizador) clearTimeout(temporizador);
    temporizador = setTimeout(() => {
      boton.classList.remove("btn-resumen--ok");
      escribir(boton, "{ph-file-text} Copiar Resumen para Contador");
    }, 2400);
  });

  return boton;
}

/* ---------------- Panel de telemetría fiscal (cálculo en vivo) ------------ */

/** Orden de severidad de las alertas del backend (alta > media > baja). */
const ORDEN_SEVERIDAD = { alta: 3, media: 2, baja: 1 };

/**
 * Vuelca el cálculo determinista, el sustento legal y las alertas en el panel
 * superior. Usa las claves EXACTAS del motor (`retencion_fuente`,
 * `ahorro_por_deduccion`, `costo_neto`) y comprueba cada nodo antes de escribir:
 * el panel se está rediseñando y un id ausente no debe romper el render
 * (bug histórico: "Cannot set properties of null (setting 'textContent')").
 */
function pintarPanelFiscal(datos) {
  const panel = $("panel_derecho");
  if (!panel) return;

  const calculo = datos && datos.calculo ? datos.calculo : null;
  if (!calculo) return;

  const moneda = calculo.moneda || MONEDA_POR_DEFECTO;

  // 1) Montos en COP: cifras que ya calculó tax_engine.py (la IA nunca calcula).
  animarDinero($("retencion_valor"), calculo.retencion_fuente, moneda);
  animarDinero($("ahorro_valor"), calculo.ahorro_por_deduccion, moneda);
  animarDinero($("neto_valor"), calculo.costo_neto, moneda);

  const seccionRetencion = $("retencion");
  if (seccionRetencion) {
    seccionRetencion.title =
      `Retención en la fuente ${porcentaje(calculo.tasa_retencion)} sobre ${dinero(calculo.base_gravable, moneda)}`;
  }
  const seccionAhorro = $("ahorro");
  if (seccionAhorro) {
    seccionAhorro.title = calculo.es_deducible
      ? `Gasto deducible ${dinero(calculo.base_deducible, moneda)} × ${porcentaje(calculo.tasa_marginal_renta)} (Art. 107 ET)`
      : "Sin gasto deducible en juego (no se estima ahorro)";
  }
  const seccionNeto = $("neto");
  if (seccionNeto) {
    seccionNeto.title =
      calculo.rol === "gasto"
        ? "Neto de una compra: IVA descontable (Art. 485 ET)"
        : `Neto a recibir tras la retención (${calculo.regimen || "local"})`;
  }

  // 2) Texto legal: primera referencia del Estatuto Tributario que citó el motor.
  const referencias = Array.isArray(calculo.referencias_legales) ? calculo.referencias_legales : [];
  const tituloRag = datos && datos.sustento_legal && datos.sustento_legal.titulo ? datos.sustento_legal.titulo : "";
  escribir($("panel_legal_valor"), referencias[0] || tituloRag || "Sin referencia legal");
  const seccionLegal = $("panel_legal");
  if (seccionLegal) {
    seccionLegal.title = [...referencias, tituloRag].filter(Boolean).join(" — ") || "Sin referencia legal recuperada";
  }

  // 3) Alertas: sólo el conteo y la severidad máxima; el detalle vive en la burbuja.
  const alertas = Array.isArray(datos.alertas) ? datos.alertas : [];
  const masGrave = alertas.reduce((peor, alerta) => {
    const actual = ORDEN_SEVERIDAD[alerta && alerta.severidad] || 0;
    return actual > (ORDEN_SEVERIDAD[peor] || 0) ? alerta.severidad : peor;
  }, "baja");
  escribir(
    $("panel_alertas_valor"),
    alertas.length === 0 ? "Sin alertas" : `${alertas.length} · ${masGrave}`,
  );
  const seccionAlertas = $("panel_alertas");
  if (seccionAlertas) {
    seccionAlertas.title = alertas.length === 0
      ? "El motor no reportó alertas para esta consulta"
      : alertas.map((alerta) => `${alerta.codigo}: ${alerta.mensaje}`).join(" | ");
  }
  panel.dataset.severidad = alertas.length ? masGrave : "";
  panel.hidden = false;
}

/* ================= Historial de sesión · Declaración de Renta ============== */

/**
 * Guarda una copia normalizada del cálculo en el historial de la sesión.
 * Es la materia prima de POST /api/exportar_renta: se mantiene únicamente en
 * memoria para no persistir cifras financieras en el navegador ni en el server.
 */
function registrarEnHistorial(datos) {
  const calculo = datos && datos.calculo ? datos.calculo : null;
  if (!calculo) return;

  const factura = datos.factura || {};
  const rol = calculo.rol === "gasto" ? "gasto" : "ingreso";
  const concepto = factura.concepto || calculo.tipo_concepto || textoUltimaConsulta || "Comprobante sin concepto";

  if (historialSesion.length >= MAX_HISTORIAL) historialSesion.shift();
  historialSesion.push({
    fecha: factura.fecha_emision || new Date().toISOString(),
    concepto: recortar(String(concepto).trim(), 280),
    base_ingreso: rol === "gasto" ? 0 : Number(calculo.base_gravable) || 0,
    gasto_deducible: Number(calculo.base_deducible) || 0,
    retencion: Number(calculo.retencion_fuente) || 0,
    ahorro: Number(calculo.ahorro_por_deduccion) || 0,
    total_neto: Number(calculo.costo_neto) || 0,
    rol,
    moneda: calculo.moneda || MONEDA_POR_DEFECTO,
  });
  actualizarContadorExcel();
}

/** Refresca la pista del historial y el contador del botón de descarga. */
function actualizarContadorExcel() {
  const total = historialSesion.length;
  const contador = $("excel_contador");
  if (contador) {
    contador.textContent = String(total);
    contador.hidden = total === 0;
  }
  const meta = $("historial_meta");
  if (meta) {
    meta.textContent = total === 0
      ? "Historial de la sesión · sin comprobantes"
      : `Historial de la sesión · ${total} comprobante${total === 1 ? "" : "s"} listo${total === 1 ? "" : "s"} para la declaración`;
  }
  const boton = $("descargar_excel");
  if (boton) {
    boton.title = total === 0
      ? "Analiza al menos un comprobante para descargar la Declaración de Renta"
      : `Descargar la Declaración de Renta consolidada (${total} comprobante${total === 1 ? "" : "s"})`;
  }
}

/** Extrae el nombre del archivo del Content-Disposition (con soporte RFC 5987). */
function nombreDesdeCabecera(cabecera) {
  if (!cabecera) return null;
  const extendido = /filename\*=UTF-8''([^;]+)/i.exec(cabecera);
  if (extendido) {
    try {
      return decodeURIComponent(extendido[1].trim());
    } catch (error) {
      /* nombre no decodificable: se intenta con la variante simple */
    }
  }
  const simple = /filename="?([^";]+)"?/i.exec(cabecera);
  return simple ? simple[1].trim() : null;
}

/**
 * Envía el historial de la sesión a /api/exportar_renta y descarga el .xlsx.
 * El backend arma el archivo en memoria; el navegador sólo recibe el Blob.
 */
async function descargarExcelRenta() {
  const boton = $("descargar_excel");
  const texto = $("excel_texto");
  if (boton && boton.disabled) return;

  if (historialSesion.length === 0) {
    burbujaError("Aún no hay comprobantes en esta sesión. Analiza una factura o escribe una consulta con cifras y vuelve a intentarlo.");
    return;
  }

  clearTimeout(temporizadorExcel);
  const textoOriginal = TEXTO_BOTON_EXCEL;
  if (boton) boton.disabled = true;
  escribir(texto, "Generando Excel…");

  try {
    const respuesta = await fetch(EXPORTAR_RENTA_URL, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: MIME_XLSX },
      body: JSON.stringify({
        movimientos: historialSesion,
        nit: almacenLeer(CLAVE_NIT) || undefined,
        anio_gravable: new Date().getFullYear(),
      }),
    });

    if (!respuesta.ok) {
      let detalle = `HTTP ${respuesta.status}`;
      try {
        const problema = await respuesta.json();
        detalle = problema.detail || detalle;
      } catch (error) {
        /* Problem Details no interpretable: se conserva el estado HTTP */
      }
      throw new Error(detalle);
    }

    const blob = await respuesta.blob();
    const nombre = nombreDesdeCabecera(respuesta.headers.get("Content-Disposition"))
      || `declaracion_renta_tributum_${new Date().toISOString().slice(0, 10)}.xlsx`;
    const url = URL.createObjectURL(blob);
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.download = nombre;
    enlace.rel = "noopener";
    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);

    escribir(texto, "{ph-check} Excel descargado");
    temporizadorExcel = setTimeout(() => {
      if (!boton || !boton.disabled) escribir(texto, textoOriginal);
    }, 2400);
  } catch (error) {
    escribir(texto, textoOriginal);
    burbujaError(`No se pudo generar la Declaración: ${error.message}`);
  } finally {
    if (boton) boton.disabled = false;
  }
}

/* ================================ Envío =================================== */

/* ------------------------------- Validación ------------------------------- */

function esAudio(nombre) {
  const limpio = (nombre || "").toLowerCase();
  return EXTENSIONES_AUDIO.some((extension) => limpio.endsWith(extension));
}

function archivoValido(archivo) {
  if (!archivo.name.toLowerCase().endsWith(".xml")) {
    burbujaError("El archivo debe tener extensión .xml.", `Recibido: ${archivo.name}`);
    return false;
  }
  if (archivo.size > MAX_XML_BYTES) {
    burbujaError(
      `El archivo supera el límite de 2 MB.`,
      `${archivo.name} · ${bytesLegibles(archivo.size)}`,
    );
    return false;
  }
  if (archivo.size === 0) {
    burbujaError("El archivo está vacío.", archivo.name);
    return false;
  }
  return true;
}

function audioValido(archivo) {
  if (!esAudio(archivo.name)) {
    burbujaError("Formato de audio no soportado.", `Recibido: ${archivo.name}`);
    return false;
  }
  if (archivo.size > MAX_AUDIO_BYTES) {
    burbujaError("El audio supera el límite de 25 MB.", `${archivo.name} · ${bytesLegibles(archivo.size)}`);
    return false;
  }
  if (archivo.size === 0) {
    burbujaError("El audio está vacío.", archivo.name);
    return false;
  }
  return true;
}

/* ------------------- Exportador de servicios / Exportación --------------------- */

function actualizarModoExportador() {
  if (!botonExportador) return;
  botonExportador.setAttribute("aria-pressed", exportacion ? "true" : "false");
  if (badgeTrm) {
    badgeTrm.hidden = !exportacion;
    badgeTrm.textContent = `TRM: COP ${formatoCop.format(TRM_COP_USD)}`;
  }
  escribir(pista, exportacion
    ? "Exportador de servicios activo: el motor factura el servicio exento de IVA y sin retención en la fuente (Art. 481 ET lit. c)."
    : PISTA_POR_DEFECTO);
}

function alternarModoExportador() {
  exportacion = !exportacion;
  actualizarModoExportador();
}

/* ------------------------- Escáner de recibos físicos --------------------- */

function esImagen(nombre) {
  const limpio = (nombre || "").toLowerCase();
  return EXTENSIONES_IMAGEN.some((extension) => limpio.endsWith(extension));
}

function imagenValida(archivo) {
  if (!esImagen(archivo.name)) {
    burbujaError("El recibo debe ser una imagen .jpg o .png.", `Recibido: ${archivo.name}`);
    return false;
  }
  if (archivo.size > MAX_IMAGEN_BYTES) {
    burbujaError("La imagen supera el límite de 8 MB.", `${archivo.name} · ${bytesLegibles(archivo.size)}`);
    return false;
  }
  if (archivo.size === 0) {
    burbujaError("La imagen está vacía.", archivo.name);
    return false;
  }
  return true;
}

/** Elige el recibo que la "visión" devuelve: por nombre de archivo o rotando el catálogo. */
function elegirRecibo(nombreArchivo) {
  const limpio = (nombreArchivo || "").toLowerCase();
  const porNombre = CATALOGO_ESCANEO.find((recibo) =>
    recibo.claves.some((clave) => limpio.includes(clave)),
  );
  if (porNombre) return porNombre;
  const recibo = CATALOGO_ESCANEO[indiceEscaneo % CATALOGO_ESCANEO.length];
  indiceEscaneo += 1;
  return recibo;
}

/** Dictamen "leído" por la visión simulada: reconstruye el recibo como factura UBL 2.1 DIAN. */
function xmlDeRecibo(recibo) {
  const total = recibo.base + recibo.iva;
  return `<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:UBLVersionID>UBL 2.1</cbc:UBLVersionID>
  <cbc:ID>${recibo.numero}</cbc:ID>
  <cbc:UUID schemeName="CUFE-SHA384">${recibo.cufe}</cbc:UUID>
  <cbc:IssueDate>${recibo.fecha}</cbc:IssueDate>
  <cbc:DocumentCurrencyCode>COP</cbc:DocumentCurrencyCode>
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PartyTaxScheme>
        <cbc:RegistrationName>${recibo.emisor}</cbc:RegistrationName>
        <cbc:CompanyID schemeName="31">${recibo.nit}</cbc:CompanyID>
      </cac:PartyTaxScheme>
    </cac:Party>
  </cac:AccountingSupplierParty>
  <cac:TaxTotal>
    <cbc:TaxAmount currencyID="COP">${recibo.iva.toFixed(2)}</cbc:TaxAmount>
  </cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="COP">${recibo.base.toFixed(2)}</cbc:LineExtensionAmount>
    <cbc:TaxExclusiveAmount currencyID="COP">${recibo.base.toFixed(2)}</cbc:TaxExclusiveAmount>
    <cbc:TaxInclusiveAmount currencyID="COP">${total.toFixed(2)}</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="COP">${total.toFixed(2)}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
  <cac:InvoiceLine>
    <cbc:InvoicedQuantity unitCode="EA">1</cbc:InvoicedQuantity>
    <cbc:LineExtensionAmount currencyID="COP">${recibo.base.toFixed(2)}</cbc:LineExtensionAmount>
    <cac:Item>
      <cbc:Description>${recibo.concepto}</cbc:Description>
    </cac:Item>
  </cac:InvoiceLine>
</Invoice>`;
}

function mensajeDeRecibo(recibo, nombreArchivo) {
  return (
    `Escaneé un gasto físico desde ${nombreArchivo}: ${recibo.concepto} ` +
    `en ${recibo.emisor} por ${dinero(recibo.base, "COP")} más IVA. ¿Es deducible de mi renta?`
  );
}

function actualizarBotonEscaneo() {
  if (!labelEscaneo) return;
  labelEscaneo.classList.toggle("file--escaneando", escaneando);
  escribir(textoEscaneo, escaneando ? "Leyendo recibo…" : "Escanear Gasto Físico");
}

/** Simula el OCR, reconstruye la factura y la envía al pipeline real del backend. */
async function procesarEscaneo(archivo) {
  if (enviando || escaneando) return;

  const recibo = elegirRecibo(archivo.name);
  const mensaje = mensajeDeRecibo(recibo, archivo.name);
  const xml = xmlDeRecibo(recibo);
  const factura = new File([xml], "recibo_escaneado.xml", { type: "text/xml" });

  if (urlMiniatura) URL.revokeObjectURL(urlMiniatura);
  urlMiniatura = URL.createObjectURL(archivo);

  escaneando = true;
  actualizarBotonEscaneo();
  burbujaUsuario(mensaje, archivo);
  escribir(pista, "Visión simulada: extrayendo datos del recibo y reconstruyéndolo como factura DIAN…");
  bloquear(true);

  try {
    // Las etapas de OCR corren dentro de la Caja de Cristal mientras se envía la petición.
    const peticion = (async () => {
      await esperar(1800);
      return pedirAnalisis(mensaje, factura, "gasto");
    })();
    const datos = await cajaDeCristal.ejecutar(peticion, ETAPAS_ESCANEO);
    reciboEscaneado = { recibo, nombre: archivo.name, miniatura: urlMiniatura };
    textoUltimaConsulta = mensaje;
    renderRespuesta(datos);
  } catch (error) {
    burbujaError(
      `No se pudo leer el recibo: ${error.message}`,
      error.codigo ? `código: ${error.codigo}` : null,
    );
  } finally {
    escaneando = false;
    actualizarBotonEscaneo();
    bloquear(false);
    escribir(pista, PISTA_POR_DEFECTO);
    if (inputEscaneo) inputEscaneo.value = "";
  }
}

/* --------------------------- Adjunto (XML o voz) -------------------------- */

function seleccionarAdjunto(archivo, tipo) {
  adjunto = { archivo, tipo };
  if (tipo === "xml") {
    alternarClase(labelArchivo, "file--cargado", true);
    escribir(textoArchivo, `${archivo.name} · ${bytesLegibles(archivo.size)}`);
    escribir(pista, "La factura XML se adjuntará como campo 'archivo' en el FormData.");
  } else {
    alternarClase(labelArchivo, "file--cargado", false);
    escribir(textoArchivo, TEXTO_ADJUNTAR);
    escribir(pista, "Nota de voz lista: Whisper la transcribe y el texto entra al pipeline.");
  }
  if (botonLimpiar) botonLimpiar.hidden = false;
  actualizarBotonGrabar();
}

function quitarAdjunto() {
  adjunto = null;
  if (inputArchivo) inputArchivo.value = "";
  alternarClase(labelArchivo, "file--cargado", false);
  escribir(textoArchivo, TEXTO_ADJUNTAR);
  if (botonLimpiar) botonLimpiar.hidden = true;
  escribir(pista, PISTA_POR_DEFECTO);
  actualizarBotonGrabar();
}

function bloquear(estado) {
  enviando = estado;
  // Todos los nodos se comprueban: el composer puede cambiar sin avisar y el envío no
  // debe abortarse por un control que ya no exista en el HTML.
  if (botonEnviar) {
    botonEnviar.disabled = estado;
    botonEnviar.textContent = estado ? "← Analizando…" : "Enviar";
  }
  if (inputMensaje) inputMensaje.disabled = estado;
  if (inputArchivo) inputArchivo.disabled = estado;
  if (inputEscaneo) inputEscaneo.disabled = estado;
  if (botonGrabar) botonGrabar.disabled = estado;
  // Los chips de consulta rápida comparten el pipeline: no se pueden disparar en paralelo
  // y se ocultan mientras corre la petición para no tapar la telemetría del pipeline.
  if (sugerencias) {
    sugerencias.hidden = estado;
    sugerencias.querySelectorAll(".sugerencia").forEach((boton) => {
      boton.disabled = estado;
    });
  }
  // Manejo del controlador de aborto para cancelar la petición
  if (estado) {
    // Crear nuevo controlador de aborto cuando comienza el envío
    controladorAbort = new AbortController();
  } else {
    // Cancelar la petición si hay una en curso
    if (controladorAbort) {
      controladorAbort.abort();
      controladorAbort = null;
    }
  }
}

/* ------------------------ Grabación (MediaRecorder) ----------------------- */

function soportaGrabacion() {
  return Boolean(
    navigator.mediaDevices &&
      typeof navigator.mediaDevices.getUserMedia === "function" &&
      typeof window.MediaRecorder === "function",
  );
}

function formatoGrabacion() {
  if (!soportaGrabacion() || typeof MediaRecorder.isTypeSupported !== "function") return null;
  return FORMATOS_GRABACION.find((formato) => MediaRecorder.isTypeSupported(formato.mime)) || null;
}

function marcoTemporal() {
  return `nota_de_voz_${new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19)}`;
}

function actualizarBotonGrabar() {
  if (!botonGrabar) return;
  botonGrabar.classList.toggle("file--grabando", grabando);
  // El rediseño tiene DOS botones de micrófono: el del composer (`#grabar`) y el que está
  // junto a Enviar (`#grabar_send`). Ambos reflejan el mismo estado de grabación.
  sincronizarBotonGrabarEnviar();

  if (grabando) {
    const segundos = Math.max(0, Math.floor((performance.now() - inicioGrabacion) / 1000));
    const reloj = `${String(Math.floor(segundos / 60)).padStart(2, "0")}:${String(segundos % 60).padStart(2, "0")}`;
    escribir(iconoGrabar, "{ph-stop}");
    escribir(textoGrabar, `Detener · ${reloj}`);
    botonGrabar.setAttribute("aria-pressed", "true");
    botonGrabar.title = "Detener la grabación y adjuntar la nota de voz";
    botonGrabar.classList.remove("file--cargado");
    return;
  }

  botonGrabar.setAttribute("aria-pressed", "false");
  if (adjunto && adjunto.tipo === "audio") {
    escribir(iconoGrabar, "{ph-microphone}");
    escribir(textoGrabar, `Nota de voz · ${bytesLegibles(adjunto.archivo.size)}`);
    botonGrabar.classList.add("file--cargado");
    botonGrabar.title = `Grabar de nuevo (actual: ${adjunto.archivo.name})`;
    return;
  }

  botonGrabar.classList.remove("file--cargado");
  escribir(iconoGrabar, "{ph-microphone}");
  escribir(textoGrabar, "Grabar nota de voz");
  botonGrabar.title = "Grabar una nota de voz y transcribirla con Whisper";
}

/** Refleja el estado de grabación en el botón de micrófono que vive junto a Enviar. */
function sincronizarBotonGrabarEnviar() {
  if (!botonGrabarEnviar) return;
  botonGrabarEnviar.classList.toggle("file--grabando", grabando);
  botonGrabarEnviar.setAttribute("aria-pressed", grabando ? "true" : "false");
  escribir(iconoGrabarEnviar, grabando ? "{ph-stop}" : "{ph-microphone}");
  escribir(
    textoGrabarEnviar,
    grabando
      ? "Detener la grabación"
      : adjunto && adjunto.tipo === "audio"
        ? `Nota de voz · ${bytesLegibles(adjunto.archivo.size)}`
        : "Grabar nota de voz",
  );
  botonGrabarEnviar.title = grabando
    ? "Detener la grabación y adjuntar la nota de voz"
    : "Grabar una nota de voz y transcribirla con Whisper";
}

function liberarMicrofono() {
  if (flujoAudio) {
    flujoAudio.getTracks().forEach((pistaAudio) => pistaAudio.stop());
    flujoAudio = null;
  }
}

async function iniciarGrabacion() {
  if (enviando || grabando || solicitandoMicrofono) return;

  if (!soportaGrabacion()) {
    burbujaError(
      "Tu navegador no soporta la grabación de audio (MediaRecorder).",
      "Usa una versión reciente de Chrome, Edge, Firefox o Safari.",
    );
    return;
  }

  solicitandoMicrofono = true;
  try {
    let flujo;
    try {
      flujo = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (error) {
      const motivo =
        error && error.name === "NotAllowedError"
          ? "Concede permiso de micrófono al navegador e inténtalo de nuevo."
          : (error && error.message) || "No se pudo acceder al micrófono.";
      burbujaError("No pude acceder al micrófono.", motivo);
      return;
    }

    const formato = formatoGrabacion();
    try {
      flujoAudio = flujo;
      trozosAudio = [];
      grabadora = formato ? new MediaRecorder(flujo, { mimeType: formato.mime }) : new MediaRecorder(flujo);
    } catch (error) {
      liberarMicrofono();
      burbujaError("No se pudo iniciar la grabación.", (error && error.message) || null);
      return;
    }

    grabadora.addEventListener("dataavailable", (evento) => {
      if (evento.data && evento.data.size > 0) trozosAudio.push(evento.data);
    });
    grabadora.addEventListener("stop", finalizarGrabacion);
    grabadora.addEventListener("error", () => {
      clearInterval(temporizadorGrabacion);
      temporizadorGrabacion = null;
      liberarMicrofono();
      grabando = false;
      actualizarBotonGrabar();
      burbujaError("La grabación falló.", "Pulsa otra vez para reintentar.");
    });

    grabadora.start();
    grabando = true;
    inicioGrabacion = performance.now();
    actualizarBotonGrabar();
  escribir(pista, "{ph-record} Grabando… habla con claridad y pulsa 'Detener' al terminar.");

    temporizadorGrabacion = setInterval(() => {
      if (performance.now() - inicioGrabacion >= DURACION_MAX_GRABACION_MS) {
        detenerGrabacion();
        return;
      }
      actualizarBotonGrabar();
    }, 200);
  } finally {
    solicitandoMicrofono = false;
  }
}

function finalizarGrabacion() {
  clearInterval(temporizadorGrabacion);
  temporizadorGrabacion = null;

  const tipoMime =
    (grabadora && grabadora.mimeType) || (trozosAudio[0] && trozosAudio[0].type) || "audio/webm";
  const blob = new Blob(trozosAudio, { type: tipoMime });
  trozosAudio = [];

  liberarMicrofono();
  grabando = false;
  grabadora = null;

  if (!blob.size) {
    actualizarBotonGrabar();
    escribir(pista, PISTA_POR_DEFECTO);
    burbujaError("La grabación quedó vacía.", "Intenta de nuevo y habla al menos un segundo.");
    return;
  }

  const formato =
    FORMATOS_GRABACION.find((candidato) => tipoMime.startsWith(candidato.mime.split(";")[0])) || null;
  const nombre = `${marcoTemporal()}.${formato ? formato.extension : "webm"}`;
  const archivo = new File([blob], nombre, { type: tipoMime });

  if (!audioValido(archivo)) {
    actualizarBotonGrabar();
    escribir(pista, PISTA_POR_DEFECTO);
    return;
  }

  seleccionarAdjunto(archivo, "audio");
}

function detenerGrabacion() {
  if (grabadora && grabadora.state !== "inactive") {
    try {
      grabadora.stop();
      return;
    } catch (error) {
      // Si stop() falla, liberamos el micrófono manualmente más abajo.
    }
  }
  clearInterval(temporizadorGrabacion);
  temporizadorGrabacion = null;
  liberarMicrofono();
  grabando = false;
  actualizarBotonGrabar();
}

function alternarGrabacion() {
  if (grabando) {
    detenerGrabacion();
    return;
  }
  iniciarGrabacion().catch((error) => {
    clearInterval(temporizadorGrabacion);
    temporizadorGrabacion = null;
    liberarMicrofono();
    grabando = false;
    actualizarBotonGrabar();
    burbujaError("No se pudo iniciar la grabación.", (error && error.message) || null);
  });
}

async function pedirAnalisis(mensaje, archivo, rol = "ingreso", opciones = {}) {
  const cuerpo = new FormData();
  if (archivo) cuerpo.append("archivo", archivo, archivo.name);
  if (mensaje) cuerpo.append("mensaje", mensaje);
  // Activa el régimen de exportación de servicios en el motor determinista.
  cuerpo.append("exportacion", exportacion ? "true" : "false");
  // "gasto" cuando el comprobante es una compra (recibo escaneado), no un ingreso propio.
  cuerpo.append("rol", rol);
  // Trazas reales (SSE): el backend las anuncia en /api/salud; sin ellas se usa la simulación.
  const idTraza = opciones.trazas === false ? null : abrirTrazas();
  if (idTraza) cuerpo.append("trace_id", idTraza);

  const respuesta = await fetch(API_URL, { method: "POST", body: cuerpo, headers: { Accept: "application/json" }, signal: controladorAbort?.signal });

  let datos = null;
  try {
    datos = await respuesta.json();
  } catch (error) {
    throw new Error(`Respuesta no interpretable del servidor (HTTP ${respuesta.status}).`);
  }

  if (!respuesta.ok) {
    // El backend responde Problem Details (RFC 7807) con "detail" y "codigo".
    const error = new Error(datos.detail || "El servidor rechazó la solicitud.");
    error.codigo = datos.codigo || `http_${respuesta.status}`;
    throw error;
  }
  return datos;
}

async function enviarFormulario(evento) {
  evento.preventDefault();
  // Las etapas las fija el chip de turno (p. ej. audio simulado); se consumen una sola vez.
  const etapasElegidas = etapasForzadas;
  etapasForzadas = null;
  if (enviando) {

    // Cancelar petición en curso si existe

    if (controladorAbort) {

      controladorAbort.abort();

    }

    bloquear(false);

    return;

  }


  // Si hay una grabación en curso, primero la detenemos: el adjunto queda listo para enviar.
  if (grabando) {
    detenerGrabacion();
    escribir(pista, "Detuve la grabación y adjunté la nota de voz. Pulsa 'Enviar' para analizarla.");
    return;
  }

  const mensaje = inputMensaje ? inputMensaje.value.trim() : "";
  const archivo = adjunto ? adjunto.archivo : null;
  if (!mensaje && !archivo) {
    burbujaError("Escribe una consulta, adjunta una factura XML o graba una nota de voz.");
    if (inputMensaje) inputMensaje.focus();
    return;
  }

  burbujaUsuario(mensaje, archivo);
  if (inputMensaje) inputMensaje.value = "";
  textoUltimaConsulta = mensaje;
  reciboEscaneado = null;
  bloquear(true);

  try {
    const datos = await cajaDeCristal.ejecutar(
      pedirAnalisis(mensaje, archivo),
      etapasElegidas || etapasPara(archivo),
    );
    renderRespuesta(datos);
  } catch (error) {
    burbujaError(`No se pudo completar el análisis: ${error.message}`, error.codigo ? `código: ${error.codigo}` : null);
  } finally {
    bloquear(false);
    if (inputMensaje) inputMensaje.focus();
  }
}

/* ====================== Chips de consulta rápida ========================== */

/** Descarga un asset publicado en /static y lo convierte en un File real del FormData. */
async function archivoDesdeStatic({ ruta, nombre, tipo }) {
  const respuesta = await fetch(ruta, { cache: "no-store" });
  if (!respuesta.ok) {
    throw new Error(`no encontré ${ruta} (HTTP ${respuesta.status})`);
  }
  const blob = await respuesta.blob();
  return new File([blob], nombre, { type: tipo });
}

/** Inyecta la consulta con cifras y la envía igual que si se hubiera escrito. */
function consultaRapidaTexto() {
  quitarAdjunto();
  if (inputMensaje) inputMensaje.value = CONSULTA_RAPIDA_TEXTO;
  formulario.requestSubmit();
}

/** Adjunta la factura DIAN de ejemplo (UBL 2.1) y la procesa sin teclear nada. */
async function consultaRapidaXml() {
  const archivo = await archivoDesdeStatic(XML_DEMO);
  if (!archivoValido(archivo)) return;
  if (inputMensaje) inputMensaje.value = "";
  seleccionarAdjunto(archivo, "xml");
  formulario.requestSubmit();
}

/** Pipeline de voz: con /static/nota_de_voz_demo.mp3 corre Whisper de verdad; si el
 *  asset no existe, envía una transcripción de demostración y muestra las etapas de audio. */
async function consultaRapidaAudio() {
  let archivo = null;
  try {
    archivo = await archivoDesdeStatic(AUDIO_DEMO);
  } catch (error) {
    archivo = null; // Sin audio pregrabado: se usa la transcripción de demostración.
  }
  if (archivo && audioValido(archivo)) {
    if (inputMensaje) inputMensaje.value = "";
    seleccionarAdjunto(archivo, "audio");
    formulario.requestSubmit();
    return;
  }
  quitarAdjunto();
  if (inputMensaje) inputMensaje.value = TRANSCRIPCION_DEMO;
  etapasForzadas = ETAPAS_AUDIO;
  escribir(pista, "{ph-microphone} Nota de voz de demostración: se transcribe y se analiza sin escribir nada.");
  formulario.requestSubmit();
}

const ACCIONES_RAPIDAS = {
  texto: consultaRapidaTexto,
  xml: consultaRapidaXml,
  audio: consultaRapidaAudio,
};


/* ========================================================================== */
/* ¿Por qué este número? · gráfico cascada · simulador · ahorro acumulado      */
/* ========================================================================== */

/** Cifra del motor con count-up y, opcionalmente, botón «¿?» que explica de dónde sale. */
function datoCifra(etiqueta, numero, moneda, clase, claveExplicacion) {
  const caja = dato(etiqueta, dinero(numero, moneda), clase);
  const dd = caja.querySelector("dd");
  if (typeof numero === "number" && Number.isFinite(numero)) {
    dd.dataset.cifra = String(numero);
    dd.dataset.moneda = moneda;
  }
  if (claveExplicacion) {
    const boton = crear("button", "why-btn", "?");
    boton.type = "button";
    boton.dataset.porque = claveExplicacion;
    boton.title = "¿Por qué este número?";
    boton.setAttribute("aria-label", `¿Por qué este número? ${etiqueta}`);
    caja.querySelector("dt").appendChild(boton);
  }
  return caja;
}

/* ------------------------- Explicación de cada cifra ------------------------ */

const TEXTOS_ARTICULOS = {
  107: "Un gasto es deducible si tiene relación de causalidad, necesidad y proporcionalidad con la actividad que genera renta.",
  retencion: "Retención en la fuente a título de renta sobre el pago o abono en cuenta.",
  481: "Los servicios prestados en el país y usados exclusivamente en el exterior están exentos de IVA (literal c).",
  485: "El IVA pagado en compras vinculadas a la actividad es descontable.",
  "616-1": "La factura electrónica de venta es el documento soporte de la operación.",
};

function normalizarArticulos(lista) {
  return (Array.isArray(lista) ? lista : [])
    .map((item) => {
      if (typeof item === "string") return { ref: item, texto: "" };
      if (item && typeof item === "object") return { ref: item.ref || item.articulo || "", texto: item.texto || "" };
      return null;
    })
    .filter((item) => item && item.ref);
}

/** Arma la ficha «¿por qué este número?»: fórmula, artículos del ET y fragmento del RAG.
 *  Si el backend envía `explicaciones[clave]` se usa; si no, se deriva de las cifras del motor. */
function explicarCifra(clave, datos) {
  const c = datos.calculo || {};
  const f = datos.factura || null;
  const moneda = c.moneda || MONEDA_POR_DEFECTO;
  const externa = datos.explicaciones && datos.explicaciones[clave] ? datos.explicaciones[clave] : null;
  const pasos = Array.isArray(c.detalle_calculo) ? c.detalle_calculo : [];
  const refs = Array.isArray(c.referencias_legales) ? c.referencias_legales : [];
  const paso = (patron) => pasos.find((p) => patron.test(String(p.concepto || "")));
  const refsDe = (patron, respaldo) => {
    const halladas = refs.filter((r) => patron.test(String(r)));
    return halladas.length ? halladas.map((r) => ({ ref: String(r), texto: "" })) : respaldo;
  };
  const base = Number(c.base_gravable) || 0;
  const iva = f && Number.isFinite(f.iva_monto) ? f.iva_monto : 0;
  const retencion = Number(c.retencion_fuente) || 0;
  const ahorro = Number(c.ahorro_por_deduccion) || 0;
  const exportacion = c.regimen === "exportacion_servicios";
  const esGasto = c.rol === "gasto";

  let ficha;
  switch (clave) {
    case "base":
      ficha = {
        titulo: esGasto ? "Base gravable del gasto" : "Base gravable",
        valor: base,
        formula:
          (paso(/base/i) && paso(/base/i).formula) ||
          (f
            ? `Valor antes de IVA del comprobante ${[f.tipo_comprobante, f.numero].filter(Boolean).join(" ")}: ${dinero(base, moneda)}`
            : `Cifra extraída de tu mensaje: ${dinero(base, moneda)}`),
        articulos: f ? [{ ref: "Art. 616-1 ET", texto: TEXTOS_ARTICULOS["616-1"] }] : [],
      };
      break;
    case "iva":
      ficha = {
        titulo: esGasto ? "IVA del recibo (descontable)" : "IVA declarado",
        valor: iva,
        formula: base > 0 ? `${dinero(base, moneda)} × ${porcentaje((iva / base) * 100)} = ${dinero(iva, moneda)}` : "IVA informado en el comprobante",
        articulos: exportacion
          ? refsDe(/481/, [{ ref: "Art. 481 ET lit. c", texto: TEXTOS_ARTICULOS[481] }])
          : refsDe(/\b(485|420|468)\b/, [{ ref: "Art. 485 ET", texto: TEXTOS_ARTICULOS[485] }]),
      };
      break;
    case "total":
      ficha = {
        titulo: esGasto ? "Total pagado" : "Total del comprobante",
        valor: f ? f.total : base + iva,
        formula: `${dinero(base, moneda)} + ${dinero(iva, moneda)} (IVA) = ${dinero(base + iva, moneda)}`,
        articulos: [],
      };
      break;
    case "retencion": {
      const encontrado = paso(/retenci/i);
      ficha = {
        titulo: "Retención en la fuente",
        valor: retencion,
        formula: exportacion
          ? "Exportación de servicios: el pagador está en el exterior, no hay retención."
          : esGasto
            ? "No aplica: en una compra el comprador no es el retenido."
            : (encontrado && encontrado.formula) ||
              `${dinero(base, moneda)} × ${porcentaje(tasaRetencionPct(c))} = ${dinero(retencion, moneda)}`,
        articulos: exportacion
          ? refsDe(/481/, [{ ref: "Art. 481 ET lit. c", texto: TEXTOS_ARTICULOS[481] }])
          : refsDe(/\b(383|392|365|401)\b|retenci/i, [{ ref: "Arts. 383 y 392 ET", texto: TEXTOS_ARTICULOS.retencion }]),
      };
      break;
    }
    case "deducible":
      ficha = {
        titulo: "Gasto deducible declarado",
        valor: Number(c.base_deducible) || 0,
        formula: `Gasto extraído de tu mensaje: ${dinero(Number(c.base_deducible) || 0, moneda)}`,
        articulos: refsDe(/\b(107|771)\b/, [{ ref: "Art. 107 ET", texto: TEXTOS_ARTICULOS[107] }]),
      };
      break;
    case "ahorro": {
      const encontrado = paso(/ahorro|deduc/i);
      ficha = {
        titulo: "Ahorro fiscal por deducción",
        valor: ahorro,
        formula:
          c.es_deducible === false
            ? "El gasto no es deducible: no hay ahorro que estimar."
            : (encontrado && encontrado.formula) ||
              `${dinero(Number(c.base_deducible) || 0, moneda)} × ${porcentaje(tasaMarginalPct(c))} (tasa marginal) = ${dinero(ahorro, moneda)}`,
        articulos: refsDe(/\b(107|771)\b/, [{ ref: "Art. 107 ET", texto: TEXTOS_ARTICULOS[107] }]),
      };
      break;
    }
    default: {
      const encontrado = paso(/neto/i);
      const neto = Number(c.costo_neto);
      ficha = {
        titulo: "Total neto a recibir",
        valor: neto,
        formula:
          (encontrado && encontrado.formula) ||
          (Math.abs(neto - (base - retencion)) < 1
            ? `${dinero(base, moneda)} − ${dinero(retencion, moneda)} (retención) = ${dinero(neto, moneda)}`
            : `Neto calculado por tax_engine.py: ${dinero(neto, moneda)}`),
        articulos: refsDe(/\b(383|392|365)\b|retenci/i, [{ ref: "Arts. 383 y 392 ET", texto: TEXTOS_ARTICULOS.retencion }]),
      };
    }
  }

  const sustento = datos.sustento_legal && datos.sustento_legal.fragmento ? datos.sustento_legal : null;
  ficha.rag =
    clave === "base" || clave === "total"
      ? null
      : sustento
        ? { titulo: sustento.titulo, fuente: sustento.fuente, puntaje: sustento.puntaje, texto: sustento.fragmento }
        : null;
  ficha.origen = "derivada de las cifras del motor determinista";

  if (externa) {
    if (externa.formula) ficha.formula = String(externa.formula);
    const articulos = normalizarArticulos(externa.articulos);
    if (articulos.length) ficha.articulos = articulos;
    const rag = externa.fragmento_rag || externa.rag;
    if (rag && (rag.texto || rag.fragmento)) {
      ficha.rag = { titulo: rag.titulo, fuente: rag.fuente, puntaje: rag.puntaje, texto: rag.texto || rag.fragmento };
    }
    ficha.origen = "explicación entregada por el backend";
  }
  ficha.moneda = moneda;
  return ficha;
}

function construirPorque(clave, datos, alCerrar) {
  const ficha = explicarCifra(clave, datos);
  const caja = crear("div", "why__caja");

  const cabecera = crear("div", "why__head");
  cabecera.append(crear("span", "why__tag", "¿Por qué este número?"), crear("strong", null, ficha.titulo));
  const cerrar = crear("button", "why__cerrar", "×");
  cerrar.type = "button";
  cerrar.setAttribute("aria-label", "Cerrar explicación");
  cerrar.addEventListener("click", alCerrar);
  cabecera.appendChild(cerrar);
  caja.appendChild(cabecera);

  caja.appendChild(crear("div", "why__valor", dinero(ficha.valor, ficha.moneda)));

  const seccionFormula = crear("div", "why__sec");
  seccionFormula.append(crear("span", "why__label", "Fórmula"), crear("code", "why__formula", ficha.formula));
  caja.appendChild(seccionFormula);

  if (ficha.articulos.length) {
    const seccion = crear("div", "why__sec");
    const lista = crear("ul", "why__arts");
    ficha.articulos.forEach((articulo) => {
      const item = crear("li");
      item.appendChild(crear("b", null, articulo.ref));
      if (articulo.texto) item.appendChild(document.createTextNode(` — ${articulo.texto}`));
      lista.appendChild(item);
    });
    seccion.append(crear("span", "why__label", "Artículos del Estatuto Tributario"), lista);
    caja.appendChild(seccion);
  }

  if (ficha.rag && ficha.rag.texto) {
    const seccion = crear("div", "why__sec");
    const similitud = ficha.rag.puntaje ? ` · similitud ${ficha.rag.puntaje}` : "";
    seccion.append(
      crear("span", "why__label", `Fragmento recuperado por el RAG${similitud}`),
      crear("blockquote", "why__rag", recortar(String(ficha.rag.texto), 340)),
    );
    if (ficha.rag.titulo || ficha.rag.fuente) {
      seccion.appendChild(
        crear("span", "why__fuente", [ficha.rag.titulo, ficha.rag.fuente].filter(Boolean).join(" · ")),
      );
    }
    caja.appendChild(seccion);
  }

  caja.appendChild(
    crear("p", "why__pie", `Origen: ${ficha.origen}. La IA clasifica y cita; el cálculo lo hace tax_engine.py.`),
  );
  return caja;
}

function activarPorques(contenedorHechos, panel, datos) {
  let abierta = null;
  const cerrar = () => {
    panel.hidden = true;
    panel.replaceChildren();
    contenedorHechos.querySelectorAll(".fact--activo").forEach((nodo) => nodo.classList.remove("fact--activo"));
    abierta = null;
  };
  contenedorHechos.addEventListener("click", (evento) => {
    const objetivo = evento.target;
    const boton = objetivo && typeof objetivo.closest === "function" ? objetivo.closest(".why-btn") : null;
    if (!boton) return;
    const clave = boton.dataset.porque;
    if (abierta === clave) {
      cerrar();
      return;
    }
    cerrar();
    abierta = clave;
    const caja = boton.closest(".fact");
    if (caja) caja.classList.add("fact--activo");
    panel.appendChild(construirPorque(clave, datos, cerrar));
    panel.hidden = false;
  });
}

/** B) Los valores del motor determinista (con count-up y «¿por qué este número?»). */
function bloqueMatematica(datos) {
  const calculo = datos.calculo;
  const factura = datos.factura;
  const moneda = calculo.moneda || MONEDA_POR_DEFECTO;
  const esGasto = calculo.rol === "gasto";
  const { seccion, cuerpo } = bloque(
    "math",
    "B",
    `Matemática determinista · tax_engine.py · ${moneda}`,
    chip(esGasto ? "rol gasto · sin retención" : `retención ${porcentaje(calculo.tasa_retencion)}`),
  );

  const declarado = calculo.origen_gasto === "declarado_por_usuario";
  const hechos = crear("dl", "facts");
  const etiquetaBase = esGasto
    ? "Base gravable del gasto"
    : declarado
      ? factura
        ? "Ingreso facturado (base imponible)"
        : "Ingreso declarado (base imponible)"
      : "Base gravable";
  hechos.appendChild(datoCifra(etiquetaBase, calculo.base_gravable, moneda, "", "base"));
  if (factura) {
    // Sólo tiene sentido con un comprobante adjunto: sin XML no hay IVA ni total que auditar.
    hechos.append(
      datoCifra(esGasto ? "IVA del recibo (descontable)" : "IVA declarado", factura.iva_monto, moneda, "", "iva"),
      datoCifra(esGasto ? "Total pagado en el recibo" : "Total del comprobante", factura.total, moneda, "", "total"),
    );
  }
  hechos.append(
    datoCifra(
      esGasto
        ? "Retención en la fuente (no aplica: eres el comprador)"
        : `Retención en la fuente (${porcentaje(calculo.tasa_retencion)})`,
      calculo.retencion_fuente,
      moneda,
      "fact--destacado",
      "retencion",
    ),
  );

  if (declarado) {
    hechos.appendChild(
      datoCifra("Gasto deducible declarado", calculo.base_deducible, moneda, "fact--declarado", "deducible"),
    );
  }

  hechos.appendChild(
    datoCifra(
      `Ahorro fiscal por deducción (${porcentaje(calculo.tasa_marginal_renta)} marginal)`,
      calculo.ahorro_por_deduccion,
      moneda,
      "fact--destacado",
      "ahorro",
    ),
  );
  if (!esGasto) {
    hechos.appendChild(datoCifra("Total neto a recibir", calculo.costo_neto, moneda, "fact--destacado", "neto"));
  }
  cuerpo.appendChild(hechos);

  const porque = crear("div", "why");
  porque.hidden = true;
  cuerpo.appendChild(porque);
  activarPorques(hechos, porque, datos);

  if (Array.isArray(calculo.detalle_calculo) && calculo.detalle_calculo.length > 0) {
    const formulas = crear("div", "formulas");
    calculo.detalle_calculo.forEach((paso) => {
      const linea = crear("p", "formula");
      linea.append(crear("b", null, `${paso.concepto}: `), document.createTextNode(paso.formula));
      formulas.appendChild(linea);
    });
    cuerpo.appendChild(formulas);
  }

  return seccion;
}

/* ------------------------------ Gráfico cascada ----------------------------- */

/** Pasos del gráfico: ingreso → (IVA) → retención → (IVA a la DIAN) → neto. Siempre cuadra con el neto del motor. */
function pasosCascada(datos) {
  const c = datos.calculo;
  if (!c) return null;
  const f = datos.factura;
  const base = Number(c.base_gravable) || 0;
  const iva = f && Number.isFinite(f.iva_monto) ? Math.max(0, f.iva_monto) : 0;
  const retencion = Number(c.retencion_fuente) || 0;
  const ahorro = Number(c.ahorro_por_deduccion) || 0;
  if (base <= 0) return null;

  const pasos = [];
  if (c.rol === "gasto") {
    const total = base + iva;
    pasos.push({ etiqueta: "Total pagado", sub: "base + IVA", valor: total, tipo: "total" });
    if (iva > 0) pasos.push({ etiqueta: "IVA descontable", sub: "Art. 485 ET", valor: -iva, tipo: "baja" });
    if (ahorro > 0) {
      pasos.push({ etiqueta: "Ahorro fiscal", sub: `${porcentaje(tasaMarginalPct(c))} marginal`, valor: -ahorro, tipo: "baja" });
    }
    pasos.push({ etiqueta: "Costo real", sub: "tras beneficios", valor: total - (iva > 0 ? iva : 0) - ahorro, tipo: "total" });
    return pasos;
  }

  pasos.push({ etiqueta: "Ingreso", sub: "base gravable", valor: base, tipo: "total" });
  if (iva > 0) pasos.push({ etiqueta: "+ IVA", sub: "facturado", valor: iva, tipo: "sube" });
  pasos.push({
    etiqueta: "− Retención",
    sub: retencion > 0 ? porcentaje(tasaRetencionPct(c)) : "no aplica",
    valor: -retencion,
    tipo: "baja",
  });
  const acumulado = base + iva - retencion;
  const neto = Number.isFinite(c.costo_neto) ? c.costo_neto : acumulado;
  const diferencia = neto - acumulado;
  if (Math.abs(diferencia) >= 1) {
    const esIva = iva > 0 && Math.abs(diferencia + iva) < 1;
    pasos.push({
      etiqueta: esIva ? "− IVA a la DIAN" : "Ajuste",
      sub: esIva ? "se traslada" : "otros",
      valor: diferencia,
      tipo: diferencia < 0 ? "baja" : "sube",
    });
  }
  pasos.push({ etiqueta: "Neto", sub: "a recibir", valor: neto, tipo: "total" });
  return pasos;
}

function dibujarCascada(pasos, moneda) {
  const W = 640;
  const H = 258;
  const M = { t: 36, b: 50, l: 14, r: 14 };
  const altoPlot = H - M.t - M.b;
  const anchoPlot = W - M.l - M.r;

  let corriente = 0;
  const barras = pasos.map((paso) => {
    let desde;
    let hasta;
    if (paso.tipo === "total") {
      desde = 0;
      hasta = paso.valor;
      corriente = paso.valor;
    } else if (paso.valor >= 0 && paso.tipo !== "baja") {
      desde = corriente;
      hasta = corriente + paso.valor;
      corriente = hasta;
    } else {
      hasta = corriente;
      desde = corriente + paso.valor;
      corriente = desde;
    }
    return { ...paso, desde, hasta, fin: corriente };
  });

  const maximo = Math.max(1, ...barras.map((b) => Math.max(b.desde, b.hasta)));
  const y = (v) => M.t + altoPlot * (1 - v / maximo);
  const ranura = anchoPlot / barras.length;
  const ancho = Math.min(84, ranura * 0.62);

  const descripcion = barras
    .map((b) => `${b.etiqueta.replace(/^[+−]\s*/, "")}: ${dinero(Math.round(b.valor), moneda)}`)
    .join("; ");
  const svg = svgEl("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "cas",
    role: "img",
    "aria-label": `Gráfico cascada. ${descripcion}`,
  });
  svg.appendChild(svgEl("line", { x1: M.l, x2: W - M.r, y1: y(0), y2: y(0), class: "cas__eje" }));

  barras.forEach((b, i) => {
    const cx = M.l + ranura * (i + 0.5);
    const x = cx - ancho / 2;
    const yAlto = y(Math.max(b.desde, b.hasta));
    const yBajo = y(Math.min(b.desde, b.hasta));
    const alto = Math.max(2.5, yBajo - yAlto);
    const variante = b.tipo === "total" ? "total" : b.tipo === "baja" ? "baja" : "sube";
    const ultimo = i === barras.length - 1;

    const rect = svgEl("rect", {
      x,
      y: yAlto,
      width: ancho,
      height: alto,
      rx: 5,
      class: `cas__barra cas__barra--${variante}${ultimo ? " cas__barra--final" : ""}`,
    });
    rect.style.setProperty("--i", String(i));
    rect.appendChild(svgEl("title", {}, `${b.etiqueta}: ${dinero(Math.round(b.valor), moneda)}`));
    svg.appendChild(rect);

    if (i < barras.length - 1) {
      const xSiguiente = M.l + ranura * (i + 1.5) - ancho / 2;
      const conector = svgEl("line", {
        x1: x + ancho,
        x2: xSiguiente,
        y1: y(b.fin),
        y2: y(b.fin),
        class: "cas__conector",
      });
      conector.style.setProperty("--i", String(i));
      svg.appendChild(conector);
    }

    const signo = b.tipo === "baja" ? -1 : 1;
    const valorAbs = Math.abs(b.valor);
    const textoValor = svgEl("text", {
      x: cx,
      y: yAlto - 9,
      "text-anchor": "middle",
      class: `cas__valor cas__valor--${variante}`,
    });
    textoValor.style.setProperty("--i", String(i));
    textoValor.textContent = copCorto(signo * valorAbs);
    contarHasta(textoValor, valorAbs, (v) => copCorto(signo * v), { desde: 0, duracion: 900, retraso: 250 + i * 150 });
    svg.appendChild(textoValor);

    svg.appendChild(svgEl("text", { x: cx, y: H - 27, "text-anchor": "middle", class: "cas__etiqueta" }, b.etiqueta));
    if (b.sub) svg.appendChild(svgEl("text", { x: cx, y: H - 12, "text-anchor": "middle", class: "cas__sub" }, b.sub));
  });

  return svg;
}

function bloqueCascada(datos) {
  const pasos = pasosCascada(datos);
  if (!pasos || pasos.length < 3) return null;
  const moneda = datos.calculo.moneda || MONEDA_POR_DEFECTO;
  const esGasto = datos.calculo.rol === "gasto";
  const { seccion, cuerpo } = bloque(
    "cascada",
    "{ph-chart-bar}",
    esGasto ? "De lo que pagas al costo real · gráfico cascada" : "Del ingreso a tu bolsillo · gráfico cascada",
    chip(esGasto ? "compra → ahorro → costo real" : "ingreso → retención → neto"),
  );
  cuerpo.appendChild(dibujarCascada(pasos, moneda));
  return seccion;
}

/* --------------------------- Simulador «¿Y si…?» --------------------------- */

let contadorSimuladores = 0;

function bloqueSimulador(datos) {
  const c = datos.calculo;
  const moneda = c.moneda || MONEDA_POR_DEFECTO;
  const esGasto = c.rol === "gasto";
  const exportacion = c.regimen === "exportacion_servicios";
  const fraccionRet = esGasto || exportacion ? 0 : tasaRetencionPct(c) / 100;
  const fraccionMarg = tasaMarginalPct(c) / 100;
  const deducible = c.es_deducible !== false;
  const ingreso0 = esGasto ? 0 : Math.max(0, Math.round(Number(c.base_gravable) || 0));
  const gasto0 = Math.max(0, Math.round(Number(esGasto ? c.base_gravable : c.base_deducible) || 0));
  const ret0 = Number(c.retencion_fuente) || 0;
  const ahorro0 = Number(c.ahorro_por_deduccion) || 0;
  const factorNeto =
    !esGasto && ingreso0 > 0 && Number.isFinite(c.costo_neto)
      ? acotar((c.costo_neto - (ingreso0 - ret0)) / ingreso0, -1, 1)
      : 0;
  const motor0 = {
    ret: ret0,
    ahorro: ahorro0,
    neto: esGasto ? gasto0 - ahorro0 : Number.isFinite(c.costo_neto) ? c.costo_neto : ingreso0 - ret0,
  };

  const calcularLocal = (ingreso, gasto) => {
    const ret = ingreso * fraccionRet;
    const ahorro = deducible ? gasto * fraccionMarg : 0;
    const neto = esGasto ? gasto - ahorro : ingreso - ret + ingreso * factorNeto;
    return { ret, ahorro, neto };
  };

  const id = `sim${(contadorSimuladores += 1)}`;
  const chipModo = chip(backendSimulador ? "motor determinista" : "≈ estimación local", backendSimulador ? "ok" : "warn");
  const { seccion, cuerpo } = bloque("sim", "?", "¿Y si…? Simulador en vivo", chipModo);

  const controles = crear("div", "sim__controles");
  const crearControl = (clave, etiqueta, valor, tope) => {
    const fila = crear("div", "sim__control");
    const rotulo = crear("label", null, etiqueta);
    rotulo.htmlFor = `${id}_${clave}`;
    const rango = crear("input", "sim__rango");
    rango.type = "range";
    rango.id = `${id}_${clave}`;
    rango.min = "0";
    rango.max = String(tope);
    rango.step = String(tope >= 20000000 ? 100000 : tope >= 5000000 ? 50000 : 10000);
    rango.value = String(Math.min(valor, tope));
    const salida = crear("output", "sim__valor", dinero(valor, moneda));
    salida.htmlFor = rango.id;
    fila.append(rotulo, rango, salida);
    controles.appendChild(fila);
    return { rango, salida };
  };

  const topeGasto = redondearArriba(Math.max(gasto0 * 3, ingreso0, 2000000), 500000);
  const topeIngreso = redondearArriba(Math.max(ingreso0 * 3, 5000000), 1000000);
  const ctrlIngreso = esGasto ? null : crearControl("ingreso", "Ingreso facturado", ingreso0, topeIngreso);
  const ctrlGasto = crearControl("gasto", esGasto ? "Valor del gasto" : "Gasto deducible", gasto0, topeGasto);
  cuerpo.appendChild(controles);

  const salidas = crear("div", "sim__salidas");
  const nodos = {};
  const definiciones = [
    ["ret", "Retención en la fuente"],
    ["ahorro", "Ahorro fiscal"],
    ["neto", esGasto ? "Costo efectivo (gasto − ahorro)" : "Neto a recibir"],
  ];
  definiciones.forEach(([clave, etiqueta]) => {
    const caja = crear("div", `sim__salida sim__salida--${clave}`);
    const numero = crear("strong", "sim__num", dinero(0, moneda));
    const delta = crear("span", "sim__delta", "sin cambio");
    caja.append(crear("span", "sim__etiqueta", etiqueta), numero, delta);
    salidas.appendChild(caja);
    nodos[clave] = { numero, delta };
  });
  cuerpo.appendChild(salidas);

  const pie = crear("div", "sim__pie");
  pie.appendChild(
    crear(
      "span",
      null,
      `Tarifas de esta consulta: ${porcentaje(tasaRetencionPct(c))} de retención · ${porcentaje(tasaMarginalPct(c))} marginal. ` +
        "Mueve los controles y mira cómo cambian las cifras.",
    ),
  );
  const reiniciar = crear("button", "sim__reiniciar", "{ph-arrow-counter-clockwise} Restablecer");
  reiniciar.type = "button";
  pie.appendChild(reiniciar);
  cuerpo.appendChild(pie);

  const pintar = (resultado, duracion) => {
    Object.keys(nodos).forEach((clave) => {
      animarDinero(nodos[clave].numero, Math.round(resultado[clave]), moneda, { duracion });
      const diferencia = resultado[clave] - motor0[clave];
      nodos[clave].delta.textContent = conSigno(diferencia, moneda);
      nodos[clave].delta.dataset.signo = Math.round(diferencia) === 0 ? "0" : diferencia > 0 ? "+" : "-";
    });
  };

  const actualizarRangos = () => {
    [ctrlIngreso, ctrlGasto].forEach((ctrl) => {
      if (!ctrl) return;
      const pct = (Number(ctrl.rango.value) / Number(ctrl.rango.max)) * 100;
      ctrl.rango.style.setProperty("--pct", `${pct}%`);
      ctrl.salida.textContent = dinero(Number(ctrl.rango.value), moneda);
    });
  };

  let servidorActivo = backendSimulador;
  let temporizador = null;
  let version = 0;
  const marcarModo = (verificado) => {
    escribir(chipModo, verificado ? "{ph-check} verificado por el motor" : "≈ estimación local");
    chipModo.className = verificado ? "chip chip--ok" : "chip chip--warn";
  };

  const verificar = async (ingreso, gasto) => {
    const mia = (version += 1);
    try {
      const respuesta = await fetch(SIMULAR_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          ingreso,
          gasto,
          rol: c.rol || "ingreso",
          exportacion,
          categoria_concepto: c.categoria_concepto || null,
          es_deducible: deducible,
        }),
      });
      if (!respuesta.ok) throw new Error(`HTTP ${respuesta.status}`);
      const exacto = await respuesta.json();
      if (mia !== version) return;
      const resultado = {
        ret: Number.isFinite(exacto.retencion_fuente) ? exacto.retencion_fuente : 0,
        ahorro: Number.isFinite(exacto.ahorro_por_deduccion) ? exacto.ahorro_por_deduccion : 0,
        neto: esGasto ? gasto - (Number(exacto.ahorro_por_deduccion) || 0) : Number(exacto.costo_neto),
      };
      if (!Number.isFinite(resultado.neto)) throw new Error("respuesta sin costo_neto");
      pintar(resultado, 300);
      marcarModo(true);
    } catch (error) {
      servidorActivo = false;
      marcarModo(false);
    }
  };

  const alMover = () => {
    actualizarRangos();
    const ingreso = ctrlIngreso ? Number(ctrlIngreso.rango.value) : 0;
    const gasto = Number(ctrlGasto.rango.value);
    pintar(calcularLocal(ingreso, gasto), 380);
    if (servidorActivo) {
      marcarModo(false);
      clearTimeout(temporizador);
      temporizador = setTimeout(() => verificar(ingreso, gasto), 350);
    }
  };

  [ctrlIngreso, ctrlGasto].forEach((ctrl) => {
    if (ctrl) ctrl.rango.addEventListener("input", alMover);
  });
  reiniciar.addEventListener("click", () => {
    if (ctrlIngreso) ctrlIngreso.rango.value = String(Math.min(ingreso0, topeIngreso));
    ctrlGasto.rango.value = String(Math.min(gasto0, topeGasto));
    actualizarRangos();
    version += 1;
    pintar(motor0, 500);
    marcarModo(false);
    chipModo.textContent = servidorActivo ? "motor determinista" : "≈ estimación local";
    chipModo.className = servidorActivo ? "chip chip--ok" : "chip chip--warn";
  });

  actualizarRangos();
  pintar(motor0, 1000);
  return seccion;
}

/* --------------------------- Ahorro acumulado ------------------------------- */

const estadoAhorro = { total: 0, analisis: 0, vistos: [] };

/**
 * Elimina cualquier rastro persistente de actividad financiera. Se conserva
 * únicamente `CLAVE_NIT` (identificación del calendario, no una cifra): todo lo
 * demás bajo `tributun:*` —ahorro de años anteriores, historiales legados— se
 * borra al arrancar y al pulsar «reiniciar».
 */
function limpiarAlmacenFinanciero() {
  try {
    const almacen = window.localStorage;
    const sobrantes = [];
    for (let i = 0; i < almacen.length; i += 1) {
      const clave = almacen.key(i);
      if (!clave) continue;
      const deAhorro = clave === CLAVE_AHORRO || clave.startsWith(`${CLAVE_AHORRO}:`);
      if (deAhorro || (clave.startsWith("tributun:") && clave !== CLAVE_NIT)) {
        sobrantes.push(clave);
      }
    }
    sobrantes.forEach((clave) => almacen.removeItem(clave));
  } catch (error) {
    /* modo privado o almacenamiento bloqueado: no hay persistencia que limpiar */
  }
}

/**
 * Deja la sesión financiera en cero: purga el almacenamiento, vacía el historial
 * en memoria, resetea el contador de ahorro y refresca los contadores visibles.
 * Es la única fuente de verdad del arranque y del botón `#ahorro_reiniciar`.
 */
function limpiarSesionFinanciera() {
  limpiarAlmacenFinanciero();
  historialSesion = [];
  estadoAhorro.total = 0;
  estadoAhorro.analisis = 0;
  estadoAhorro.vistos = [];
  actualizarContadorExcel();
  pintarAhorro(false, 0);
}

function pintarAhorro(animar, incremento) {
  const franja = $("ahorro_acumulado");
  if (!franja) return;
  if (estadoAhorro.total <= 0) {
    franja.hidden = true;
    franja.classList.remove("ahorro--pulso");
    franja.querySelectorAll(".ahorro__mas").forEach((nodo) => nodo.remove());
    const total = $("ahorro_total");
    if (total) {
      delete total.dataset.valor;
      // Cancela una animación en curso y deja la cifra en cero de inmediato.
      contarHasta(total, 0, (v) => dinero(Math.round(v), "COP"), { desde: 0, duracion: 1 });
    }
    escribir($("ahorro_meta"), "");
    return;
  }
  const total = $("ahorro_total");
  const previo = total ? Number(total.dataset.valor) || 0 : 0;
  franja.hidden = false;
  if (total) {
    total.dataset.valor = String(estadoAhorro.total);
    if (animar) {
      contarHasta(total, estadoAhorro.total, (v) => dinero(Math.round(v), "COP"), { desde: previo, duracion: 1300 });
    } else {
      total.textContent = dinero(estadoAhorro.total, "COP");
    }
  }
  escribir($("ahorro_meta"), `· ${estadoAhorro.analisis} ${estadoAhorro.analisis === 1 ? "análisis" : "análisis"} este año`);
  if (animar && incremento > 0) {
    franja.classList.remove("ahorro--pulso");
    void franja.offsetWidth; // reinicia la animación
    franja.classList.add("ahorro--pulso");
    const mas = crear("span", "ahorro__mas", `+${dinero(Math.round(incremento), "COP")}`);
    franja.appendChild(mas);
    setTimeout(() => mas.remove(), 1900);
  }
}

/** Suma un ahorro una sola vez por análisis (la huella evita contar dos veces la misma consulta). */
function registrarAhorro(huella, valor) {
  const clave = huellaDe(huella);
  if (estadoAhorro.vistos.includes(clave)) return false;
  estadoAhorro.vistos.push(clave);
  if (estadoAhorro.vistos.length > 300) estadoAhorro.vistos.shift();
  estadoAhorro.analisis += 1;
  const incremento = Number.isFinite(valor) && valor > 0 ? valor : 0;
  estadoAhorro.total += incremento;
  pintarAhorro(true, incremento);
  return true;
}

function registrarAhorroDeAnalisis(datos) {
  const c = datos && datos.calculo;
  if (!c) return;
  const f = datos.factura || {};
  const huella = [textoUltimaConsulta, f.numero, f.cufe, c.base_gravable, c.base_deducible, c.ahorro_por_deduccion, c.rol].join("|");
  registrarAhorro(huella, Number(c.ahorro_por_deduccion));
}

function iniciarAhorro() {
  const reiniciar = $("ahorro_reiniciar");
  if (reiniciar) reiniciar.addEventListener("click", limpiarSesionFinanciera);
  limpiarSesionFinanciera();
}


/* ========================================================================== */
/* Calendario tributario personalizado por NIT (DIAN 2026)                     */
/* Fuentes: calendario DIAN 2026 (comunicado de prensa 090 del 30-jun-2026),    */
/* INCP y Gerencie. Siempre se invita a verificar en dian.gov.co.               */
/* ========================================================================== */

const fechasIso = (mes, ...dias) => dias.map((dia) => `2026-${mes}-${String(dia).padStart(2, "0")}`);

/* Renta personas naturales (año gravable 2025): 50 fechas, una por cada par de últimos dígitos
 * del NIT (01-02, 03-04, … 97-98, 99-00). */
const CAL_RENTA_2026 = [
  ...fechasIso("08", 12, 13, 14, 18, 19, 20, 21, 24, 25, 26, 27, 28, 31),
  ...fechasIso("09", 1, 2, 3, 4, 7, 8, 9, 10, 11, 14, 15, 16, 17, 18, 21, 22, 23, 24, 25, 28),
  ...fechasIso("10", 1, 2, 5, 6, 7, 8, 9, 13, 14, 15, 16, 19, 20, 21, 22, 23, 26),
];

/* IVA y retención en la fuente: una fecha por último dígito del NIT, en el orden 1,2,…,9,0. */
const VENCE_NOVIEMBRE = ["2026-11-11", "2026-11-12", "2026-11-13", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20", "2026-11-23", "2026-11-24", "2026-11-25"];
const VENCE_DICIEMBRE = ["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23"];
const VENCE_ENERO_2027 = ["2027-01-13", "2027-01-14", "2027-01-15", "2027-01-18", "2027-01-19", "2027-01-20", "2027-01-21", "2027-01-22", "2027-01-25", "2027-01-26"];

const CAL_PERIODOS = {
  iva: {
    icono: "{ph-calculator}",
    titulo: "IVA (si eres responsable)",
    periodos: [
      { periodo: "bimestre sep–oct 2026", vence: VENCE_NOVIEMBRE },
      { periodo: "bimestre nov–dic 2026", vence: VENCE_ENERO_2027 },
    ],
  },
  retencion: {
    icono: "{ph-scissors}",
    titulo: "Retención en la fuente (si eres agente retenedor)",
    periodos: [
      { periodo: "octubre 2026", vence: VENCE_NOVIEMBRE },
      { periodo: "noviembre 2026", vence: VENCE_DICIEMBRE },
      { periodo: "diciembre 2026", vence: VENCE_ENERO_2027 },
    ],
  },
};

const formatoFechaLarga = new Intl.DateTimeFormat("es-CO", {
  weekday: "long",
  day: "numeric",
  month: "long",
  year: "numeric",
});

function aFechaLocal(iso) {
  const [anio, mes, dia] = iso.split("-").map(Number);
  return new Date(anio, mes - 1, dia);
}

function inicioDelDia(fecha) {
  return new Date(fecha.getFullYear(), fecha.getMonth(), fecha.getDate());
}

function diasEntre(desde, hasta) {
  return Math.round((inicioDelDia(hasta) - inicioDelDia(desde)) / 86400000);
}

/** Dígito de verificación del NIT (módulo 11, pesos DIAN). */
function digitoVerificacion(base) {
  const pesos = [3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71];
  const digitos = String(base).replace(/\D/g, "").split("").reverse();
  if (digitos.length === 0 || digitos.length > pesos.length) return null;
  const suma = digitos.reduce((acumulado, digito, indice) => acumulado + Number(digito) * pesos[indice], 0);
  const resto = suma % 11;
  return resto > 1 ? 11 - resto : resto;
}

/** Interpreta «900123456-8», «9001234568» o una cédula; el calendario usa los dígitos SIN el DV. */
function parsearNit(texto) {
  const crudo = String(texto || "").trim();
  if (!crudo) return null;
  let base;
  let dv = null;
  const conGuion = crudo.match(/^([\d.\s]+)\s*-\s*(\d)$/);
  if (conGuion) {
    base = conGuion[1].replace(/\D/g, "");
    dv = Number(conGuion[2]);
  } else {
    const digitos = crudo.replace(/\D/g, "");
    if (digitos.length >= 7 && digitoVerificacion(digitos.slice(0, -1)) === Number(digitos.slice(-1))) {
      base = digitos.slice(0, -1);
      dv = Number(digitos.slice(-1));
    } else {
      base = digitos;
    }
  }
  if (base.length < 5 || base.length > 12) return null;
  const calculado = digitoVerificacion(base);
  return {
    base,
    dv: dv === null ? calculado : dv,
    ultimo: Number(base.slice(-1)),
    ultimosDos: Number(base.slice(-2)),
    legible: `${Number(base).toLocaleString("es-CO")}-${dv === null ? calculado : dv}`,
  };
}

/** Un NIT por defecto para el calendario: el del emisor si es una venta, o el último guardado. */
function nitDe(datos) {
  const factura = datos && datos.factura;
  const esGasto = datos && datos.calculo && datos.calculo.rol === "gasto";
  if (factura && factura.emisor_nit && !esGasto) return String(factura.emisor_nit);
  return almacenLeer(CLAVE_NIT) || "";
}

function estadoVencimiento(fechaIso, hoy) {
  const dias = diasEntre(hoy, aFechaLocal(fechaIso));
  const plural = (n) => (Math.abs(n) === 1 ? "día" : "días");
  if (dias < 0) return { clave: "vencida", dias, texto: `Vencida hace ${-dias} ${plural(dias)}` };
  if (dias === 0) return { clave: "hoy", dias, texto: "Vence HOY" };
  if (dias <= 7) return { clave: "pronto", dias, texto: `Vence en ${dias} ${plural(dias)}` };
  return { clave: "ok", dias, texto: `Faltan ${dias} días` };
}

/** Vencimientos que le tocan a un NIT: renta (2 últimos dígitos) + IVA y retención (último dígito). */
function calcularVencimientos(nit, hoy = new Date()) {
  if (!nit) return [];
  const filas = [];
  const dosDigitos = String(nit.ultimosDos).padStart(2, "0");
  const indicePar = nit.ultimosDos === 0 ? 49 : Math.floor((nit.ultimosDos - 1) / 2);
  filas.push({
    clave: "renta",
    icono: "{ph-receipt}",
    titulo: "Declaración de renta · personas naturales",
    detalle: `año gravable 2025 · terminación ${dosDigitos}`,
    fecha: CAL_RENTA_2026[indicePar],
  });

  const indiceDigito = nit.ultimo === 0 ? 9 : nit.ultimo - 1;
  ["iva", "retencion"].forEach((clave) => {
    const definicion = CAL_PERIODOS[clave];
    const siguiente =
      definicion.periodos.find((periodo) => diasEntre(hoy, aFechaLocal(periodo.vence[indiceDigito])) >= 0) ||
      definicion.periodos[definicion.periodos.length - 1];
    filas.push({
      clave,
      icono: definicion.icono,
      titulo: definicion.titulo,
      detalle: `${siguiente.periodo} · terminación ${nit.ultimo}`,
      fecha: siguiente.vence[indiceDigito],
    });
  });
  return filas.map((fila) => ({ ...fila, estado: estadoVencimiento(fila.fecha, hoy) }));
}

function mesesDeRetraso(fechaIso, hoy) {
  const vence = aFechaLocal(fechaIso);
  let meses = (hoy.getFullYear() - vence.getFullYear()) * 12 + (hoy.getMonth() - vence.getMonth());
  if (hoy.getDate() > vence.getDate()) meses += 1;
  return Math.max(1, meses);
}

/** Sanción por extemporaneidad: 5 % por mes o fracción (máx. 100 %), nunca menos de 10 UVT (Arts. 641 y 639 ET). */
function estimarSancion(valorACargo, meses) {
  const minima = SANCION_MINIMA_UVT * UVT_2025;
  const porcentajeSancion = Math.min(100, 5 * meses);
  const calculada = valorACargo > 0 ? (valorACargo * porcentajeSancion) / 100 : 0;
  return { minima, porcentaje: porcentajeSancion, calculada, aplicada: Math.max(minima, calculada), meses };
}

function textoSancion(fila, valorACargo, hoy) {
  const minima = SANCION_MINIMA_UVT * UVT_2025;
  if (fila.estado.clave === "vencida") {
    const s = estimarSancion(valorACargo, mesesDeRetraso(fila.fecha, hoy));
    return valorACargo > 0
      ? `Sanción por extemporaneidad estimada: ${dinero(Math.round(s.aplicada), "COP")} ` +
          `(${s.porcentaje}% = 5% × ${s.meses} mes${s.meses === 1 ? "" : "es"} sobre ${dinero(Math.round(valorACargo), "COP")}; ` +
          `mínima ${SANCION_MINIMA_UVT} UVT = ${dinero(minima, "COP")} · Arts. 641 y 639 ET)`
      : `Sanción mínima por extemporaneidad: ${dinero(minima, "COP")} (${SANCION_MINIMA_UVT} UVT · Art. 639 ET) ` +
          `más 5% por mes o fracción del valor a cargo (Art. 641 ET). Escribe el valor para estimarla.`;
  }
  return `Si presentas tarde: mínimo ${dinero(minima, "COP")} (${SANCION_MINIMA_UVT} UVT) + 5% mensual del valor a cargo (Art. 641 ET).`;
}

function bloqueCalendario({ nit = "", valor = 0 } = {}) {
  const chipResumen = chip("ingresa tu NIT", "warn");
  const { seccion, cuerpo } = bloque("cal", "{ph-calendar-blank}", "Calendario tributario · personalizado por NIT", chipResumen);

  const entrada = crear("div", "cal__entrada");
  const campoNit = crear("input", "cal__input");
  campoNit.type = "text";
  campoNit.inputMode = "numeric";
  campoNit.maxLength = 18;
  campoNit.placeholder = "Tu NIT o cédula · ej. 900123456-8";
  campoNit.value = nit || almacenLeer(CLAVE_NIT) || "";
  campoNit.setAttribute("aria-label", "NIT o cédula para el calendario tributario");

  const campoValor = crear("input", "cal__input cal__input--valor");
  campoValor.type = "text";
  campoValor.inputMode = "numeric";
  campoValor.placeholder = "Valor a declarar (opcional)";
  campoValor.value = valor > 0 ? String(Math.round(valor)) : "";
  campoValor.setAttribute("aria-label", "Impuesto o retención a cargo, para estimar la sanción");
  entrada.append(campoNit, campoValor);
  cuerpo.appendChild(entrada);

  const lectura = crear("p", "cal__lectura");
  const lista = crear("ul", "cal__lista");
  cuerpo.append(lectura, lista);
  cuerpo.appendChild(
    crear(
      "p",
      "cal__nota",
      `Fechas del calendario DIAN 2026 (UVT 2025: ${formatoCop.format(UVT_2025)}). El valor a declarar se precarga con la retención ` +
        "de esta consulta: edítalo con tu impuesto real. Verifica en dian.gov.co; no sustituye a tu contador.",
    ),
  );

  const pintar = () => {
    const hoy = new Date();
    const nitInterpretado = parsearNit(campoNit.value);
    const valorACargo = Number(String(campoValor.value).replace(/\D/g, "")) || 0;
    lista.replaceChildren();
    if (!nitInterpretado) {
      lectura.textContent = campoNit.value.trim()
        ? "No pude interpretar ese NIT: escribe entre 5 y 12 dígitos (con o sin dígito de verificación)."
        : "Escribe tu NIT o cédula y te muestro tus fechas límite y la sanción si te pasas.";
      chipResumen.textContent = "ingresa tu NIT";
      chipResumen.className = "chip chip--warn";
      return;
    }
    almacenGuardar(CLAVE_NIT, campoNit.value.trim());
    lectura.textContent =
      `NIT ${nitInterpretado.legible} · el calendario usa la terminación ${nitInterpretado.ultimo} ` +
      `(últimos dos dígitos: ${String(nitInterpretado.ultimosDos).padStart(2, "0")}), sin contar el dígito de verificación.`;

    const filas = calcularVencimientos(nitInterpretado, hoy);
    filas.forEach((fila) => {
      const item = crear("li", `cal__fila cal__fila--${fila.estado.clave}`);
      const info = crear("div", "cal__info");
      info.append(
        crear("strong", null, fila.titulo),
        crear("span", null, `${formatoFechaLarga.format(aFechaLocal(fila.fecha))} · ${fila.detalle}`),
      );
      item.append(
        crear("span", "cal__icono", fila.icono),
        info,
        crear("span", "cal__pill", fila.estado.texto),
        crear("p", "cal__sancion", `${fila.estado.clave === "vencida" ? "{ph-warning} " : ""}${textoSancion(fila, valorACargo, hoy)}`),
      );
      lista.appendChild(item);
    });

    const vencidas = filas.filter((f) => f.estado.clave === "vencida").length;
    const urgentes = filas.filter((f) => f.estado.clave === "hoy" || f.estado.clave === "pronto").length;
    if (vencidas > 0) {
      chipResumen.textContent = `${vencidas} vencida${vencidas === 1 ? "" : "s"}`;
      chipResumen.className = "chip chip--no";
    } else if (urgentes > 0) {
      chipResumen.textContent = `${urgentes} por vencer`;
      chipResumen.className = "chip chip--warn";
    } else {
      chipResumen.textContent = "al día";
      chipResumen.className = "chip chip--ok";
    }
    if (hoy > new Date(2027, 1, 1)) {
      lectura.textContent += " · Ojo: este calendario es el de 2026; consulta el vigente.";
    }
  };

  campoNit.addEventListener("input", pintar);
  campoValor.addEventListener("input", pintar);
  pintar();
  return seccion;
}

/* ========================================================================== */
/* Informe PDF para el contador · generador propio, sin librerías externas     */
/* (PDF 1.4 con Helvetica estándar + WinAnsi: funciona sin conexión).          */
/* ========================================================================== */

/* Anchos de glifo de Helvetica / Helvetica-Bold (AFM), códigos 32..255 en milésimas de em. */
const PDF_ANCHO_R = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 556, 556, 556, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 556, 611, 556, 556, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 556, 500, 667, 556, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 556, 737, 333, 400, 584, 556, 556, 333, 556, 537, 278, 333, 556, 365, 556, 834, 834, 834, 611, 667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278, 556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500];
const PDF_ANCHO_B = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611, 611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 556, 556, 556, 278, 556, 500, 1000, 556, 556, 333, 1000, 667, 333, 1000, 556, 611, 556, 556, 278, 278, 500, 500, 350, 556, 1000, 333, 1000, 556, 333, 944, 556, 500, 667, 556, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 556, 737, 333, 400, 584, 556, 556, 333, 611, 556, 278, 333, 556, 365, 556, 834, 834, 834, 611, 722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278, 722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611, 556, 556, 556, 556, 556, 556, 889, 556, 556, 556, 556, 556, 278, 278, 278, 278, 611, 611, 611, 611, 611, 611, 611, 584, 611, 611, 611, 611, 611, 556, 611, 556];

const PDF = { W: 595.28, H: 841.89, MX: 42, SUP: 40, INF: 52 };
const PDF_COLOR = {
  verde: [13, 58, 18],
  amarillo: [255, 238, 153],
  dorado: [201, 168, 28],
  texto: [32, 38, 34],
  suave: [101, 112, 104],
  linea: [212, 219, 212],
  fondo: [243, 246, 241],
  zebra: [247, 249, 245],
  ok: [46, 125, 50],
  alerta: [196, 122, 0],
  rojo: [190, 45, 40],
  blanco: [255, 255, 255],
};

const PDF_ESPECIALES = {
  "€": 128, "‚": 130, "„": 132, "…": 133, "†": 134, "‡": 135, "‰": 137, "‹": 139,
  "‘": 145, "’": 146, "“": 147, "”": 148, "•": 149, "–": 150, "—": 151, "™": 153, "›": 155,
};
const PDF_SUSTITUCIONES = {
  "−": "-", "→": "->", "←": "<-", "≈": "~", "≥": ">=", "≤": "<=", "✓": "v", "✕": "x",
  "▲": "+", "▼": "-", "⛔": "!", "⚠": "!", " ": " ", "️": "", "⚖": "", "↧": "",
};

/** Texto → bytes WinAnsi. Lo que Helvetica no puede dibujar (emojis, símbolos) se descarta. */
function aBytesPdf(texto) {
  const bytes = [];
  for (const caracter of String(texto === undefined || texto === null ? "" : texto)) {
    if (PDF_SUSTITUCIONES[caracter] !== undefined) {
      for (const sustituto of PDF_SUSTITUCIONES[caracter]) bytes.push(sustituto.charCodeAt(0));
      continue;
    }
    const codigo = caracter.codePointAt(0);
    if (codigo === 9 || codigo === 10 || codigo === 13) bytes.push(32);
    else if (codigo >= 32 && codigo <= 126) bytes.push(codigo);
    else if (codigo >= 160 && codigo <= 255) bytes.push(codigo);
    else if (PDF_ESPECIALES[caracter]) bytes.push(PDF_ESPECIALES[caracter]);
  }
  return bytes;
}

function anchoPdf(bytes, tam, negrita) {
  const tabla = negrita ? PDF_ANCHO_B : PDF_ANCHO_R;
  let suma = 0;
  for (const b of bytes) suma += tabla[b - 32] !== undefined ? tabla[b - 32] : 556;
  return (suma * tam) / 1000;
}

function escaparPdf(bytes) {
  let salida = "";
  for (const b of bytes) {
    if (b === 40 || b === 41 || b === 92) salida += `\\${String.fromCharCode(b)}`;
    else if (b < 32 || b > 126) salida += `\\${b.toString(8).padStart(3, "0")}`;
    else salida += String.fromCharCode(b);
  }
  return salida;
}

/** Parte un texto en líneas que caben en `anchoMax` puntos (respeta saltos de línea). */
function partirTexto(texto, anchoMax, tam, negrita) {
  const lineas = [];
  const medir = (t) => anchoPdf(aBytesPdf(t), tam, negrita);
  String(texto === undefined || texto === null ? "" : texto)
    .split("\n")
    .forEach((parrafo) => {
      const palabras = parrafo.split(/\s+/).filter(Boolean);
      if (palabras.length === 0) {
        lineas.push("");
        return;
      }
      let actual = "";
      palabras.forEach((palabra) => {
        const candidata = actual ? `${actual} ${palabra}` : palabra;
        if (medir(candidata) <= anchoMax) {
          actual = candidata;
          return;
        }
        if (actual) {
          lineas.push(actual);
          actual = "";
        }
        if (medir(palabra) <= anchoMax) {
          actual = palabra;
          return;
        }
        let trozo = "";
        for (const caracter of palabra) {
          if (medir(trozo + caracter) > anchoMax) {
            lineas.push(trozo);
            trozo = caracter;
          } else {
            trozo += caracter;
          }
        }
        actual = trozo;
      });
      if (actual) lineas.push(actual);
    });
  return lineas;
}

class DocumentoPdf {
  constructor() {
    this.paginas = [];
    this.pag = null;
    this.y = PDF.SUP;
    this.nuevaPagina(false);
  }

  nuevaPagina(continua = true) {
    this.pag = { ops: [] };
    this.paginas.push(this.pag);
    this.y = PDF.SUP;
    if (continua) {
      this.rect(0, 0, PDF.W, 30, PDF_COLOR.verde);
      this.texto("TRIBUTUN · informe tributario (continuación)", PDF.MX, 19, {
        tam: 9,
        negrita: true,
        color: PDF_COLOR.amarillo,
      });
      this.y = 52;
    }
  }

  _rgb(color) {
    return color.map((v) => (v / 255).toFixed(3)).join(" ");
  }

  _n(valor) {
    return Number(valor).toFixed(2);
  }

  rect(x, y, w, h, color) {
    this.pag.ops.push(`${this._rgb(color)} rg ${this._n(x)} ${this._n(PDF.H - y - h)} ${this._n(w)} ${this._n(h)} re f`);
  }

  linea(x1, y1, x2, y2, color, ancho = 0.6) {
    this.pag.ops.push(
      `${this._rgb(color)} RG ${ancho} w ${this._n(x1)} ${this._n(PDF.H - y1)} m ${this._n(x2)} ${this._n(PDF.H - y2)} l S`,
    );
  }

  /** `y` es la línea base medida desde el borde superior de la página. */
  texto(texto, x, y, { tam = 9, negrita = false, color = PDF_COLOR.texto, alinear = "izq" } = {}) {
    const bytes = aBytesPdf(texto);
    if (bytes.length === 0) return;
    const ancho = anchoPdf(bytes, tam, negrita);
    let px = x;
    if (alinear === "der") px = x - ancho;
    else if (alinear === "centro") px = x - ancho / 2;
    this.pag.ops.push(
      `BT /${negrita ? "F2" : "F1"} ${tam} Tf ${this._rgb(color)} rg ${this._n(px)} ${this._n(PDF.H - y)} Td (${escaparPdf(bytes)}) Tj ET`,
    );
  }

  asegurar(alto) {
    if (this.y + alto > PDF.H - PDF.INF) this.nuevaPagina(true);
  }

  espacio(alto) {
    this.y += alto;
  }

  encabezado({ subtitulo, fecha, referencia }) {
    const alto = 78;
    this.rect(0, 0, PDF.W, alto, PDF_COLOR.verde);
    this.rect(PDF.MX, 20, 38, 38, PDF_COLOR.amarillo);
    this.texto("T", PDF.MX + 19, 47, { tam: 24, negrita: true, color: PDF_COLOR.verde, alinear: "centro" });
    this.texto("TRIBUTUN", PDF.MX + 50, 40, { tam: 21, negrita: true, color: PDF_COLOR.amarillo });
    this.texto(subtitulo, PDF.MX + 50, 56, { tam: 8.5, color: [214, 226, 214] });
    this.texto(fecha, PDF.W - PDF.MX, 38, { tam: 8.5, negrita: true, color: PDF_COLOR.blanco, alinear: "der" });
    this.texto(`Ref. ${referencia}`, PDF.W - PDF.MX, 52, { tam: 8, color: [214, 226, 214], alinear: "der" });
    this.y = alto + 16;
  }

  kpis(items) {
    const n = items.length;
    const separacion = 8;
    const total = PDF.W - 2 * PDF.MX;
    const w = (total - separacion * (n - 1)) / n;
    const h = 56;
    this.asegurar(h + 8);
    items.forEach((item, i) => {
      const x = PDF.MX + i * (w + separacion);
      this.rect(x, this.y, w, h, PDF_COLOR.fondo);
      this.rect(x, this.y, 3, h, item.color || PDF_COLOR.dorado);
      this.texto(String(item.etiqueta).toUpperCase(), x + 11, this.y + 15, { tam: 6.6, negrita: true, color: PDF_COLOR.suave });
      let tam = 13;
      while (tam > 8 && anchoPdf(aBytesPdf(item.valor), tam, true) > w - 18) tam -= 0.5;
      this.texto(item.valor, x + 11, this.y + 35, { tam, negrita: true, color: item.colorTexto || PDF_COLOR.verde });
      if (item.nota) this.texto(item.nota, x + 11, this.y + 48, { tam: 6.8, color: PDF_COLOR.suave });
    });
    this.y += h + 8;
  }

  seccion(titulo) {
    this.asegurar(52);
    this.y += 10;
    this.rect(PDF.MX, this.y, 4, 15, PDF_COLOR.dorado);
    this.texto(titulo, PDF.MX + 12, this.y + 12, { tam: 11.5, negrita: true, color: PDF_COLOR.verde });
    this.linea(PDF.MX, this.y + 21, PDF.W - PDF.MX, this.y + 21, PDF_COLOR.linea, 0.6);
    this.y += 30;
  }

  parrafo(texto, opciones = {}) {
    const { tam = 9, negrita = false, color = PDF_COLOR.texto, x = PDF.MX, ancho = PDF.W - 2 * PDF.MX, interlineado = 1.4, despues = 5 } = opciones;
    partirTexto(texto, ancho, tam, negrita).forEach((linea) => {
      this.asegurar(tam * interlineado);
      this.texto(linea, x, this.y + tam, { tam, negrita, color });
      this.y += tam * interlineado;
    });
    this.y += despues;
  }

  vineta(texto, opciones = {}) {
    const { tam = 8.8, color = PDF_COLOR.texto } = opciones;
    const lineas = partirTexto(texto, PDF.W - 2 * PDF.MX - 14, tam, false);
    lineas.forEach((linea, i) => {
      this.asegurar(tam * 1.4);
      if (i === 0) this.rect(PDF.MX + 3, this.y + tam * 0.45, 2.6, 2.6, PDF_COLOR.dorado);
      this.texto(linea, PDF.MX + 14, this.y + tam, { tam, color });
      this.y += tam * 1.4;
    });
    this.y += 2.5;
  }

  pares(lista, { colEtiqueta = 120, tam = 8.8 } = {}) {
    lista.forEach(([etiqueta, valor]) => {
      const lineas = partirTexto(valor, PDF.W - 2 * PDF.MX - colEtiqueta, tam, false);
      this.asegurar(lineas.length * tam * 1.4 + 2);
      this.texto(etiqueta, PDF.MX, this.y + tam, { tam, negrita: true, color: PDF_COLOR.suave });
      lineas.forEach((linea, i) => this.texto(linea, PDF.MX + colEtiqueta, this.y + tam + i * tam * 1.4, { tam }));
      this.y += lineas.length * tam * 1.4 + 3;
    });
  }

  radar(nivel) {
    const posicion = { verde: 0.12, ambar: 0.52, rojo: 0.92 }[nivel] || 0.5;
    const ancho = PDF.W - 2 * PDF.MX;
    const segmento = ancho / 4;
    const colores = [[88, 170, 100], [226, 200, 70], [236, 156, 40], [214, 72, 62]];
    this.asegurar(46);
    colores.forEach((color, i) => this.rect(PDF.MX + i * segmento, this.y + 4, segmento, 9, color));
    this.rect(PDF.MX + ancho * posicion - 1.5, this.y, 3, 17, PDF_COLOR.texto);
    this.texto("Bajo", PDF.MX, this.y + 28, { tam: 7, color: PDF_COLOR.suave });
    this.texto("Alto riesgo", PDF.W - PDF.MX, this.y + 28, { tam: 7, color: PDF_COLOR.suave, alinear: "der" });
    this.y += 36;
  }

  /** columnas: [{ titulo, ancho, alinear }] · filas: arreglos de texto o { t, color, negrita }. */
  tabla(columnas, filas, { tam = 8.2 } = {}) {
    const total = PDF.W - 2 * PDF.MX;
    const suma = columnas.reduce((acumulado, col) => acumulado + col.ancho, 0);
    const anchos = columnas.map((col) => (col.ancho / suma) * total);
    const relleno = 5;
    const altoLinea = tam * 1.38;
    const dibujarCabecera = () => {
      const h = altoLinea + 9;
      this.asegurar(h + altoLinea * 2 + 6);
      this.rect(PDF.MX, this.y, total, h, PDF_COLOR.verde);
      let x = PDF.MX;
      columnas.forEach((col, i) => {
        const derecha = col.alinear === "der";
        this.texto(col.titulo, derecha ? x + anchos[i] - relleno : x + relleno, this.y + h / 2 + tam * 0.36, {
          tam,
          negrita: true,
          color: PDF_COLOR.amarillo,
          alinear: derecha ? "der" : "izq",
        });
        x += anchos[i];
      });
      this.y += h;
    };
    dibujarCabecera();
    filas.forEach((fila, k) => {
      const celdas = fila.map((valor, i) => {
        const celda = valor !== null && typeof valor === "object" ? valor : { t: valor };
        return { ...celda, lineas: partirTexto(celda.t, anchos[i] - 2 * relleno, tam, Boolean(celda.negrita)) };
      });
      const maximo = Math.max(1, ...celdas.map((celda) => celda.lineas.length));
      const h = maximo * altoLinea + 7;
      if (this.y + h > PDF.H - PDF.INF) {
        this.nuevaPagina(true);
        dibujarCabecera();
      }
      if (k % 2 === 0) this.rect(PDF.MX, this.y, total, h, PDF_COLOR.zebra);
      let x = PDF.MX;
      celdas.forEach((celda, i) => {
        const derecha = columnas[i].alinear === "der";
        celda.lineas.forEach((linea, j) => {
          this.texto(linea, derecha ? x + anchos[i] - relleno : x + relleno, this.y + 3.5 + tam + j * altoLinea - 1, {
            tam,
            negrita: Boolean(celda.negrita),
            color: celda.color || PDF_COLOR.texto,
            alinear: derecha ? "der" : "izq",
          });
        });
        x += anchos[i];
      });
      this.linea(PDF.MX, this.y + h, PDF.MX + total, this.y + h, PDF_COLOR.linea, 0.4);
      this.y += h;
    });
    this.y += 6;
  }

  /** Cierra el documento: pie de página en cada hoja y ensamblado de objetos PDF. */
  finalizar(titulo) {
    const total = this.paginas.length;
    const actual = this.pag;
    this.paginas.forEach((pagina, i) => {
      this.pag = pagina;
      this.linea(PDF.MX, PDF.H - 34, PDF.W - PDF.MX, PDF.H - 34, PDF_COLOR.linea, 0.5);
      this.texto("Tributum · documento de apoyo tributario · no sustituye la declaración firmada por el contador", PDF.MX, PDF.H - 21, {
        tam: 7,
        color: PDF_COLOR.suave,
      });
      this.texto(`Página ${i + 1} de ${total}`, PDF.W - PDF.MX, PDF.H - 21, { tam: 7, color: PDF_COLOR.suave, alinear: "der" });
    });
    this.pag = actual;

    const objetos = [];
    objetos[1] = "<< /Type /Catalog /Pages 2 0 R >>";
    objetos[3] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>";
    objetos[4] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>";
    const hijos = [];
    this.paginas.forEach((pagina, i) => {
      const idPagina = 5 + 2 * i;
      const idContenido = 6 + 2 * i;
      const flujo = pagina.ops.join("\n");
      hijos.push(`${idPagina} 0 R`);
      objetos[idPagina] =
        `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${PDF.W} ${PDF.H}] ` +
        `/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${idContenido} 0 R >>`;
      objetos[idContenido] = `<< /Length ${flujo.length} >>\nstream\n${flujo}\nendstream`;
    });
    objetos[2] = `<< /Type /Pages /Kids [${hijos.join(" ")}] /Count ${total} >>`;
    const idInfo = 5 + 2 * total;
    objetos[idInfo] = `<< /Title (${escaparPdf(aBytesPdf(titulo))}) /Producer (Tributum) /Creator (Tributum) >>`;

    let salida = "%PDF-1.4\n%âãÏÓ\n";
    const desplazamientos = [];
    for (let id = 1; id <= idInfo; id += 1) {
      desplazamientos[id] = salida.length;
      salida += `${id} 0 obj\n${objetos[id]}\nendobj\n`;
    }
    const inicioXref = salida.length;
    salida += `xref\n0 ${idInfo + 1}\n0000000000 65535 f \n`;
    for (let id = 1; id <= idInfo; id += 1) {
      salida += `${String(desplazamientos[id]).padStart(10, "0")} 00000 n \n`;
    }
    salida += `trailer\n<< /Size ${idInfo + 1} /Root 1 0 R /Info ${idInfo} 0 R >>\nstartxref\n${inicioXref}\n%%EOF`;

    const bytes = new Uint8Array(salida.length);
    for (let i = 0; i < salida.length; i += 1) bytes[i] = salida.charCodeAt(i) & 255;
    return bytes;
  }
}

function descargarPdf(documento, titulo, nombreBase) {
  const bytes = documento.finalizar(titulo);
  const blob = new Blob([bytes], { type: "application/pdf" });
  const url = URL.createObjectURL(blob);
  const ahora = new Date();
  const dos = (n) => String(n).padStart(2, "0");
  const sello = `${ahora.getFullYear()}${dos(ahora.getMonth() + 1)}${dos(ahora.getDate())}_${dos(ahora.getHours())}${dos(ahora.getMinutes())}`;
  const enlace = crear("a");
  enlace.href = url;
  enlace.download = `${nombreBase}_${sello}.pdf`;
  enlace.hidden = true;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

/** Tabla de calendario para el PDF: usa el NIT que el usuario dejó en el bloque de calendario. */
function seccionCalendarioPdf(doc, nitTexto, valorACargo) {
  const nit = parsearNit(nitTexto);
  if (!nit) return;
  const hoy = new Date();
  const filas = calcularVencimientos(nit, hoy);
  doc.seccion("Calendario tributario 2026 · según el NIT");
  doc.parrafo(
    `NIT ${nit.legible} · terminación ${nit.ultimo} (últimos dos dígitos ${String(nit.ultimosDos).padStart(2, "0")}).`,
    { tam: 8.6, color: PDF_COLOR.suave },
  );
  doc.tabla(
    [
      { titulo: "Obligación", ancho: 4.2 },
      { titulo: "Fecha límite", ancho: 3 },
      { titulo: "Estado", ancho: 2.2 },
    ],
    filas.map((fila) => [
      `${fila.titulo} · ${fila.detalle}`,
      formatoFechaLarga.format(aFechaLocal(fila.fecha)),
      {
        t: fila.estado.texto,
        negrita: true,
        color: fila.estado.clave === "vencida" ? PDF_COLOR.rojo : fila.estado.clave === "ok" ? PDF_COLOR.ok : PDF_COLOR.alerta,
      },
    ]),
  );
  const vencida = filas.find((fila) => fila.estado.clave === "vencida");
  const minima = SANCION_MINIMA_UVT * UVT_2025;
  if (vencida) {
    doc.parrafo(textoSancion(vencida, valorACargo, hoy), { tam: 8.4, color: PDF_COLOR.rojo });
  } else {
    doc.parrafo(
      `Sanción por extemporaneidad: 5% del valor a cargo por mes o fracción de retraso, con un mínimo de ${SANCION_MINIMA_UVT} UVT ` +
        `(${dinero(minima, "COP")}) · Arts. 641 y 639 ET.`,
      { tam: 8.4, color: PDF_COLOR.suave },
    );
  }
}

const NOTA_FORMULARIO_210 =
  "Valores sugeridos a partir de esta consulta. La numeración de casillas del Formulario 210 cambia cada año gravable: " +
  "verifícala con el formulario vigente de la DIAN. No sustituye la declaración firmada por el contador.";

/** Informe de una consulta: cifras, fórmulas, artículos, radar, alertas, Formulario 210 y calendario. */
function construirPdfAnalisis(datos) {
  const c = datos.calculo || {};
  const f = datos.factura || null;
  const sem = datos.analisis_semantico || {};
  const moneda = c.moneda || MONEDA_POR_DEFECTO;
  const esGasto = c.rol === "gasto";
  const riesgo = evaluarRiesgo(datos, textoUltimaConsulta);
  const colorRiesgo = riesgo.nivel === "verde" ? PDF_COLOR.ok : riesgo.nivel === "ambar" ? PDF_COLOR.alerta : PDF_COLOR.rojo;
  const referencia = `TRB-${huellaDe([textoUltimaConsulta, c.base_gravable, c.retencion_fuente, f && f.numero].join("|")).toUpperCase().slice(0, 6)}`;

  const doc = new DocumentoPdf();
  doc.encabezado({ subtitulo: "Informe tributario para el contador · Colombia · COP", fecha: fechaHumana(), referencia });
  doc.kpis([
    {
      etiqueta: "Retención en la fuente",
      valor: dinero(c.retencion_fuente, moneda),
      nota: esGasto ? "no aplica (compra)" : `${porcentaje(tasaRetencionPct(c))} sobre la base`,
    },
    { etiqueta: "Ahorro por deducción", valor: dinero(c.ahorro_por_deduccion, moneda), nota: `${porcentaje(tasaMarginalPct(c))} tasa marginal` },
    esGasto
      ? { etiqueta: "Base del gasto", valor: dinero(c.base_gravable, moneda), nota: "antes de IVA" }
      : { etiqueta: "Neto a recibir", valor: dinero(c.costo_neto, moneda), nota: "tras la retención" },
    { etiqueta: "Riesgo de auditoría", valor: ETIQUETAS_RIESGO[riesgo.nivel], nota: "Art. 647 ET", color: colorRiesgo, colorTexto: colorRiesgo },
  ]);

  doc.seccion("1. Origen y comprobante");
  const origen = [["Origen", f ? "Factura electrónica DIAN adjunta" : "Cifras declaradas en el mensaje (sin comprobante)"]];
  if (!f && textoUltimaConsulta) origen.push(["Consulta", recortar(textoUltimaConsulta, 360)]);
  if (f) {
    origen.push(
      ["Documento", [f.tipo_comprobante, f.numero].filter(Boolean).join(" ") || "n/d"],
      ["Emisor", `${f.emisor_razon_social || "n/d"} · NIT ${f.emisor_nit || "n/d"}`],
      ["Fecha de emisión", f.fecha_emision || "n/d"],
      ["Formato", [etiquetaFormato(f.formato), f.version].filter(Boolean).join(" · ")],
    );
    if (f.cufe) origen.push(["CUFE", f.cufe]);
  }
  origen.push(
    ["Estado", `${datos.estado || "n/d"}${typeof datos.puntaje === "number" ? ` · puntaje ${datos.puntaje}/100` : ""}`],
    ["Cerebro de IA", datosProveedor(sem).plano],
    ["Rol / régimen", `${esGasto ? "compra propia (gasto)" : "ingreso propio"} · ${c.regimen === "exportacion_servicios" ? "exportación de servicios (IVA exento)" : "régimen local"}`],
  );
  doc.pares(origen);

  doc.seccion("2. Cifras del motor determinista (tax_engine.py)");
  const filasCifras = [];
  const agregar = (clave, etiqueta, valor) => {
    if (typeof valor !== "number" || !Number.isFinite(valor)) return;
    filasCifras.push([etiqueta, explicarCifra(clave, datos).formula, { t: dinero(valor, moneda), negrita: true }]);
  };
  agregar("base", esGasto ? "Base del gasto" : "Base gravable", c.base_gravable);
  if (f) {
    agregar("iva", esGasto ? "IVA descontable" : "IVA", f.iva_monto);
    agregar("total", "Total del comprobante", f.total);
  }
  agregar("retencion", "Retención en la fuente", c.retencion_fuente);
  if (c.origen_gasto === "declarado_por_usuario") agregar("deducible", "Gasto deducible declarado", c.base_deducible);
  agregar("ahorro", "Ahorro fiscal por deducción", c.ahorro_por_deduccion);
  if (!esGasto) agregar("neto", "Neto a recibir", c.costo_neto);
  doc.tabla(
    [
      { titulo: "Concepto", ancho: 3 },
      { titulo: "Fórmula / origen", ancho: 5.2 },
      { titulo: `Valor (${moneda})`, ancho: 2.6, alinear: "der" },
    ],
    filasCifras,
  );

  doc.seccion("3. Sustento legal · Estatuto Tributario");
  const vistos = new Set();
  const articulos = [];
  ["retencion", "ahorro", "iva"].forEach((clave) => {
    explicarCifra(clave, datos).articulos.forEach((articulo) => {
      if (vistos.has(articulo.ref)) return;
      vistos.add(articulo.ref);
      articulos.push(articulo);
    });
  });
  articulos.forEach((articulo) => doc.vineta(articulo.texto ? `${articulo.ref} — ${articulo.texto}` : articulo.ref));
  const sustento = datos.sustento_legal && datos.sustento_legal.fragmento ? datos.sustento_legal : null;
  if (sustento) {
    doc.parrafo(
      `Fragmento recuperado por el RAG${sustento.puntaje ? ` (similitud ${sustento.puntaje})` : ""} · ${[sustento.titulo, sustento.fuente].filter(Boolean).join(" · ")}`,
      { tam: 8, negrita: true, color: PDF_COLOR.suave, despues: 2 },
    );
    doc.parrafo(recortar(String(sustento.fragmento), 760), { tam: 8.4, color: PDF_COLOR.texto });
  }
  const explicacion = datos.explicacion_legal || sem.explicacion_legal;
  if (explicacion) doc.parrafo(recortar(String(explicacion), 620), { tam: 8.6, color: PDF_COLOR.texto });

  doc.seccion("4. Radar de auditoría DIAN (Art. 647 ET)");
  doc.radar(riesgo.nivel);
  doc.parrafo(`${ETIQUETAS_RIESGO[riesgo.nivel]} · ${riesgo.nivel.toUpperCase()}`, { tam: 9, negrita: true, color: colorRiesgo, despues: 3 });
  riesgo.motivos.forEach((motivo) => doc.vineta(motivo));

  doc.seccion("5. Alertas y validaciones");
  const alertas = Array.isArray(datos.alertas) ? datos.alertas : [];
  if (alertas.length === 0) {
    doc.parrafo("Sin observaciones: el comprobante es consistente.", { color: PDF_COLOR.ok });
  } else {
    doc.tabla(
      [
        { titulo: "Severidad", ancho: 1.6 },
        { titulo: "Código", ancho: 2.2 },
        { titulo: "Observación", ancho: 6.4 },
      ],
      alertas.map((a) => [
        { t: String(a.severidad || "").toUpperCase(), negrita: true, color: a.severidad === "alta" ? PDF_COLOR.rojo : PDF_COLOR.alerta },
        a.codigo || "",
        `${a.mensaje || ""}${a.campo ? ` (${a.campo})` : ""}`,
      ]),
    );
  }

  doc.seccion("6. Pre-llenado sugerido · Formulario 210");
  const gastoSugerido = esGasto ? Number(c.base_gravable) || 0 : Number(c.base_deducible) || 0;
  doc.tabla(
    [
      { titulo: "Concepto del formulario", ancho: 5.6 },
      { titulo: `Valor sugerido (${moneda})`, ancho: 2.6, alinear: "der" },
    ],
    [
      ["Ingresos brutos por rentas de trabajo no laborales (honorarios y servicios)", { t: esGasto ? "—" : dinero(c.base_gravable, moneda), negrita: true }],
      ["Costos y gastos procedentes (soportados)", { t: gastoSugerido > 0 ? dinero(gastoSugerido, moneda) : "—", negrita: true }],
      ["Retenciones en la fuente a título de renta", { t: esGasto ? "—" : dinero(c.retencion_fuente, moneda), negrita: true }],
      ["Ahorro fiscal estimado por deducciones (informativo)", { t: dinero(c.ahorro_por_deduccion, moneda), negrita: true }],
    ],
  );
  doc.parrafo(NOTA_FORMULARIO_210, { tam: 7.8, color: PDF_COLOR.suave });

  seccionCalendarioPdf(doc, nitDe(datos), Number(c.retencion_fuente) || 0);

  doc.espacio(6);
  doc.parrafo(
    "Aritmética: motor determinista de Tributum (tax_engine.py). La IA clasifica y cita el Estatuto Tributario; " +
      "nunca calcula cifras.",
    { tam: 7.8, color: PDF_COLOR.suave },
  );
  return { doc, titulo: `Tributum · informe tributario ${referencia}` };
}

/* ========================================================================== */
/* Carga múltiple o ZIP de XML → tablero anual                                 */
/* Cada factura se analiza con el mismo endpoint (/api/consultar_agente) y el   */
/* tablero se agrega en el cliente: retenciones, deducciones y alertas.         */
/* ========================================================================== */

let loteActivo = false;

function esXml(nombre) {
  return String(nombre || "").toLowerCase().endsWith(".xml");
}

function esZip(nombre) {
  return String(nombre || "").toLowerCase().endsWith(".zip");
}

/* --------------------------- Lector de ZIP (sin librerías) ------------------ */

async function inflarRaw(bytes) {
  if (typeof DecompressionStream !== "function") {
    throw new Error("Tu navegador no puede descomprimir ZIP: sube los XML sueltos o usa Chrome/Edge/Firefox recientes.");
  }
  const flujo = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
  return new Uint8Array(await new Response(flujo).arrayBuffer());
}

/** Devuelve los .xml de un ZIP como File. Lee el directorio central y descomprime con DecompressionStream. */
async function extraerXmlDeZip(archivoZip) {
  const buffer = await archivoZip.arrayBuffer();
  const bytes = new Uint8Array(buffer);
  const vista = new DataView(buffer);
  let fin = -1;
  for (let i = bytes.length - 22; i >= Math.max(0, bytes.length - 22 - 65535); i -= 1) {
    if (vista.getUint32(i, true) === 0x06054b50) {
      fin = i;
      break;
    }
  }
  if (fin < 0) throw new Error(`${archivoZip.name} no parece un ZIP válido.`);

  const totalEntradas = vista.getUint16(fin + 10, true);
  let posicion = vista.getUint32(fin + 16, true);
  const decodificador = new TextDecoder("utf-8");
  const entradas = [];
  for (let k = 0; k < totalEntradas; k += 1) {
    if (posicion + 46 > bytes.length || vista.getUint32(posicion, true) !== 0x02014b50) break;
    const metodo = vista.getUint16(posicion + 10, true);
    const tamComprimido = vista.getUint32(posicion + 20, true);
    const tamReal = vista.getUint32(posicion + 24, true);
    const largoNombre = vista.getUint16(posicion + 28, true);
    const largoExtra = vista.getUint16(posicion + 30, true);
    const largoComentario = vista.getUint16(posicion + 32, true);
    const desplazamiento = vista.getUint32(posicion + 42, true);
    const nombre = decodificador.decode(bytes.subarray(posicion + 46, posicion + 46 + largoNombre));
    entradas.push({ nombre, metodo, tamComprimido, tamReal, desplazamiento });
    posicion += 46 + largoNombre + largoExtra + largoComentario;
  }

  const archivos = [];
  const omitidos = [];
  for (const entrada of entradas) {
    const base = entrada.nombre.split("/").pop();
    if (!base || entrada.nombre.endsWith("/") || !esXml(base)) continue;
    if (entrada.nombre.startsWith("__MACOSX/") || base.startsWith("._")) continue;
    if (entrada.tamReal > MAX_XML_BYTES) {
      omitidos.push(`${base} (supera 2 MB)`);
      continue;
    }
    const inicioLocal = entrada.desplazamiento;
    if (vista.getUint32(inicioLocal, true) !== 0x04034b50) {
      omitidos.push(`${base} (entrada dañada)`);
      continue;
    }
    const inicioDatos = inicioLocal + 30 + vista.getUint16(inicioLocal + 26, true) + vista.getUint16(inicioLocal + 28, true);
    const crudo = bytes.subarray(inicioDatos, inicioDatos + entrada.tamComprimido);
    let contenido;
    if (entrada.metodo === 0) contenido = crudo;
    else if (entrada.metodo === 8) contenido = await inflarRaw(crudo);
    else {
      omitidos.push(`${base} (compresión no soportada)`);
      continue;
    }
    archivos.push(new File([contenido], base, { type: "text/xml" }));
  }
  return { archivos, omitidos };
}

/* ----------------------------- Modelo y agregación -------------------------- */

function errorXmlSilencioso(archivo) {
  if (!esXml(archivo.name)) return "no es un .xml";
  if (archivo.size === 0) return "archivo vacío";
  if (archivo.size > MAX_XML_BYTES) return `supera 2 MB (${bytesLegibles(archivo.size)})`;
  return null;
}

function filaDeDatos(nombre, datos) {
  const c = datos.calculo || {};
  const f = datos.factura || {};
  const riesgo = evaluarRiesgo(datos, "");
  return {
    ok: Boolean(datos.calculo),
    nombre,
    emisor: f.emisor_razon_social || "",
    nit: f.emisor_nit || "",
    numero: f.numero || "",
    fecha: f.fecha_emision || "",
    base: Number(c.base_gravable) || 0,
    iva: Number(f.iva_monto) || 0,
    retencion: Number(c.retencion_fuente) || 0,
    ahorro: Number(c.ahorro_por_deduccion) || 0,
    neto: Number(c.costo_neto) || 0,
    nivel: riesgo.nivel,
    alertas: Array.isArray(datos.alertas) ? datos.alertas : [],
    estado: datos.estado || "",
    puntaje: typeof datos.puntaje === "number" ? datos.puntaje : null,
    error: datos.calculo ? "" : "sin cálculo en la respuesta",
  };
}

function agregarLote(filas) {
  const ok = filas.filter((fila) => fila && fila.ok);
  const suma = (clave) => ok.reduce((acumulado, fila) => acumulado + (Number(fila[clave]) || 0), 0);
  const meses = Array.from({ length: 12 }, () => ({ n: 0, base: 0, retencion: 0, ahorro: 0 }));
  const anios = new Map();
  let sinFecha = 0;
  ok.forEach((fila) => {
    const m = /^(\d{4})-(\d{2})/.exec(fila.fecha || "");
    const indice = m ? Number(m[2]) - 1 : -1;
    if (!m || indice < 0 || indice > 11) {
      sinFecha += 1;
      return;
    }
    anios.set(m[1], (anios.get(m[1]) || 0) + 1);
    meses[indice].n += 1;
    meses[indice].base += fila.base;
    meses[indice].retencion += fila.retencion;
    meses[indice].ahorro += fila.ahorro;
  });

  const codigos = new Map();
  ok.forEach((fila) =>
    fila.alertas.forEach((alerta) => {
      const clave = alerta.codigo || alerta.mensaje || "alerta";
      const previa = codigos.get(clave) || { codigo: alerta.codigo || "", severidad: alerta.severidad || "baja", mensaje: alerta.mensaje || "", veces: 0 };
      previa.veces += 1;
      if ((ORDEN_SEVERIDAD[alerta.severidad] || 0) > (ORDEN_SEVERIDAD[previa.severidad] || 0)) previa.severidad = alerta.severidad;
      codigos.set(clave, previa);
    }),
  );
  const alertas = [...codigos.values()].sort(
    (a, b) => (ORDEN_SEVERIDAD[b.severidad] || 0) - (ORDEN_SEVERIDAD[a.severidad] || 0) || b.veces - a.veces,
  );

  const nits = new Map();
  ok.forEach((fila) => fila.nit && nits.set(fila.nit, (nits.get(fila.nit) || 0) + 1));
  const nit = [...nits.entries()].sort((a, b) => b[1] - a[1]).map(([valor]) => valor)[0] || "";
  const anio = [...anios.entries()].sort((a, b) => b[1] - a[1]).map(([valor]) => valor)[0] || String(new Date().getFullYear());
  const puntajes = ok.filter((fila) => fila.puntaje !== null).map((fila) => fila.puntaje);
  const nivel = ok.reduce((peor, fila) => escalarRiesgo(peor, fila.nivel), "verde");
  const contar = (severidad) => alertas.filter((a) => a.severidad === severidad).reduce((s, a) => s + a.veces, 0);

  return {
    ok,
    base: suma("base"),
    iva: suma("iva"),
    retencion: suma("retencion"),
    ahorro: suma("ahorro"),
    neto: suma("neto"),
    meses,
    sinFecha,
    alertas,
    altas: contar("alta"),
    medias: contar("media"),
    nivel: ok.length ? nivel : "verde",
    puntaje: puntajes.length ? puntajes.reduce((a, b) => a + b, 0) / puntajes.length : null,
    anio,
    nit,
  };
}

/* ------------------------------ Gráfico mensual ----------------------------- */

const MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];

function graficoMensual(agregado, animar) {
  const W = 640;
  const H = 214;
  const M = { t: 24, b: 30, l: 10, r: 10 };
  const altoPlot = H - M.t - M.b;
  const ranura = (W - M.l - M.r) / 12;
  const maximo = Math.max(1, ...agregado.meses.map((mes) => mes.base));
  const y = (valor) => M.t + altoPlot * (1 - valor / maximo);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "cas cas--mensual", role: "img", "aria-label": "Ingresos y retenciones por mes" });
  svg.appendChild(svgEl("line", { x1: M.l, x2: W - M.r, y1: y(0), y2: y(0), class: "cas__eje" }));
  agregado.meses.forEach((mes, i) => {
    const x0 = M.l + ranura * i;
    const ancho = ranura * 0.34;
    const base = svgEl("rect", { x: x0 + ranura * 0.12, y: y(mes.base), width: ancho, height: Math.max(mes.base > 0 ? 2 : 0, y(0) - y(mes.base)), rx: 3, class: `cas__barra cas__barra--total${animar ? "" : " cas__barra--quieta"}` });
    const retencion = svgEl("rect", { x: x0 + ranura * 0.12 + ancho + 2, y: y(mes.retencion), width: ancho, height: Math.max(mes.retencion > 0 ? 2 : 0, y(0) - y(mes.retencion)), rx: 3, class: `cas__barra cas__barra--baja${animar ? "" : " cas__barra--quieta"}` });
    base.style.setProperty("--i", String(i));
    retencion.style.setProperty("--i", String(i));
    base.appendChild(svgEl("title", {}, `${MESES_CORTOS[i]}: base ${dinero(Math.round(mes.base), "COP")} · ${mes.n} factura(s)`));
    retencion.appendChild(svgEl("title", {}, `${MESES_CORTOS[i]}: retención ${dinero(Math.round(mes.retencion), "COP")}`));
    svg.append(base, retencion);
    if (mes.base > 0) svg.appendChild(svgEl("text", { x: x0 + ranura * 0.5, y: y(mes.base) - 6, "text-anchor": "middle", class: "cas__valor cas__valor--total" }, copCorto(mes.base)));
    svg.appendChild(svgEl("text", { x: x0 + ranura * 0.5, y: H - 11, "text-anchor": "middle", class: "cas__etiqueta" }, MESES_CORTOS[i]));
  });
  return svg;
}

/* ------------------------------ Tarjeta del lote ----------------------------- */

/* Resumen del lote: 4 cifras clave arriba; el detalle por factura queda tras «Ver más». */
const KPIS_LOTE = [
  ["base", "Ingresos facturados"],
  ["retencion", "Retenciones acumuladas"],
  ["ahorro", "Ahorro por deducciones"],
  ["neto", "Neto acumulado"],
];

function crearTarjetaLote() {
  const raiz = crear("div", "respuesta lote");
  const intro = crear("p", "respuesta__mensaje", "Preparando tu tablero anual…");

  const estado = crear("div", "lote__estado");
  const barra = crear("div", "lote__barra");
  const relleno = crear("span");
  barra.appendChild(relleno);
  const texto = crear("span", "lote__texto", "Leyendo archivos…");
  const cancelar = crear("button", "lote__cancelar", "Cancelar");
  cancelar.type = "button";
  estado.append(barra, texto, cancelar);

  const eleccion = crear("div", "lote__eleccion");
  eleccion.hidden = true;

  const resumen = crear("section", "resumen-card lote__resumen");
  resumen.hidden = true;
  const kpis = crear("div", "kpis");
  const nodosKpi = {};
  KPIS_LOTE.forEach(([clave, etiqueta]) => {
    const caja = crear("div", `kpi${clave === "ahorro" ? " kpi--acento" : clave === "neto" ? " kpi--primario" : ""}`);
    const rotulo = crear("div", "kpi__label");
    rotulo.appendChild(crear("span", null, etiqueta));
    const valor = crear("div", "kpi__valor");
    valor.append(crear("span", "kpi__moneda", "COP"), crear("span", "kpi__num", "0"));
    const nota = crear("div", "kpi__nota", "");
    caja.append(rotulo, valor, nota);
    kpis.appendChild(caja);
    nodosKpi[clave] = { rotulo: rotulo.firstChild, num: valor.lastChild, nota };
  });
  const chips = crear("div", "resumen-chips");
  const nodosChip = {};
  ["facturas", "riesgo", "alertas", "puntaje"].forEach((clave) => {
    nodosChip[clave] = chip("—");
    chips.appendChild(nodosChip[clave]);
  });
  const grafico = crear("div", "lote__grafico");
  const acciones = crear("div", "acciones-resp");
  acciones.hidden = true;
  resumen.append(kpis, chips, grafico, acciones);

  const tabla = crear("div", "lote__tabla");
  const resto = crear("div", "lote__resto");
  const detalle = crearDetalle([tabla, resto], { etiqueta: "Ver detalle por factura", abierto: true });
  raiz.append(intro, estado, eleccion, resumen, detalle.panel);
  burbujaBot(raiz);
  return { raiz, intro, relleno, texto, cancelar, estado, eleccion, resumen, kpis, nodosKpi, nodosChip, grafico, acciones, detalle, tabla, resto };
}

function elegirRolLote(tarjeta, cantidad, resumenOmitidos) {
  return new Promise((resolver) => {
    const pregunta = crear("p", "lote__pregunta", `Encontré ${cantidad} factura${cantidad === 1 ? "" : "s"} XML${resumenOmitidos}. ¿Cómo las trato?`);
    const botones = crear("div", "lote__botones");
    const ventas = crear("button", "btn-resumen", "{ph-receipt} Son mis ventas (ingresos)");
    const compras = crear("button", "btn-resumen", "{ph-shopping-cart} Son mis compras (gastos)");
    [ventas, compras].forEach((boton) => (boton.type = "button"));
    botones.append(ventas, compras);
    tarjeta.eleccion.replaceChildren(pregunta, botones);
    tarjeta.eleccion.hidden = false;
    ventas.addEventListener("click", () => {
      tarjeta.eleccion.hidden = true;
      resolver("ingreso");
    });
    compras.addEventListener("click", () => {
      tarjeta.eleccion.hidden = true;
      resolver("gasto");
    });
    tarjeta.cancelar.addEventListener("click", () => {
      tarjeta.eleccion.hidden = true;
      resolver(null);
    });
  });
}

function crearTablaLote(archivos) {
  const tabla = crear("table", "lote__el");
  const cabecera = crear("thead");
  const fila = crear("tr");
  ["Fecha", "Emisor / archivo", "Base", "Retención", "Ahorro", "Riesgo"].forEach((titulo, i) => {
    const th = crear("th", i >= 2 && i <= 4 ? "num" : "", titulo);
    fila.appendChild(th);
  });
  cabecera.appendChild(fila);
  const cuerpo = crear("tbody");
  const filas = archivos.map((archivo) => {
    const tr = crear("tr", "lote__fila lote__fila--cola");
    const celdas = [crear("td", null, "—"), crear("td", "lote__emisor", archivo.name), crear("td", "num", ""), crear("td", "num", ""), crear("td", "num", ""), crear("td", null, "en cola")];
    tr.append(...celdas);
    cuerpo.appendChild(tr);
    return { tr, celdas };
  });
  tabla.append(cabecera, cuerpo);
  return { tabla, filas };
}

function pintarFilaLote(entrada, fila, monedaBase) {
  const { tr, celdas } = entrada;
  tr.className = "lote__fila lote__fila--lista";
  if (!fila.ok) {
    tr.className = "lote__fila lote__fila--error";
    celdas[1].textContent = `${fila.nombre} · ${fila.error || "error"}`;
    celdas[5].textContent = "error";
    return;
  }
  celdas[0].textContent = fila.fecha || "s/f";
  celdas[1].textContent = fila.emisor ? `${recortar(fila.emisor, 30)} · ${fila.nombre}` : fila.nombre;
  celdas[1].title = `${fila.nombre}${fila.numero ? ` · ${fila.numero}` : ""}`;
  animarDinero(celdas[2], fila.base, monedaBase, { duracion: 600 });
  animarDinero(celdas[3], fila.retencion, monedaBase, { duracion: 600 });
  animarDinero(celdas[4], fila.ahorro, monedaBase, { duracion: 600 });
  celdas[5].replaceChildren(chip(ETIQUETAS_RIESGO[fila.nivel], fila.nivel === "verde" ? "ok" : fila.nivel === "rojo" ? "no" : "warn"));
}

function pintarKpisLote(tarjeta, agregado, procesadas, total, rol) {
  tarjeta.resumen.hidden = false;
  const { nodosKpi, nodosChip } = tarjeta;
  escribir(nodosKpi.base.rotulo, rol === "gasto" ? "Gastos soportados (base)" : "Ingresos facturados (base)");
  const contar = (nodo, valor) => {
    const previo = Number(nodo.dataset.valor) || 0;
    nodo.dataset.valor = String(valor);
    contarHasta(nodo, valor, (v) => formatoCop.format(Math.round(v)), { desde: previo, duracion: 500 });
  };
  contar(nodosKpi.base.num, agregado.base);
  contar(nodosKpi.retencion.num, agregado.retencion);
  contar(nodosKpi.ahorro.num, agregado.ahorro);
  contar(nodosKpi.neto.num, agregado.neto);
  escribir(nodosKpi.base.nota, `${agregado.ok.length} factura${agregado.ok.length === 1 ? "" : "s"}`);
  escribir(nodosKpi.retencion.nota, "a título de renta");
  escribir(nodosKpi.ahorro.nota, "por deducciones");
  escribir(nodosKpi.neto.nota, "tras retenciones");

  const variante = agregado.nivel === "verde" ? "ok" : agregado.nivel === "rojo" ? "no" : "warn";
  escribir(nodosChip.facturas, `{ph-receipt} ${agregado.ok.length} de ${total}${procesadas < total ? ` · ${procesadas} leídas` : ""}`);
  escribir(nodosChip.riesgo, `{ph-scales} ${ETIQUETAS_RIESGO[agregado.nivel]}`);
  nodosChip.riesgo.className = `chip chip--${variante}`;
  escribir(nodosChip.alertas, agregado.altas + agregado.medias === 0 ? "{ph-check} Sin alertas" : `{ph-warning} ${agregado.altas} altas · ${agregado.medias} medias`);
  nodosChip.alertas.className = `chip chip--${agregado.altas > 0 ? "no" : agregado.medias > 0 ? "warn" : "ok"}`;
  nodosChip.puntaje.textContent = agregado.puntaje === null ? "Puntaje n/d" : `Puntaje ${Math.round(agregado.puntaje)}/100`;
}

/** Telemetría lateral (pantallas anchas) con los totales del tablero. */
function pintarPanelLote(agregado) {
  const panel = $("panel_derecho");
  if (!panel) return;
  animarDinero($("retencion_valor"), agregado.retencion, "COP");
  animarDinero($("ahorro_valor"), agregado.ahorro, "COP");
  animarDinero($("neto_valor"), agregado.neto, "COP");
  escribir($("panel_legal_valor"), `Tablero anual ${agregado.anio} · ${agregado.ok.length} comprobantes`);
  escribir(
    $("panel_alertas_valor"),
    agregado.altas + agregado.medias === 0 ? "Sin alertas" : `${agregado.altas + agregado.medias} · ${agregado.altas > 0 ? "alta" : "media"}`,
  );
  panel.dataset.severidad = agregado.altas > 0 ? "alta" : agregado.medias > 0 ? "media" : "";
  panel.hidden = false;
}

function bloqueAlertasLote(agregado) {
  const { seccion, cuerpo } = bloque(
    "alertas",
    "C",
    "Alertas consolidadas del año",
    chip(`${agregado.altas + agregado.medias} observación(es)`, agregado.altas > 0 ? "no" : "warn"),
  );
  seccion.dataset.nivel = agregado.altas > 0 ? "alta" : "normal";
  if (agregado.alertas.length === 0) {
    cuerpo.appendChild(crear("p", "sin-alertas", "{ph-check-circle} Sin observaciones en ninguna factura."));
    return seccion;
  }
  const lista = crear("ul", "alertas");
  agregado.alertas.slice(0, 8).forEach((alerta) => {
    const icono = alerta.severidad === "alta" ? "{ph-warning-octagon}" : alerta.severidad === "media" ? "{ph-warning}" : "•";
    const item = crear("li", `alerta alerta--${alerta.severidad}`);
    const contenido = crear("div");
    contenido.appendChild(crear("span", null, `${icono} ${alerta.mensaje}`));
    contenido.appendChild(crear("span", "alerta__code", `${alerta.codigo} · en ${alerta.veces} factura${alerta.veces === 1 ? "" : "s"}`));
    item.appendChild(contenido);
    lista.appendChild(item);
  });
  cuerpo.appendChild(lista);
  return seccion;
}

/* ------------------------------ Informe PDF del lote ------------------------- */

function construirPdfLote(agregado, filas, rol, errores) {
  const doc = new DocumentoPdf();
  const referencia = `TRB-${huellaDe(filas.map((f) => `${f.nombre}${f.base}`).join("|")).toUpperCase().slice(0, 6)}`;
  doc.encabezado({ subtitulo: `Tablero anual ${agregado.anio} para el contador · Colombia · COP`, fecha: fechaHumana(), referencia });
  const colorRiesgo = agregado.nivel === "verde" ? PDF_COLOR.ok : agregado.nivel === "ambar" ? PDF_COLOR.alerta : PDF_COLOR.rojo;
  doc.kpis([
    { etiqueta: rol === "gasto" ? "Gastos soportados" : "Ingresos facturados", valor: dinero(agregado.base, "COP"), nota: `${agregado.ok.length} factura(s)` },
    { etiqueta: "Retenciones acumuladas", valor: dinero(agregado.retencion, "COP"), nota: "a título de renta" },
    { etiqueta: "Ahorro por deducciones", valor: dinero(agregado.ahorro, "COP"), nota: "estimado" },
    { etiqueta: "Riesgo global", valor: ETIQUETAS_RIESGO[agregado.nivel], nota: `${agregado.altas} alta(s) · ${agregado.medias} media(s)`, color: colorRiesgo, colorTexto: colorRiesgo },
  ]);

  doc.seccion("1. Resumen por mes");
  doc.tabla(
    [
      { titulo: "Mes", ancho: 1.6 },
      { titulo: "Facturas", ancho: 1.4, alinear: "der" },
      { titulo: "Base (COP)", ancho: 2.6, alinear: "der" },
      { titulo: "Retención (COP)", ancho: 2.6, alinear: "der" },
      { titulo: "Ahorro (COP)", ancho: 2.4, alinear: "der" },
    ],
    [
      ...agregado.meses
        .map((mes, i) => ({ mes, i }))
        .filter(({ mes }) => mes.n > 0)
        .map(({ mes, i }) => [MESES_CORTOS[i], String(mes.n), formatoCop.format(Math.round(mes.base)), formatoCop.format(Math.round(mes.retencion)), formatoCop.format(Math.round(mes.ahorro))]),
      [
        { t: "Total", negrita: true },
        { t: String(agregado.ok.length), negrita: true },
        { t: formatoCop.format(Math.round(agregado.base)), negrita: true },
        { t: formatoCop.format(Math.round(agregado.retencion)), negrita: true },
        { t: formatoCop.format(Math.round(agregado.ahorro)), negrita: true },
      ],
    ],
  );
  if (agregado.sinFecha > 0) doc.parrafo(`${agregado.sinFecha} factura(s) sin fecha de emisión legible: no aparecen en el resumen mensual.`, { tam: 7.8, color: PDF_COLOR.suave });

  doc.seccion("2. Detalle de comprobantes");
  doc.tabla(
    [
      { titulo: "Fecha", ancho: 1.7 },
      { titulo: "Emisor / archivo", ancho: 4.2 },
      { titulo: "Base", ancho: 2, alinear: "der" },
      { titulo: "Retención", ancho: 2, alinear: "der" },
      { titulo: "Riesgo", ancho: 1.6 },
    ],
    agregado.ok.map((fila) => [
      fila.fecha || "s/f",
      `${fila.emisor ? `${recortar(fila.emisor, 34)} · ` : ""}${fila.nombre}`,
      formatoCop.format(Math.round(fila.base)),
      formatoCop.format(Math.round(fila.retencion)),
      { t: ETIQUETAS_RIESGO[fila.nivel], negrita: true, color: fila.nivel === "verde" ? PDF_COLOR.ok : fila.nivel === "ambar" ? PDF_COLOR.alerta : PDF_COLOR.rojo },
    ]),
    { tam: 7.6 },
  );

  doc.seccion("3. Alertas consolidadas");
  if (agregado.alertas.length === 0) {
    doc.parrafo("Sin observaciones en ninguna factura.", { color: PDF_COLOR.ok });
  } else {
    doc.tabla(
      [
        { titulo: "Severidad", ancho: 1.5 },
        { titulo: "Código", ancho: 2 },
        { titulo: "Observación", ancho: 5.6 },
        { titulo: "Veces", ancho: 1, alinear: "der" },
      ],
      agregado.alertas.map((alerta) => [
        { t: String(alerta.severidad).toUpperCase(), negrita: true, color: alerta.severidad === "alta" ? PDF_COLOR.rojo : PDF_COLOR.alerta },
        alerta.codigo,
        alerta.mensaje,
        String(alerta.veces),
      ]),
    );
  }

  doc.seccion("4. Pre-llenado sugerido · Formulario 210");
  doc.tabla(
    [
      { titulo: "Concepto del formulario", ancho: 5.6 },
      { titulo: "Valor sugerido (COP)", ancho: 2.6, alinear: "der" },
    ],
    [
      ["Ingresos brutos por rentas de trabajo no laborales (honorarios y servicios)", { t: rol === "gasto" ? "—" : dinero(agregado.base, "COP"), negrita: true }],
      ["Costos y gastos procedentes (soportados)", { t: rol === "gasto" ? dinero(agregado.base, "COP") : "—", negrita: true }],
      ["Retenciones en la fuente a título de renta", { t: rol === "gasto" ? "—" : dinero(agregado.retencion, "COP"), negrita: true }],
      ["Ahorro fiscal estimado por deducciones (informativo)", { t: dinero(agregado.ahorro, "COP"), negrita: true }],
    ],
  );
  doc.parrafo(NOTA_FORMULARIO_210, { tam: 7.8, color: PDF_COLOR.suave });

  seccionCalendarioPdf(doc, rol === "gasto" ? almacenLeer(CLAVE_NIT) || "" : agregado.nit || almacenLeer(CLAVE_NIT) || "", agregado.retencion);

  if (errores.length > 0) {
    doc.seccion("Archivos no procesados");
    errores.forEach((error) => doc.vineta(error));
  }
  doc.espacio(6);
  doc.parrafo("Aritmética: motor determinista de Tributum (tax_engine.py). La IA clasifica y cita el Estatuto Tributario; nunca calcula cifras.", { tam: 7.8, color: PDF_COLOR.suave });
  return { doc, titulo: `Tributum · tablero anual ${agregado.anio} ${referencia}` };
}

function botonDescargaPdf(construir, etiqueta) {
  const boton = crear("button", "btn-resumen btn-pdf", etiqueta);
  boton.type = "button";
  boton.title = "Genera un PDF con marca, cifras, artículos citados, Formulario 210 sugerido y calendario";
  let temporizador = null;
  boton.addEventListener("click", () => {
    let mensaje = "{ph-check} PDF descargado";
    let exito = true;
    try {
      const { doc, titulo } = construir();
      descargarPdf(doc, titulo, "Tributum_informe");
    } catch (error) {
      mensaje = "{ph-warning} No se pudo generar el PDF";
      exito = false;
    }
    boton.classList.toggle("btn-resumen--ok", exito);
    escribir(boton, mensaje);
    if (temporizador) clearTimeout(temporizador);
    temporizador = setTimeout(() => {
      boton.classList.remove("btn-resumen--ok");
      escribir(boton, etiqueta);
    }, 2600);
  });
  return boton;
}

/* ------------------------------- Orquestación ------------------------------- */

async function procesarLote(entrada) {
  if (enviando || loteActivo || escaneando) return;
  loteActivo = true;
  bloquear(true);

  const zips = entrada.filter((archivo) => esZip(archivo.name));
  const sueltos = entrada.filter((archivo) => esXml(archivo.name));
  const ignorados = entrada.length - zips.length - sueltos.length;
  const resumen = [zips.length ? `${zips.map((z) => z.name).join(", ")}` : "", sueltos.length ? `${sueltos.length} XML` : ""].filter(Boolean).join(" + ");
  burbujaUsuario("Analiza estas facturas y arma mi tablero anual.", { name: resumen || "facturas" });
  const tarjeta = crearTarjetaLote();
  const lote = { cancelado: false };
  const errores = [];
  const alCancelar = () => {
    lote.cancelado = true;
    if (controladorAbort) controladorAbort.abort();
  };
  tarjeta.cancelar.addEventListener("click", alCancelar);

  try {
    // 1) Expandir ZIPs y validar cada XML.
    const candidatos = [...sueltos];
    for (const zip of zips) {
      if (zip.size > MAX_ZIP_BYTES) {
        errores.push(`${zip.name}: supera el límite de ${bytesLegibles(MAX_ZIP_BYTES)}`);
        continue;
      }
      try {
        escribir(tarjeta.texto, `Descomprimiendo ${zip.name}…`);
        const { archivos, omitidos } = await extraerXmlDeZip(zip);
        candidatos.push(...archivos);
        omitidos.forEach((motivo) => errores.push(`${zip.name} › ${motivo}`));
      } catch (error) {
        errores.push(`${zip.name}: ${error.message}`);
      }
    }
    const validos = [];
    candidatos.forEach((archivo) => {
      const motivo = errorXmlSilencioso(archivo);
      if (motivo) errores.push(`${archivo.name}: ${motivo}`);
      else validos.push(archivo);
    });
    if (validos.length > MAX_LOTE) {
      errores.push(`Se procesan solo los primeros ${MAX_LOTE} de ${validos.length} XML (límite del demo).`);
      validos.length = MAX_LOTE;
    }
    if (ignorados > 0) errores.push(`${ignorados} archivo(s) ignorado(s): solo se aceptan XML y ZIP en carga múltiple.`);

    if (validos.length === 0) {
      tarjeta.intro.textContent = "No encontré facturas XML válidas para procesar.";
      tarjeta.estado.hidden = true;
      tarjeta.detalle.panel.hidden = true;
      errores.forEach((error) => tarjeta.raiz.appendChild(crear("p", "alerta alerta--media", error)));
      return;
    }

    // 2) ¿Ventas o compras?
    tarjeta.intro.textContent = "Tablero anual · elige cómo tratar estas facturas.";
    escribir(tarjeta.texto, "Esperando tu elección…");
    const rol = await elegirRolLote(tarjeta, validos.length, errores.length ? ` (${errores.length} aviso${errores.length === 1 ? "" : "s"})` : "");
    if (rol === null) {
      tarjeta.intro.textContent = "Carga cancelada.";
      tarjeta.estado.hidden = true;
      tarjeta.detalle.panel.hidden = true;
      return;
    }

    // 3) Procesar con concurrencia limitada.
    tarjeta.intro.textContent = `Tablero anual · procesando ${validos.length} facturas con el motor determinista…`;
    const { tabla, filas: filasTabla } = crearTablaLote(validos);
    tarjeta.tabla.appendChild(tabla);
    const filas = new Array(validos.length).fill(null);
    let terminadas = 0;
    let siguiente = 0;
    const refrescar = (nombre) => {
      tarjeta.relleno.style.width = `${Math.round((terminadas / validos.length) * 100)}%`;
      escribir(tarjeta.texto, `${terminadas}/${validos.length} · ${nombre || "listo"}`);
      pintarKpisLote(tarjeta, agregarLote(filas.filter(Boolean)), terminadas, validos.length, rol);
      desplazar();
    };
    refrescar("iniciando");

    const trabajador = async () => {
      while (!lote.cancelado) {
        const indice = siguiente;
        siguiente += 1;
        if (indice >= validos.length) return;
        const archivo = validos[indice];
        filasTabla[indice].tr.className = "lote__fila lote__fila--proceso";
        filasTabla[indice].celdas[5].textContent = "analizando…";
        try {
          const mensaje = rol === "gasto" ? `Gasto soportado con la factura ${archivo.name}: ¿es deducible de mi renta?` : "";
          const datos = await pedirAnalisis(mensaje, archivo, rol, { trazas: false });
          filas[indice] = filaDeDatos(archivo.name, datos);
          // El tablero también alimenta la Declaración de Renta consolidada.
          registrarEnHistorial(datos);
        } catch (error) {
          if (lote.cancelado) return;
          filas[indice] = { ok: false, nombre: archivo.name, error: error.message || "error" };
          errores.push(`${archivo.name}: ${error.message || "error"}`);
        }
        terminadas += 1;
        pintarFilaLote(filasTabla[indice], filas[indice], "COP");
        refrescar(archivo.name);
      }
    };
    await Promise.all(Array.from({ length: Math.min(CONCURRENCIA_LOTE, validos.length) }, trabajador));

    // 4) Cierre: gráfico, alertas, calendario y PDF.
    const procesadas = filas.filter(Boolean);
    const agregado = agregarLote(procesadas);
    tarjeta.estado.hidden = true;
    pintarKpisLote(tarjeta, agregado, terminadas, validos.length, rol);
    tarjeta.intro.textContent = lote.cancelado
      ? `Carga cancelada: se muestran ${agregado.ok.length} de ${validos.length} facturas.`
      : `Tablero anual ${agregado.anio} listo: ${agregado.ok.length} de ${validos.length} facturas analizadas por el motor determinista.`;

    if (agregado.ok.length === 0) {
      errores.forEach((error) => tarjeta.resto.appendChild(crear("p", "alerta alerta--media", error)));
      return;
    }

    if (agregado.meses.some((mes) => mes.base > 0)) {
      const leyenda = crear("p", "lote__leyenda");
      leyenda.append(crear("span", "lote__ley lote__ley--base", rol === "gasto" ? "Gastos (base)" : "Ingresos (base)"), crear("span", "lote__ley lote__ley--ret", "Retención"));
      tarjeta.grafico.append(
        crear("p", "resumen-card__subtitulo", `Ingresos y retenciones por mes · ${agregado.anio}`),
        graficoMensual(agregado, true),
        leyenda,
      );
    }
    tarjeta.resto.appendChild(bloqueAlertasLote(agregado));
    tarjeta.resto.appendChild(
      bloqueCalendario({ nit: rol === "gasto" ? "" : agregado.nit, valor: rol === "gasto" ? 0 : agregado.retencion }),
    );
    tarjeta.acciones.hidden = false;
    tarjeta.acciones.append(
      botonDescargaPdf(() => construirPdfLote(agregado, procesadas, rol, errores), "{ph-download-simple} Descargar PDF del tablero anual"),
      tarjeta.detalle.boton,
    );
    tarjeta.detalle.cerrar(); // el tablero queda limpio; la tabla por factura vive tras «Ver más»
    if (errores.length > 0) {
      const detalle = crear("details");
      detalle.appendChild(crear("summary", null, `${errores.length} aviso(s) del proceso`));
      const lista = crear("ul", "resumen");
      errores.forEach((error) => lista.appendChild(crear("li", null, error)));
      detalle.appendChild(lista);
      tarjeta.resto.appendChild(detalle);
    }

    pintarPanelLote(agregado);
    registrarAhorro(`lote|${rol}|${validos.map((v) => `${v.name}:${v.size}`).join(",")}`, agregado.ahorro);
    animarCifras(tarjeta.raiz);
  } catch (error) {
    burbujaError(`No se pudo procesar el lote: ${error.message}`);
  } finally {
    loteActivo = false;
    bloquear(false);
    escribir(pista, PISTA_POR_DEFECTO);
    if (inputArchivo) inputArchivo.value = "";
    desplazar();
  }
}


/* ========================================================================== */
/* Trazas reales por SSE (opcional) · selección y arrastre de archivos         */
/* ========================================================================== */

/* El backend puede emitir eventos «traza» reales para una consulta identificada por
 * trace_id. Si no los anuncia en /api/salud, la Caja de Cristal usa su simulación. */
let trazas = null;

function cerrarTrazas() {
  if (trazas && trazas.es) {
    try {
      trazas.es.close();
    } catch (error) {
      /* ya estaba cerrada */
    }
  }
  trazas = null;
}

function abrirTrazas() {
  cerrarTrazas();
  if (!backendTrazas || typeof window.EventSource !== "function") return null;
  const id =
    window.crypto && typeof window.crypto.randomUUID === "function"
      ? window.crypto.randomUUID()
      : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
  const traza = { id, es: null, eventos: [], escuchador: null, creada: performance.now() };
  try {
    const fuente = new EventSource(`${TRAZAS_URL}/${encodeURIComponent(id)}`);
    fuente.addEventListener("traza", (mensaje) => {
      try {
        const evento = JSON.parse(mensaje.data);
        traza.eventos.push(evento);
        if (traza.escuchador) traza.escuchador(evento);
      } catch (error) {
        /* evento mal formado: se ignora */
      }
    });
    fuente.addEventListener("fin", () => fuente.close());
    fuente.onerror = () => fuente.close(); // sin reintentos infinitos si el endpoint no existe
    traza.es = fuente;
  } catch (error) {
    return null;
  }
  trazas = traza;
  return id;
}

/* ------------------------- Selección / soltado de archivos ------------------ */

/** Decide qué hacer con lo que el usuario eligió o soltó: un archivo, varios XML o un ZIP. */
function manejarArchivosSeleccionados(archivos) {
  const lista = Array.from(archivos || []);
  if (lista.length === 0) return;
  if (enviando || escaneando || loteActivo) {
    burbujaError("Espera a que termine el análisis en curso para adjuntar otro archivo.");
    return;
  }
  const hayZip = lista.some((archivo) => esZip(archivo.name));
  const cantidadXml = lista.filter((archivo) => esXml(archivo.name)).length;
  if (hayZip || cantidadXml > 1) {
    procesarLote(lista);
    return;
  }
  const archivo = lista[0];
  if (esAudio(archivo.name)) {
    if (audioValido(archivo)) seleccionarAdjunto(archivo, "audio");
  } else if (esImagen(archivo.name)) {
    if (imagenValida(archivo)) procesarEscaneo(archivo);
  } else if (archivoValido(archivo)) {
    seleccionarAdjunto(archivo, "xml");
  }
}

/* ------------------------ Animación al arrastrar un archivo ----------------- */

const zonaSoltar = $("dropzone");
let profundidadArrastre = 0;

function arrastraArchivos(evento) {
  const tipos = evento.dataTransfer && evento.dataTransfer.types;
  return Boolean(tipos && Array.from(tipos).includes("Files"));
}

/** Adivina el tipo por el MIME que expone el navegador mientras se arrastra (el nombre aún no se conoce). */
function describirArrastre(evento) {
  const items = evento.dataTransfer && evento.dataTransfer.items ? Array.from(evento.dataTransfer.items).filter((i) => i.kind === "file") : [];
  const tipos = items.map((item) => item.type || "");
  const cuenta = (patron) => tipos.filter((tipo) => patron.test(tipo)).length;
  const total = items.length;
  const xml = cuenta(/xml/);
  if (cuenta(/zip/)) {
    return { icono: "{ph-file-zip}", titulo: "Suelta el ZIP y armo tu tablero anual", sub: "Descomprimo y analizo cada factura XML", tipo: "lote" };
  }
  if (total > 1 && xml === total) {
    return { icono: "{ph-files}", titulo: `Suelta las ${total} facturas`, sub: "Armo un tablero con retenciones, deducciones y alertas", tipo: "lote" };
  }
  if (xml === 1 && total === 1) {
    return { icono: "{ph-file-text}", titulo: "Suelta la factura electrónica", sub: "XML UBL 2.1 de la DIAN", tipo: "xml" };
  }
  if (cuenta(/^audio\//)) {
    return { icono: "{ph-microphone}", titulo: "Suelta la nota de voz", sub: "La transcribo con Whisper y la analizo", tipo: "audio" };
  }
  if (cuenta(/^image\//)) {
    return { icono: "{ph-camera}", titulo: "Suelta la foto del recibo", sub: "Leo el gasto y calculo el IVA descontable", tipo: "recibo" };
  }
  return {
    icono: "{ph-tray-arrow-down}",
    titulo: "Suelta tu archivo aquí",
    sub: "Factura XML · varias facturas · ZIP · nota de voz · foto de recibo",
    tipo: "general",
  };
}

function mostrarZonaSoltar(evento) {
  if (!zonaSoltar) return;
  const info = describirArrastre(evento);
  escribir($("dropzone_icono"), info.icono);
  escribir($("dropzone_titulo"), info.titulo);
  escribir($("dropzone_sub"), info.sub);
  zonaSoltar.dataset.tipo = info.tipo;
  zonaSoltar.hidden = false;
  const raiz = $("root-wrapper");
  if (raiz) raiz.classList.add("app--arrastrando");
}

function ocultarZonaSoltar() {
  profundidadArrastre = 0;
  if (zonaSoltar) zonaSoltar.hidden = true;
  const raiz = $("root-wrapper");
  if (raiz) raiz.classList.remove("app--arrastrando");
}

/** Onda expansiva en el punto donde se soltó el archivo. */
function ondaAlSoltar(x, y) {
  if (REDUCIR_MOVIMIENTO) return;
  const onda = crear("span", "dz-onda");
  onda.style.left = `${x}px`;
  onda.style.top = `${y}px`;
  document.body.appendChild(onda);
  setTimeout(() => onda.remove(), 900);
}

function iniciarDropzone() {
  document.addEventListener("dragenter", (evento) => {
    if (!arrastraArchivos(evento)) return;
    evento.preventDefault();
    profundidadArrastre += 1;
    mostrarZonaSoltar(evento);
  });
  document.addEventListener("dragover", (evento) => {
    if (!arrastraArchivos(evento)) return;
    evento.preventDefault(); // obligatorio para que el navegador permita soltar
    if (evento.dataTransfer) evento.dataTransfer.dropEffect = "copy";
  });
  document.addEventListener("dragleave", (evento) => {
    if (!arrastraArchivos(evento)) return;
    profundidadArrastre = Math.max(0, profundidadArrastre - 1);
    if (profundidadArrastre === 0) ocultarZonaSoltar();
  });
  document.addEventListener("drop", (evento) => {
    if (!arrastraArchivos(evento)) return;
    evento.preventDefault(); // evita que el navegador abra el archivo en la pestaña
    ocultarZonaSoltar();
    ondaAlSoltar(evento.clientX, evento.clientY);
    manejarArchivosSeleccionados(evento.dataTransfer.files);
  });
  window.addEventListener("blur", ocultarZonaSoltar);
}


/* ========================================================================== */
/* Resumen ejecutivo arriba + «Ver más» para el análisis completo              */
/* ========================================================================== */

/** Panel plegable con animación suave. `boton` se coloca donde convenga (junto a las acciones). */
function crearDetalle(nodos, { etiqueta = "Ver más", abierto = false } = {}) {
  const panel = crear("div", "detalle");
  const interior = crear("div", "detalle__interior");
  nodos.forEach((nodo) => {
    if (nodo) interior.appendChild(nodo);
  });
  panel.appendChild(interior);

  const boton = crear("button", "btn-vermas");
  boton.type = "button";
  const texto = crear("span", "btn-vermas__texto", etiqueta);
  boton.append(texto, crear("span", "btn-vermas__flecha", "▾"));

  const aplicar = (abrir) => {
    panel.classList.toggle("is-abierto", abrir);
    boton.classList.toggle("is-abierto", abrir);
    boton.setAttribute("aria-expanded", abrir ? "true" : "false");
    texto.textContent = abrir ? "Ver menos" : etiqueta;
    try {
      panel.inert = !abrir; // lo plegado no recibe foco ni lectores de pantalla
    } catch (error) {
      /* navegador sin inert */
    }
  };
  boton.addEventListener("click", () => {
    const abrir = !panel.classList.contains("is-abierto");
    aplicar(abrir);
    if (abrir) setTimeout(() => panel.scrollIntoView({ behavior: REDUCIR_MOVIMIENTO ? "auto" : "smooth", block: "nearest" }), 380);
  });
  aplicar(abierto);
  return {
    panel,
    boton,
    abrir: () => aplicar(true),
    cerrar: () => aplicar(false),
    estaAbierto: () => panel.classList.contains("is-abierto"),
  };
}

/** Abre el detalle y lleva la vista (con un destello) hasta el bloque pedido. */
function mostrarEnDetalle(detalle, nodo, despuesDeAbrir) {
  if (!nodo) return;
  const estabaAbierto = detalle.estaAbierto();
  detalle.abrir();
  setTimeout(
    () => {
      if (despuesDeAbrir) despuesDeAbrir();
      nodo.scrollIntoView({ behavior: REDUCIR_MOVIMIENTO ? "auto" : "smooth", block: "center" });
      nodo.classList.remove("flash");
      void nodo.offsetWidth;
      nodo.classList.add("flash");
      setTimeout(() => nodo.classList.remove("flash"), 1700);
    },
    estabaAbierto ? 0 : 380,
  );
}

function chipAccion(texto, variante, alActivar) {
  const boton = crear("button", `chip chip--btn${variante ? ` chip--${variante}` : ""}`, texto);
  boton.type = "button";
  boton.addEventListener("click", alActivar);
  return boton;
}

/** Tarjeta de cifra clave: etiqueta, valor grande con count-up y una nota corta. */
function kpiResumen({ etiqueta, valor, moneda, nota, tono, alPorque }) {
  const caja = crear("div", `kpi${tono ? ` kpi--${tono}` : ""}`);
  const rotulo = crear("div", "kpi__label");
  rotulo.appendChild(crear("span", null, etiqueta));
  if (alPorque) {
    const boton = crear("button", "why-btn kpi__why", "?");
    boton.type = "button";
    boton.title = "¿Por qué este número?";
    boton.setAttribute("aria-label", `¿Por qué este número? ${etiqueta}`);
    boton.addEventListener("click", alPorque);
    rotulo.appendChild(boton);
  }
  const contenedorValor = crear("div", "kpi__valor");
  const formato = moneda === "COP" ? formatoCop : formatoDecimalMoneda;
  const num = crear("span", "kpi__num", Number.isFinite(valor) ? formato.format(valor) : "n/d");
  contenedorValor.append(crear("span", "kpi__moneda", moneda), num);
  if (Number.isFinite(valor)) {
    num.dataset.valor = String(valor);
    contarHasta(num, valor, (v) => formato.format(moneda === "COP" ? Math.round(v) : v), { desde: 0, duracion: 1200, retraso: 150 });
  }
  caja.append(rotulo, contenedorValor);
  if (nota) caja.appendChild(crear("div", "kpi__nota", nota));
  return caja;
}

/** El vencimiento más urgente para el NIT que ya conocemos (o una invitación a ponerlo). */
function chipCalendario(datos, alActivar) {
  const nit = parsearNit(nitDe(datos));
  if (!nit) return chipAccion("{ph-calendar-blank} Calendario por NIT", "", alActivar);
  const filas = calcularVencimientos(nit, new Date());
  const urgencia = { vencida: 0, hoy: 1, pronto: 2, ok: 3 };
  const peor = [...filas].sort((a, b) => urgencia[a.estado.clave] - urgencia[b.estado.clave] || a.estado.dias - b.estado.dias)[0];
  if (!peor) return chipAccion("{ph-calendar-blank} Calendario por NIT", "", alActivar);
  const corto = { renta: "Renta", iva: "IVA", retencion: "Retención" }[peor.clave] || peor.titulo;
  const variante = peor.estado.clave === "vencida" ? "no" : peor.estado.clave === "ok" ? "ok" : "warn";
  return chipAccion(`{ph-calendar-blank} ${corto} · ${peor.estado.texto.toLowerCase()}`, variante, alActivar);
}

function tarjetaResumen(datos, riesgo, bloques, detalle) {
  const c = datos.calculo;
  const f = datos.factura;
  const sem = datos.analisis_semantico || {};
  const moneda = c.moneda || MONEDA_POR_DEFECTO;
  const esGasto = c.rol === "gasto";
  const pasos = pasosCascada(datos);
  const alertas = Array.isArray(datos.alertas) ? datos.alertas : [];
  const altas = alertas.filter((a) => a.severidad === "alta").length;

  const tarjeta = crear("section", "resumen-card");

  // Cabecera: qué es y de dónde salió.
  const cabecera = crear("header", "resumen-card__head");
  const titulos = crear("div", "resumen-card__titulos");
  const concepto =
    ETIQUETAS_CONCEPTO[c.categoria_concepto] || c.categoria_descripcion || sem.tipo_concepto || (esGasto ? "Gasto" : "Ingreso");
  titulos.append(
    crear("h3", null, esGasto ? "Resumen de tu gasto" : "Resumen de tu ingreso"),
    crear(
      "p",
      "resumen-card__sub",
      f
        ? `${recortar(f.emisor_razon_social || "Comprobante", 38)} · ${[f.tipo_comprobante, f.numero].filter(Boolean).join(" ")}`
        : `${concepto} · cifras de tu mensaje`,
    ),
  );
  const insignias = crear("div", "resumen-card__insignias");
  insignias.append(
    chip(
      `${datos.estado === "valido" ? "{ph-check} " : ""}${datos.estado || "analizado"}${typeof datos.puntaje === "number" ? ` · ${datos.puntaje}/100` : ""}`,
      datos.estado === "valido" ? "ok" : datos.estado === "invalido" ? "no" : "warn",
    ),
    badgeProveedor(datos.analisis_semantico),
  );
  cabecera.append(titulos, insignias);
  tarjeta.appendChild(cabecera);

  // Tres cifras clave.
  const irAPorque = (clave) => () =>
    mostrarEnDetalle(detalle, bloques.matematica, () => {
      const boton = bloques.matematica.querySelector(`.why-btn[data-porque="${clave}"]`);
      const caja = boton ? boton.closest(".fact") : null;
      if (boton && caja && !caja.classList.contains("fact--activo")) boton.click();
    });
  const kpis = crear("div", "kpis");
  if (esGasto) {
    const iva = f && Number.isFinite(f.iva_monto) ? f.iva_monto : 0;
    const costoReal = pasos ? pasos[pasos.length - 1].valor : null;
    kpis.append(
      kpiResumen({ etiqueta: "Total pagado", valor: (Number(c.base_gravable) || 0) + iva, moneda, nota: iva > 0 ? `base + IVA ${dinero(iva, moneda)}` : "base del gasto", alPorque: irAPorque("base") }),
      kpiResumen({ etiqueta: "Ahorro fiscal estimado", valor: Number(c.ahorro_por_deduccion) || 0, moneda, tono: "acento", nota: c.es_deducible === false ? "gasto no deducible" : `${porcentaje(tasaMarginalPct(c))} marginal`, alPorque: irAPorque("ahorro") }),
      kpiResumen({ etiqueta: "Costo real", valor: costoReal, moneda, tono: "primario", nota: "tras IVA y ahorro" }),
    );
  } else {
    const ret = Number(c.retencion_fuente) || 0;
    kpis.append(
      kpiResumen({ etiqueta: "Retención en la fuente", valor: ret, moneda, nota: ret > 0 ? `${porcentaje(tasaRetencionPct(c))} sobre ${dinero(c.base_gravable, moneda)}` : "no aplica", alPorque: irAPorque("retencion") }),
      kpiResumen({ etiqueta: "Ahorro fiscal estimado", valor: Number(c.ahorro_por_deduccion) || 0, moneda, tono: "acento", nota: Number(c.ahorro_por_deduccion) > 0 ? `${porcentaje(tasaMarginalPct(c))} marginal sobre ${dinero(c.base_deducible, moneda)}` : "sin gasto deducible", alPorque: irAPorque("ahorro") }),
      kpiResumen({ etiqueta: "Neto a recibir", valor: Number(c.costo_neto), moneda, tono: "primario", nota: "tras la retención", alPorque: irAPorque("neto") }),
    );
  }
  tarjeta.appendChild(kpis);

  // Chips que llevan al detalle correspondiente.
  const chips = crear("div", "resumen-chips");
  const variante = riesgo.nivel === "verde" ? "ok" : riesgo.nivel === "rojo" ? "no" : "warn";
  chips.append(
    chipAccion(`{ph-scales} ${ETIQUETAS_RIESGO[riesgo.nivel]}`, variante, () => mostrarEnDetalle(detalle, bloques.radar)),
    chipAccion(
      alertas.length === 0 ? "{ph-check} Sin alertas" : `{ph-warning} ${alertas.length} alerta${alertas.length === 1 ? "" : "s"}`,
      alertas.length === 0 ? "ok" : altas > 0 ? "no" : "warn",
      () => mostrarEnDetalle(detalle, bloques.alertas),
    ),
    chipCalendario(datos, () => mostrarEnDetalle(detalle, bloques.calendario)),
    chipAccion("{ph-sliders-horizontal} ¿Y si…?", "", () => mostrarEnDetalle(detalle, bloques.simulador)),
  );
  if (c.regimen === "exportacion_servicios") chips.appendChild(chip("{ph-globe-hemisphere-west} Exportación · IVA exento", "ok"));
  tarjeta.appendChild(chips);

  // Gráfico cascada (se entiende en 5 segundos).
  if (pasos && pasos.length >= 3) {
    const grafico = crear("div", "resumen-card__grafico");
    grafico.append(
      crear("p", "resumen-card__subtitulo", esGasto ? "De lo que pagas al costo real" : "Del ingreso a tu bolsillo"),
      dibujarCascada(pasos, moneda),
    );
    tarjeta.appendChild(grafico);
  }

  // Acciones: lo esencial a la vista y «Ver más» para el resto.
  const acciones = crear("div", "acciones-resp");
  acciones.append(
    botonDescargaPdf(() => construirPdfAnalisis(datos), "{ph-download-simple} PDF para el contador"),
    botonResumenFiscal(datos),
    detalle.boton,
  );
  tarjeta.appendChild(acciones);
  return tarjeta;
}

function renderRespuesta(datos, evidencia) {
  const contenedor = crear("div", "respuesta");
  contenedor.appendChild(crear("p", "respuesta__mensaje", datos.mensaje || "Respuesta sin mensaje."));

  if (datos.calculo) {
    // Panel lateral de telemetría: montos en COP, sustento legal y alertas.
    pintarPanelFiscal(datos);
    const riesgo = evaluarRiesgo(datos, textoUltimaConsulta);

    const bloques = {
      comprobante: cabeceraComprobante(datos),
      legal: bloqueLegal(datos),
      matematica: bloqueMatematica(datos),
      simulador: bloqueSimulador(datos),
      radar: bloqueRadar(datos, textoUltimaConsulta),
      exportacion: datos.calculo.regimen === "exportacion_servicios" ? bloqueExportacion(datos) : null,
      alertas: bloqueAlertas(datos),
      calendario: bloqueCalendario({ nit: nitDe(datos), valor: Number(datos.calculo.retencion_fuente) || 0 }),
    };

    let tecnico = null;
    if (Array.isArray(datos.resumen) && datos.resumen.length > 0) {
      tecnico = crear("details", "resumen-tecnico");
      const lista = crear("ul", "resumen");
      datos.resumen.forEach((linea) => lista.appendChild(crear("li", null, linea)));
      tecnico.append(crear("summary", null, "Ver resumen técnico"), lista);
    }

    const detalle = crearDetalle(
      [
        bloqueRecibo(evidencia),
        bloques.comprobante,
        bloques.legal,
        bloques.matematica,
        bloques.simulador,
        bloques.radar,
        bloques.exportacion,
        bloques.alertas,
        bloques.calendario,
        tecnico,
      ],
      { etiqueta: "Ver más · análisis completo" },
    );
    contenedor.append(tarjetaResumen(datos, riesgo, bloques, detalle), detalle.panel);
  } else if (datos.sustento_legal && datos.sustento_legal.fragmento) {
    // Consulta libre (sin cifras): mensaje informativo + sustento legal recuperado.
    contenedor.appendChild(bloqueLegal(datos));
  }

  burbujaBot(contenedor);
  if (datos.calculo) {
    registrarEnHistorial(datos);
    animarCifras(contenedor);
    registrarAhorroDeAnalisis(datos);
  }
}

/* ================================ Eventos ================================= */

// Todos los listeners se registran sólo si el nodo existe: el composer se está
// rediseñando y un id renombrado no debe tumbar el script al cargar.
if (formulario) formulario.addEventListener("submit", enviarFormulario);

// Los chips disparan el mismo pipeline del composer (sin duplicar reglas de envío).
if (sugerencias) {
  sugerencias.addEventListener("click", (evento) => {
    const objetivo = evento.target;
    const boton = objetivo && typeof objetivo.closest === "function"
      ? objetivo.closest(".sugerencia")
      : null;
    if (!boton || boton.disabled) return;
    const accion = ACCIONES_RAPIDAS[boton.dataset.accion];
    if (!accion) return;
    Promise.resolve(accion()).catch((error) => {
      burbujaError(`No se pudo ejecutar la consulta rápida: ${error.message}`);
    });
  });
}

// Micrófonos: el del composer (#grabar) y el que vive junto a Enviar (#grabar_send).
[botonGrabar, botonGrabarEnviar].forEach((boton) => {
  if (boton) boton.addEventListener("click", alternarGrabacion);
});

if (!soportaGrabacion()) {
  [botonGrabar, botonGrabarEnviar].forEach((boton) => {
    if (!boton) return;
    boton.disabled = true;
    boton.title = "Tu navegador no soporta MediaRecorder";
  });
  escribir(textoGrabar, "Grabación no disponible");
  escribir(textoGrabarEnviar, "Grabación no disponible");
}

if (inputMensaje) {
  inputMensaje.addEventListener("keydown", (evento) => {
    if (evento.key === "Enter") {
      evento.preventDefault();
      if (formulario) formulario.requestSubmit();
    }
  });
}

if (inputArchivo) {
  inputArchivo.addEventListener("change", (evento) => {
    const archivos = Array.from(evento.target.files || []);
    if (archivos.length === 0) return;
    // Varios XML o un ZIP → tablero anual; un solo XML → flujo normal.
    if (archivos.length > 1 || esZip(archivos[0].name)) {
      manejarArchivosSeleccionados(archivos);
      return;
    }
    const archivo = archivos[0];
    if (!archivoValido(archivo)) {
      quitarAdjunto();
      return;
    }
    seleccionarAdjunto(archivo, "xml");
  });
}

if (botonLimpiar) botonLimpiar.addEventListener("click", quitarAdjunto);

// Escáner de recibos físicos: se elige una imagen y la visión simulada la lee.
if (inputEscaneo) {
  inputEscaneo.addEventListener("change", (evento) => {
    const archivo = evento.target.files[0];
    if (!archivo) return;
    if (!imagenValida(archivo)) {
      inputEscaneo.value = "";
      return;
    }
    procesarEscaneo(archivo);
  });
}

// Switch superior: Exportador de servicios / Exportación de servicios.
if (botonExportador) {
  botonExportador.addEventListener("click", alternarModoExportador);
}

// Declaración de Renta: descarga el historial de la sesión como Excel.
const botonExcel = $("descargar_excel");
if (botonExcel) {
  botonExcel.addEventListener("click", descargarExcelRenta);
}

// Arrastrar y soltar (con animación): ver iniciarDropzone().

// Al salir de la página liberamos el micrófono si quedó una grabación abierta.
window.addEventListener("pagehide", () => {
  liberarMicrofono();
  if (grabadora && grabadora.state !== "inactive") {
    try {
      grabadora.stop();
    } catch (error) {
      /* sin acción: la página se está cerrando */
    }
  }
});

// Si el navegador restaura la página desde bfcache (atrás/adelante), se borra
// cualquier cifra o historial que pudiera quedar en memoria de la visita previa.
window.addEventListener("pageshow", (evento) => {
  if (evento.persisted) limpiarSesionFinanciera();
});

actualizarBotonGrabar();
actualizarBotonEscaneo();
actualizarModoExportador();

async function verificarServicio() {
  const contenedor = $("estado_servicio");
  const texto = $("estado_texto");
  /* Pinta el estado del motor sólo si la cabecera existe: la auditoría de salud no
   * debe romper la carga de la página si el rediseño mueve esos nodos. */
  const pintar = (estado, mensaje) => {
    if (contenedor) {
      contenedor.dataset.estado = estado;
      contenedor.title = mensaje;
    }
    escribir(texto, mensaje);
  };

  try {
    const respuesta = await fetch(SALUD_URL, { headers: { Accept: "application/json" } });
    if (!respuesta.ok) throw new Error(`HTTP ${respuesta.status}`);
    const datos = await respuesta.json();
    backendTrazas = Boolean(datos.trazas);
    backendSimulador = Boolean(datos.simulador);
    pintar("ok", `Motor activo · v${datos.version}`);
  } catch (error) {
    pintar("error", "Backend no disponible");
  }
}

iniciarAhorro();
iniciarDropzone();
verificarServicio();
