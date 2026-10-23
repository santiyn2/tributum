# Documento de Especificación de Requisitos de Software (SRS)
## Sistema: Tributum — Asistente Tributario e Inteligencia Fiscal Híbrida para Colombia

---

## 1. Visión General del Sistema y Descripción del Proyecto

### 1.1. Nombre del Producto
**Tributum**

### 1.2. Dominio Fiscal
* **Jurisdicción:** República de Colombia (DIAN - Dirección de Impuestos y Aduanas Nacionales).
* **Marco Legal:** Estatuto Tributario Colombiano (Decreto 624 de 1989 y reformas subsiguientes), Decreto Único Reglamentario (DUR) en materia tributaria.
* **Moneda Oficial:** Peso Colombiano (**COP**).
* **Estándar de Comprobantes:** Facturación Electrónica UBL 2.1 (DIAN).

### 1.3. Propósito del Sistema
Tributum es un copiloto fiscal de tiempo real con fricción cero, diseñado específicamente para freelancers, desarrolladores de software y trabajadores independientes en Colombia. Su propósito central es democratizar y simplificar el cumplimiento tributario, automatizando la interpretación de facturas electrónicas, notas de voz y consultas en lenguaje natural, garantizando al mismo tiempo **cero alucinaciones financieras** mediante la separación estricta entre la comprensión semántica (IA) y el procesamiento aritmético determinista (Python/Decimal).

### 1.4. Público Objetivo
* **Freelancers y Desarrolladores de Software independientes:** Profesionales que emiten facturas electrónicas o reciben pagos del exterior (exportación de servicios) y necesitan calcular con precisión retenciones en la fuente (Honorarios vs. Servicios Técnicos), deducciones de renta (Art. 107 ET) e IVA.
* **Contadores y Asesores:** Usuarios que requieren resúmenes técnicos estructurados, trazables y auditables para respaldar la contabilidad de sus clientes independientes.

---

## 2. Requisitos Funcionales (RF)

Los siguientes requisitos funcionales detallan el comportamiento del sistema, sus entradas, procesamiento y salidas esperadas:

### RF-01: Ingesta y Parsing de Facturas Electrónicas XML
* **Descripción:** Procesamiento automatizado de comprobantes electrónicos bajo la estructura UBL 2.1 exigida por la DIAN, así como esquemas XML genéricos compatibles.
* **Entradas:** Archivo adjunto con extensión `.xml` (tamaño configurable, por defecto hasta 2 MB).
* **Procesamiento:** 
  * Extracción robusta de campos clave mediante el módulo `xml_parser.py`.
  * Validación y extracción de Emisor, Receptor, Base Gravable, Monto de IVA y Total del Comprobante.
  * Extracción de identificadores únicos: NIT (con validación de dígito de verificación módulo 11) y CUFE (Código Único de Factura Electrónica de 96 caracteres hexadecimales).
* **Salidas:** Objeto estructurado con metadatos del comprobante, versión UBL, CUFE, montos desglosados y observaciones de validez estructural.

### RF-02: Transcripción y Procesamiento de Notas de Voz
* **Descripción:** Recepción y conversión de notas de voz en lenguaje natural a texto estructurado para el análisis fiscal.
* **Entradas:** Archivos de audio (`.mp3`, `.wav`, `.m4a`, `.ogg`, `.webm`, `.opus`, etc.) de hasta 25 MB, o captura de audio directa desde el navegador mediante la API web `MediaRecorder`.
* **Procesamiento:** 
  * Envío del flujo de audio a la API de Groq Whisper (`whisper-large-v3-turbo`) conservando la extensión del archivo.
  * Transcripción automática a texto en español latinoamericano. En caso de acompañarse de un mensaje de texto libre, la transcripción se concatena de forma inteligente.
* **Salidas:** Texto plano transcrito integrado al flujo de intenciones del agente semántico.

### RF-03: Extracción Semántica y Consultas en Texto Libre
* **Descripción:** Capacidad de interpretar solicitudes y declaraciones financieras hechas por el usuario en lenguaje coloquial (ej. *"Facturé 8 millones por desarrollo y compré un monitor de 2 millones"*).
* **Entradas:** Cadena de texto libre ingresada en la interfaz web de usuario.
* **Procesamiento:** 
  * Conversión NL-to-JSON forzada (*Structured Outputs*) utilizando esquemas estrictos de intención (`IntencionUsuario`).
  * Extracción determinista complementaria mediante el módulo `montos.py` para identificar cifras monetarias expresadas en palabras o números, previniendo alucinaciones en los montos declarados.
  * Mapeo de variables clave: `base_gravable`, `monto_gasto`, `tipo_concepto`, `es_deducible`.
* **Salidas:** Estructura JSON tipada con la intención clasificada y los montos validados cruzados contra la fuente.

### RF-04: Recuperación Aumentada por Generación (RAG Legal)
* **Descripción:** Motor de búsqueda y recomendación normativa contextual basado en el Estatuto Tributario colombiano.
* **Entradas:** Concepto fiscal analizado o consulta del usuario.
* **Procesamiento:** 
  * Búsqueda léxica y semántica (TF-IDF y ponderación por palabras clave) sobre el corpus normativo indexado en `normativa.md`.
  * Recuperación de artículos clave del Estatuto Tributario (ej. Art. 107 para causalidad de deducciones, Art. 383 y 392 para retención en la fuente, Art. 481 para exportación de servicios).
* **Salidas:** Referencias legales explícitas, extractos normativos y citas exactas inyectadas en la respuesta del sistema.

### RF-05: Motor Matemático Determinista Desacoplado
* **Descripción:** Núcleo de cálculo financiero estricto, completamente aislado de los modelos probabilísticos de Inteligencia Artificial.
* **Entradas:** Base gravable, indicadores de gasto deducible, tipo de concepto y bandera de exportación.
* **Procesamiento:** 
  * Ejecución aritmética de retenciones en la fuente (10% Honorarios según Art. 392 ET, 11% Servicios Técnicos según Art. 383 ET), cálculo de IVA, deducción de renta y ahorro fiscal.
  * Empleo exclusivo del tipo de dato `Decimal` de Python con redondeo estricto `ROUND_HALF_UP` para evitar errores de punto flotante.
  * Barrera anti-matemática que intercepta y descarta cualquier intento de cálculo numérico generado por la IA.
* **Salidas:** Métricas financieras exactas (`retencion_fuente`, `base_deducible`, `ahorro_por_deduccion`, `costo_neto`, `detalle_calculo`).

### RF-06: Cadena de Redundancia y Tolerancia a Fallos (Multi-tier Failover)
* **Descripción:** Sistema de respaldo automático de proveedores de IA para garantizar disponibilidad continua ante interrupciones externas.
* **Entradas:** Solicitud de análisis semántico.
* **Procesamiento:** 
  * Orquestación jerárquica en cascada: 
    1. **Google Gemini directo** (SDK oficial `google-genai` con `GEMINI_API_KEY`).
    2. **Gemini vía OpenRouter** (`OPENROUTER_API_KEY`, `google/gemini-2.5-flash`, salida JSON forzada).
    3. **Analizador Determinista Local** (Fallback definitivo sin dependencia de red).
  * Manejo automático de excepciones por códigos HTTP 503, agotar cuotas (Rate Limit / 429) o tiempos de espera agotados (`timeout`).
* **Salidas:** Respuesta semántica procesada con metadatos del proveedor y origen utilizados (`llm` o `fallback`).

### RF-07: Telemetría y Registro en "Caja de Cristal"
* **Descripción:** Panel de observabilidad en tiempo real que detalla cada etapa interna de procesamiento del pipeline.
* **Entradas:** Eventos de ejecución del backend durante la solicitud.
* **Procesamiento:** 
  * Generación y registro secuencial de trazas: Parseo XML $\rightarrow$ Análisis Semántico LLM $\rightarrow$ Búsqueda RAG Legal $\rightarrow$ Motor Matemático Python.
* **Salidas:** Interfaz visual de "Caja de Cristal" en el frontend que muestra paso a paso el estado y éxito de cada fase del pipeline.

### RF-08: Radar de Auditoría DIAN (Evaluación de Riesgo)
* **Descripción:** Sistema de evaluación heurística de riesgo fiscal basado en la normativa colombiana de evasión y el Art. 647 del Estatuto Tributario (Sanción por inexactitud).
* **Entradas:** Datos del comprobante, tipología del gasto, causalidad y alertas detectadas.
* **Procesamiento:** 
  * Análisis de términos de riesgo (`PALABRAS_RIESGO` como turismo, gastos personales, etc.) y verificación de deducibilidad estructural.
  * Puntuación de cumplimiento y asignación dinámica de nivel de riesgo (Rojo / Ámbar / Verde).
* **Salidas:** Indicador visual de radar de auditoría con desglose de observaciones y severidad.

### RF-09: Modo Desarrollador / Exportación de Servicios
* **Descripción:** Configuración especializada para profesionales de tecnología que prestan servicios digitales desde Colombia hacia el exterior.
* **Entradas:** Activación del interruptor de exportación en la interfaz de usuario.
* **Procesamiento:** 
  * Detección y aplicación del régimen de exportación de servicios (Art. 481 ET literal c), aplicando IVA exento (0%) y tarifa de retención en la fuente del 0% (por no haber agente retenedor nacional).
  * Integración de referencia de TRM (Tasa Representativa del Mercado) fija o configurable en COP.
* **Salidas:** Cálculos financieros ajustados al régimen de exportación con sus debidas notas normativas.

### RF-10: Exportación de Resumen para Contabilidad
* **Descripción:** Funcionalidad de copiado rápido con un solo clic para generar un informe plano autocontenido listo para ser enviado al contador del usuario.
* **Entradas:** Clic del usuario en el botón de resumen fiscal tras obtener el cálculo.
* **Procesamiento:** 
  * Consolidación estructurada en texto plano de: fecha, origen, proveedor de IA, datos del comprobante, valores en COP, retenciones, ahorros, referencias legales y alertas de auditoría.
  * Uso de la API del portapapeles del navegador (`navigator.clipboard`) con fallback de compatibilidad.
* **Salidas:** Texto copiado al portapapeles con confirmación visual temporal al usuario.

---

## 3. Requisitos No Funcionales (RNF)

Los requisitos no funcionales definen los atributos de calidad, restricciones y características operativas del sistema:

### RNF-01: Precisión Aritmética y Cero Alucinación (Confiabilidad)
* **Especificación:** Tolerancia cero a errores numéricos en la liquidación de impuestos y retenciones. Todos los cálculos matemáticos deben ejecutarse de manera determinista mediante código en Python (`Decimal`), prohibiendo estrictamente delegar operaciones aritméticas al modelo de lenguaje (LLM).

### RNF-02: Disponibilidad y Resiliencia (Uptime)
* **Especificación:** Disponibilidad del 100% de la funcionalidad principal de cálculo e interpretación incluso ante caídas de red, latencias extremas o errores HTTP 503/429 de proveedores externos de IA, asegurada mediante el mecanismo automático de failover y el analizador determinista local.

### RNF-03: Rendimiento y Latencia
* **Especificación:** El tiempo de respuesta percibido del pipeline debe mantenerse optimizado. El backend procesa las solicitudes en milisegundos, complementado en el frontend con estados de carga progresivos simulados (duración objetivo ~4.2 segundos) que eliminan la percepción de espera y brindan una experiencia fluida.

### RNF-04: Usabilidad e Interfaz de Usuario (UI/UX)
* **Especificación:** Diseño estético basado en **Dark FinTech Glassmorphism**, emulando consolas profesionales de IA (estilo terminal moderna / IDE). Debe incluir:
  * Chips de sugerencia rápida (*One-Click Prompts*).
  * Badges visuales del proveedor de IA activo.
  * Diseño completamente responsivo y adaptado a dispositivos móviles y de escritorio.

### RNF-05: Seguridad y Privacidad (Privacy by Design)
* **Especificación:** No se permite la persistencia innecesaria de datos sensibles de facturas o información financiera en bases de datos externas no cifradas. Las credenciales y claves de API (Gemini, OpenRouter, Groq) se gestionan exclusivamente de forma segura mediante variables de entorno (`.env`).

### RNF-06: Escalabilidad y Mantenibilidad (Country Adapter Pattern)
* **Especificación:** Arquitectura desacoplada que separa claramente el motor de reglas en Python, las tablas de parámetros normativos (UVT, tarifas) y el corpus vectorial Markdown (`normativa.md`). Esta estructura permite escalar el sistema a otros países de Latinoamérica en el futuro modificando únicamente los adaptadores y tablas de configuración regional.

---

## 4. Resumen del Stack Tecnológico

| Capa / Componente | Tecnologías y Librerías Principales |
| :--- | :--- |
| **Backend** | Python 3.13, FastAPI, Uvicorn, Pydantic, Módulo `decimal` (Python Standard Library). |
| **Modelos de IA & Voz** | Google Gemini 2.5 Flash / Flash-Lite (directo y vía OpenRouter), Groq Whisper (`whisper-large-v3-turbo`). |
| **Frontend** | HTML5, CSS3 Puro (Glassmorphism, CSS Grid, Flexbox), JavaScript nativo (ES6+, FormData, MediaRecorder API). |
| **Infraestructura & Configuración** | Variables de entorno (`python-dotenv`), manejo de CORS flexible, contenedores livianos compatibles con despliegue en la nube. |

---
*Documento generado formalmente para el proyecto Tributum — Arquitectura de Soluciones e Ingeniería de Software.*