# TRIBUTUM — Documento Maestro para el Pitch

> **“Facturar es fácil. Lo difícil es saber cuánto de esa plata es tuya.”**

**Versión:** 1.0 · Documento interno de equipo  
**Propósito:** que cualquier integrante —técnico o de negocio— entienda el producto, pueda defenderlo y diseñe el pitch deck sin depender de nadie más.  
**Regla de oro:** este documento no propone cambios de código. Describe lo que ya existe, lo que se puede demostrar y lo que falta.

**Cómo usar este documento:** la sección 0 es el discurso de ascensor; la 1 y la 2 son la narrativa y la defensa técnica; la 3 es el inventario de producto; la 4 es el guion del deck; la 5 son los anexos operativos para el día del pitch.

### Tabla de contenido

- [0. Resumen ejecutivo](#0-resumen-ejecutivo-el-pitch-en-60-segundos)
- [1. Contexto y el problema real](#1-contexto-y-el-problema-real)
- [2. La solución y el foso defensivo](#2-la-solución-y-el-foso-defensivo)
- [3. Listado completo de funcionalidades](#3-listado-completo-de-funcionalidades)
- [4. Estructura sugerida para el pitch](#4-estructura-sugerida-para-el-pitch-slide-by-slide)
- [5. Anexos para el equipo](#5-anexos-para-el-equipo)

---

## 0. Resumen ejecutivo: el pitch en 60 segundos

**Tributum es el copiloto fiscal de fricción cero para freelancers y desarrolladores colombianos.** El usuario habla, adjunta una factura electrónica, escanea un recibo o escribe una frase; Tributum entiende la intención, cita el artículo exacto del Estatuto Tributario y calcula en pesos colombianos con aritmética determinista.

**La frase que resume el producto:**

> **“La IA entiende y explica. El código decide y calcula.”**

**Los tres pilares:**

1. **Entiende como humano:** XML UBL 2.1 de la DIAN, notas de voz con Whisper, recibos escaneados (visión simulada en el demo) y texto libre.
2. **Cita como abogado:** RAG legal sobre el Estatuto Tributario colombiano; cada cifra puede explicarse con fórmula, artículo y fragmento normativo.
3. **Calcula como contador:** motor determinista en Python con `Decimal` y `ROUND_HALF_UP`; el LLM nunca hace la matemática.

**El foso:** no es un wrapper de IA. Es una arquitectura híbrida con **seis candados anti-alucinación**, un corpus legal curado, un motor de reglas y una capa de auditoría que ningún chat genérico tiene.

**Lo que se puede tocar en la demo:** una consulta de 8 millones con gasto de 2 millones devuelve retención de **$880.000**, ahorro de **$700.000** y neto de **$7.120.000**; el radar se enciende en rojo con un gasto de spa; el modo exportador deja la retención en **0** y el IVA exento; y el resumen para el contador se descarga en PDF con pre-llenado del Formulario 210 y calendario DIAN.

**Lo que NO es:** no es un chatbot, no es una app de declaración anual, no reemplaza al contador y no promete asesoría legal personalizada. Es la capa de traducción entre la factura y la decisión.

---

## 1. Contexto y el problema real

### 1.1 La escena que abre el pitch

> Son las 11:40 p.m. del 10 de agosto. Ana es desarrolladora freelance. Tiene 14 facturas del año, tres clientes en el exterior, un monitor que compró para trabajar y un contador que le cobra por cada consulta. Sabe que facturó, pero no sabe cuánto le van a retener, qué puede deducir, si el gasto del spa es defendible o cuándo vence su declaración. Abre un Excel, luego un chat de IA, luego la página de la DIAN. Cierra todo y decide esperar. Esa noche no duerme.

Ese es el problema real: **no es la falta de información; es la falta de traducción a una decisión concreta, en pesos y a tiempo.**

### 1.2 El freelancer colombiano: una economía personal que se volvió compleja

El trabajador independiente y el desarrollador de software en Colombia viven una realidad que los formularios tradicionales no capturan:

- **Ingresos fragmentados:** varios clientes, pagos nacionales y del exterior, proyectos por hitos, retenciones distintas según el concepto.
- **Dos tarifas que se confunden todo el tiempo:** **10 % por honorarios** (Art. 392 ET) y **11 % por servicios técnicos** (Art. 383 ET). “Desarrollo de software” cae en servicios técnicos; “consultoría profesional” puede caer en honorarios. Un error de clasificación cambia el neto.
- **Gastos con causalidad:** el monitor, el hosting, el computador o el internet pueden deducir renta (Art. 107 ET); el spa, el viaje o el entretenimiento personal no. La diferencia entre un gasto defendible y uno rechazado es jurídica, no intuitiva.
- **IVA y exportación:** quien factura al exterior puede aplicar IVA exento (Art. 481 ET lit. c) y no sufre retención colombiana, pero debe cumplir requisitos de RUT, contrato y certificación de uso exclusivo en el exterior.
- **Calendario y sanciones:** la DIAN asigna fechas por terminación del NIT; llegar tarde cuesta **5 % mensual** con tope del **100 %** y mínimo de **10 UVT** (Arts. 639 y 641 ET). La UVT aplicable al año gravable 2025 es **$49.799** (la de 2026 es $52.374).
- **Miedo y asimetría:** el freelancer no puede pagar un equipo fiscal; el contador cobra por hora; la DIAN habla en artículos. La ansiedad llena el vacío.

**La tesis emocional:** el usuario no quiere “declarar”; quiere saber **cuánto le queda**, **qué puede hacer** y **qué riesgo corre**. El pitch debe vender claridad, no formularios.

### 1.3 Por qué la generación actual (Tributi, Heru y similares) no cierra la brecha

Tributi, Heru y las plataformas de la categoría validaron el mercado: demostraron que el freelancer colombiano paga por ayuda fiscal. Pero su centro de gravedad sigue siendo **la declaración anual y el formulario**. No son “malos productos”; son la generación anterior de una categoría que sigue pensando en trámites, no en decisiones diarias.

> **Nota para el equipo:** esto es una caracterización de la categoría, no una auditoría de producto. Antes de comparar en público, validen las funciones específicas de cada competidor y eviten afirmaciones que no puedan sustentar.

| Dimensión | Software fiscal tradicional | Tributum |
|---|---|---|
| **Punto de entrada** | Formulario largo, campos obligatorios, vocabulario fiscal | Conversación, factura, voz o foto |
| **Momento de uso** | Una vez al año, en temporada de renta | Cada vez que facturas o compras |
| **Datos** | El usuario los transcribe a mano | Se extraen del XML, audio o recibo |
| **Explicación** | Caja negra o texto genérico | Fórmula + artículo + fragmento del ET |
| **Riesgo** | Se descubre cuando llega la sanción | Radar en tiempo real, antes de declarar |
| **Exportación** | Caso especial o manual | Modo dedicado con Art. 481 ET |
| **Confianza** | “Confía en nuestro cálculo” | Caja de Cristal: cada etapa visible |
| **Costo mental** | Alto: hay que saber qué preguntar | Bajo: el usuario cuenta su vida |

**La fricción estructural:** un formulario exige que el usuario ya sepa qué es deducible, qué tarifa aplica y qué documento necesita. Es decir, exige la respuesta antes de darla. Tributum invierte la carga: **el usuario habla en su idioma; el sistema traduce al idioma de la DIAN.**

### 1.4 Por qué ChatGPT, Claude y los LLM comerciales tampoco pueden tributar

Un LLM es un motor de probabilidad de texto, no un motor de reglas fiscales. Puede sonar experto y fallar en lo que más importa: **el número**.

| Falla | Qué ocurre en la práctica | Consecuencia para el usuario | Cómo lo resuelve Tributum |
|---|---|---|---|
| **Alucinación matemática** | Inventa una retención, mezcla 10 % y 11 %, redondea mal o cambia una base | El usuario declara mal y paga sanción | La matemática vive en Python con `Decimal`; el LLM solo extrae intención |
| **Amnesia anual** | Cada chat empieza de cero; no recuerda las 14 facturas del año | El usuario repite datos y pierde la visión consolidada | Motor determinista + lote/ZIP + contador anual; el contexto vive en los datos, no en el chat |
| **Desconocimiento local** | No conoce la UVT 2025, el calendario DIAN, la validación del NIT/CUFE ni el Art. 481 lit. c | Recomendaciones genéricas o de otro país | RAG curado sobre el Estatuto Tributario colombiano + reglas locales |
| **Sin trazabilidad** | No puede explicar de dónde salió una cifra | El contador no confía y el usuario no aprende | “¿Por qué este número?”: fórmula, artículo y fragmento RAG |
| **Sin validación documental** | No verifica NIT (módulo 11), CUFE (96 hex) ni coherencia base + IVA = total | Un comprobante inválido pasa como bueno | Auditoría estructural determinista |
| **Privacidad difusa** | La factura queda en el historial de un chat de terceros | Exposición de datos financieros | Sin base de datos; claves en entorno; diseño privacy-by-design |

**La frase para el jurado:**

> **“No es que la IA sea tonta. Es que le pedimos la tarea equivocada. La IA debe entender; el código debe calcular.”**

### 1.5 ¿Por qué ahora?

- La facturación electrónica UBL 2.1 ya es el estándar en Colombia: el dato existe, pero está encerrado en XML.
- Los modelos de lenguaje y de voz son suficientemente buenos y baratos para **entender** al usuario.
- El trabajo freelance y el software remoto crecieron; la carga fiscal personal creció con ellos.
- La IA generativa commoditizó el “chat”; lo escaso es **confianza fiscal verificable**.

---

## 2. La solución y el foso defensivo

### 2.1 Qué es Tributum, en una frase

**Tributum es un copiloto fiscal conversacional que convierte una factura, una voz o una frase en una decisión tributaria explicada y calculada en pesos colombianos, sin alucinaciones.**

### 2.2 La arquitectura híbrida: cuatro capas, una sola verdad

```
┌──────────────────────────────────────────────────────────────────┐
│  ENTRADA                                                          │
│  XML UBL 2.1 · XML genérico · audio (Whisper) · foto/recibo ·     │
│  texto libre · lote ZIP                                           │
└──────────────────────────────┬───────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────┐
│  1. CAPA SEMÁNTICA — “Entender”                                   │
│  Gemini → Groq LLM → OpenAI (opcional) → analizador local         │
│  Extrae: intención, concepto, montos declarados, deducibilidad    │
│  NO calcula impuestos. NO inventa cifras.                         │
└──────────────────────────────┬───────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────┐
│  2. CAPA LEGAL — “Citar”                                          │
│  RAG TF-IDF sobre normativa.md (Estatuto Tributario colombiano)   │
│  Devuelve: artículo, título, fragmento y puntaje de similitud     │
│  Sin base vectorial externa. Rápido, auditable y offline.         │
└──────────────────────────────┬───────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────┐
│  3. CAPA DETERMINISTA — “Calcular”                                │
│  Python + Decimal + ROUND_HALF_UP                                 │
│  Retención (10 % / 11 % / 0 %), IVA, deducción, ahorro, neto      │
│  Reglas del ET codificadas. Cero probabilidad.                    │
└──────────────────────────────┬───────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────┐
│  4. CAPA DE AUDITORÍA — “Defender”                                │
│  NIT módulo 11 · CUFE 96 hex · base + IVA = total · radar         │
│  Alertas por severidad · puntaje 0–100 · Caja de Cristal · PDF    │
└──────────────────────────────────────────────────────────────────┘
```

### 2.3 División del trabajo: quién hace qué y por qué

| Capa | Tecnología | Qué hace | Qué **no** hace | Garantía |
|---|---|---|---|---|
| **Semántica** | Gemini (`gemini-flash-latest`), Groq (`openai/gpt-oss-120b`), OpenAI opcional, analizador local | Escucha, lee, clasifica intención y concepto | No calcula ni decide la cifra final | Si falla, hay siguiente proveedor |
| **Voz** | Groq Whisper (`whisper-large-v3-turbo`) | Transcribe español latinoamericano | No interpreta impuestos | Formatos de audio validados |
| **Legal** | RAG léxico TF-IDF sobre `normativa.md` | Encuentra el artículo y el fragmento exacto | No genera derecho nuevo | Cita trazable con fuente y puntaje |
| **Cálculo** | `tax_engine.py` con `Decimal` | Retención, IVA, ahorro, neto, régimen | No usa el LLM para aritmética | Determinista y reproducible |
| **Riesgo** | `riesgo_fiscal.py` | Clasifica gasto personal/entretenimiento | No depende del LLM | Palabras completas y contexto |
| **Auditoría** | `validaciones.py`, `main.py` | NIT, CUFE, coherencia, alertas | No sustituye a la DIAN | Trazable y explicable |

### 2.4 Los seis candados anti-alucinación

Este es el corazón del foso. Cualquiera puede llamar a Gemini; casi nadie diseña un sistema donde el LLM **no pueda** contaminar el número.

1. **Extracción determinista de montos (`montos.py`).** Antes de que la IA opine, el sistema lista todas las cifras que el usuario dijo: “8 millones”, “2.000.000”, “2M”. La IA solo puede **señalar** una de esas cifras; si propone una que no está en la lista, se descarta y se emite la alerta `MONTO_IA_DESCARTADO`.
2. **La IA no hace aritmética.** El prompt y el contrato de datos separan intención de cálculo. El motor recibe la base y el gasto; nunca recibe una “respuesta calculada” del modelo.
3. **Barrera matemática (`_revisar_matematica`).** Si el modelo intenta colar una operación o un resultado, se intercepta y se marca como advertencia.
4. **Deducibilidad con doble llave.** `es_deducible` exige **dos** condiciones: el análisis semántico **y** la verificación estructural del comprobante (`comprobante_sustenta_gasto`). Si una falla, no hay ahorro.
5. **Riesgo determinista.** El radar no le pregunta al LLM si un spa es deducible: lo clasifica con reglas, palabras completas y contexto de cliente. Un gasto personal fuerza ahorro cero y alertas altas.
6. **Trazabilidad por cifra.** Cada número puede abrir “¿Por qué este número?” con fórmula, artículos y fragmento RAG. Si no se puede explicar, no se muestra como verdad.

**Frase para el pitch:**

> **“El LLM puede equivocarse en la redacción. No puede equivocarse en el número, porque el número no pasa por el LLM.”**

### 2.5 Resiliencia: el sistema no se cae cuando la IA se cae

La cadena de failover es una funcionalidad de producto, no un detalle técnico:

1. **Gemini** (principal, semántica).
2. **Groq LLM** (respaldo ante 5xx, timeout o cuota agotada).
3. **OpenAI** (solo si hay clave configurada).
4. **Analizador determinista local** (sin red).

Con `IA_ESTRICTA=false` (por defecto), cualquier fallo degrada con elegancia. Con `IA_ESTRICTA=true`, el sistema devuelve error 502 en lugar de una respuesta degradada. Para la demo, **la matemática y el XML funcionan incluso sin internet**; solo la semántica y la voz dependen de la nube.

**Por qué importa en el pitch:** los jurados han visto demos que se caen. Tributum convierte la caída en una historia de ingeniería: “Si Gemini falla, Groq responde; si todo falla, el motor local sigue calculando”.

### 2.6 ¿Por qué esto es un foso y no una feature?

- **El modelo es commodity; la capa de decisión no.** Mañana Gemini puede ser reemplazado por otro modelo. El corpus legal, las reglas, la validación y la confianza se quedan.
- **El costo marginal del cálculo es casi cero.** La IA solo se usa para entender; el cálculo y el RAG son deterministas, rápidos y baratos. Eso permite freemium y escalabilidad.
- **La auditabilidad es pegajosa.** Un contador que recibe un PDF con fórmulas, artículos y alertas no vuelve a un chat que solo da párrafos.
- **El “country adapter” es una palanca.** Motor, tablas de UVT/tarifas y corpus están separados. Cambiar de país es cambiar el adaptador, no reescribir el producto.
- **La confianza se gana una vez.** Un competidor puede copiar la UI en una semana; no puede copiar el historial de decisiones correctas, la suite de regresión y la relación con contadores.

### 2.7 Lo que aún no es (y por qué decirlo también vende)

La honestidad es parte del pitch. Un jurado confía más en un equipo que sabe lo que le falta:

- **El escáner de recibos es una visión simulada en el cliente.** Elige un recibo del catálogo, reconstruye un UBL 2.1 y lo envía como gasto. Es perfecto para demostrar el flujo; **no es OCR real**. Roadmap: visión real con Gemini Vision + OCR.
- **La TRM es una referencia fija del demo** (4.050 COP/USD en el frontend). No es una API de divisas; se actualiza a mano el día del pitch.
- **El calendario cargado es 2026** (UVT 2025 = $49.799). La arquitectura permite añadir años, pero el dato debe actualizarse.
- **No hay persistencia de facturas.** Es una decisión de privacidad; el histórico vive en el navegador (ahorro) y en la sesión. Producción requiere consentimiento, cifrado, autenticación, rate limiting, CORS restringido y cumplimiento de la Ley 1581.
- **No sustituye al contador.** Pre-llena, explica y alerta; la firma y la responsabilidad siguen siendo humanas.

---

## 3. Listado completo de funcionalidades

### 3.1 Mapa de módulos

| Módulo | Estado | Qué demuestra |
|---|---|---|
| Ingesta XML UBL 2.1 / genérico | Real | Robustez documental |
| Parser tolerante | Real | Repara XML roto sin perder el dato |
| Nota de voz con Whisper | Real (con `GROQ_API_KEY`) | Cero fricción |
| Escáner de recibos | Simulado en cliente | Visión de producto |
| Texto libre con cifras | Real | Conversación natural |
| RAG legal | Real | Cita exacta del ET |
| Motor determinista | Real | Cero alucinación matemática |
| Radar de auditoría | Real | Riesgo Art. 647 ET |
| Modo exportador | Real | Art. 481 ET + TRM |
| Simulador “¿Y si…?” | Real | Palanca de decisión |
| Calendario DIAN por NIT | Real (2026) | Próximo vencimiento y sanción |
| Lote / tablero anual | Real | Visión consolidada |
| PDF para contador | Real, sin librerías | Formulario 210 + calendario |
| Caja de Cristal | Real (SSE) + simulación | Transparencia |
| Failover de IA | Real | Resiliencia |
| Ahorro acumulado | Real (localStorage) | Hábito y recompensa |

### 3.2 Input multimodal: cuatro formas de empezar

**a) XML UBL 2.1 de la DIAN y XML genérico.**  
El sistema detecta el formato, extrae emisor, receptor, base gravable, IVA, total, NIT y CUFE. El parser tolerante repara etiquetas desbalanceadas, mayúsculas, entidades y prefijos ausentes. Si el XML es irrecuperable, devuelve un error claro, no un resultado inventado.

**b) Nota de voz.**  
El usuario graba desde el navegador (`MediaRecorder`) o sube `.mp3`, `.wav`, `.m4a`, `.ogg`, `.webm`, etc. Groq Whisper transcribe en español; si hay un mensaje escrito, la transcripción se concatena. Límite: 25 MB. La extensión del archivo importa porque Whisper infiere el formato.

**c) Recibo escaneado (visión simulada).**  
El usuario elige una foto `.jpg`/`.png`. El frontend selecciona un recibo del catálogo, muestra etapas de “OCR”, reconstruye una factura UBL 2.1 y la envía con `rol=gasto`. Así el motor determinista hace la matemática real. **En el pitch: “prototipo de visión”; no “OCR real”.**

**d) Texto libre.**  
“Facturé 8 millones por desarrollo y compré equipos por 2 millones”. `montos.py` extrae las cifras; la IA clasifica la intención; el motor calcula. Si el usuario declara un gasto sin factura, se marca `GASTO_DECLARADO_NO_VERIFICADO` y se explica el Art. 771-2 ET.

**e) Lote / ZIP.**  
Varios XML o un ZIP construyen un tablero anual: total base, IVA, retenciones, ahorros, neto, distribución de riesgo y detalle por factura. Límite backend: 10 MB de subida, 20 MB descomprimidos, 50 comprobantes.

### 3.3 La Caja de Cristal: transparencia radical

La Caja de Cristal es el panel que muestra el pipeline en vivo:

- **Etapas:** parseo → transcripción → interpretación → clasificación → RAG → motor → cálculo (según el tipo de entrada).
- **Tags:** `UBL`, `STT`, `NLP`, `OCR`, `LLM`, `RAG`, `TAX`, `OK`, `ERR`, `NET`.
- **Trazas reales por SSE:** `GET /api/trazas/{trace_id}` con replay de lo ya emitido, heartbeats cada 15 s y cierre con `event: fin`.
- **Fallback visual:** si el backend no anuncia trazas, el frontend simula el pipeline con latencia controlada (~5 s, configurable) para que la demo sea legible.

**Por qué vende:** convierte la “caja negra de la IA” en un proceso auditable. El jurado ve dónde se parsea, dónde se cita la ley y dónde se calcula. No hay magia; hay ingeniería.

### 3.4 Radar de Auditoría DIAN: el semáforo que evita sanciones

El radar clasifica el riesgo fiscal con reglas deterministas, no con el LLM:

- **Categorías:** spa/bienestar, turismo/viajes, entretenimiento, recreación/deporte, bienes personales y alimentación personal.
- **Detección conservadora:** palabras completas y contexto de cliente. `spa` no coincide con `espacio`; `ocio` no coincide con `negocio`; `bar` no coincide con `barato`.
- **Niveles:** verde (bajo), ámbar (precaución), rojo (alto).
- **En rojo:** fuerza `es_deducible=false`, ahorro cero, retira referencias de retención y agrega alertas de severidad alta (`GASTO_SIN_CAUSALIDAD`, `SANCION_INEXACTITUD`).
- **Base legal:** Arts. 107, 647, 648, 485, 771-2 y 684 ET.
- **Puntaje:** 0–100; penalización por alerta alta (25), media (12), baja (5). Estado: válido (≥90), con observaciones (≥60), inválido (<60).

**El momento “wow” de la demo:** cargar `factura_spa.xml`, ver el radar rojo y escuchar: “La IA no decidió que el spa no es deducible; lo decidió el Art. 107 ET”.

### 3.5 Modo Exportador / Desarrollador: el freelancer que factura al mundo

Un switch activa el régimen de exportación de servicios:

- **IVA exento (0 %)** por Art. 481 ET lit. c, que menciona expresamente los servicios de desarrollo de software.
- **Retención 0 %**, porque el pagador del exterior no es agente retenedor colombiano.
- **Costo neto = base gravable** (sin retención).
- **Requisitos:** inscripción en el RUT como exportador de servicios, contrato u orden de compra y certificación de uso exclusivo en el exterior (DUR 1080, art. 2.10.2.6.12).
- **Cálculo multidivisa:** el motor acepta un código ISO de moneda (COP por defecto); fuera de COP conserva dos decimales y en COP liquida en pesos enteros.
- **TRM de referencia** y equivalencia en USD para el discurso comercial.
- **Badge visual** para que el usuario sepa que está en un régimen distinto.

**Por qué importa:** el desarrollador colombiano que cobra en dólares es un segmento con dolor y capacidad de pago. El modo exportador convierte un caso “raro” en una propuesta de valor central.

### 3.6 Chips de consulta rápida y resumen para el contador

**Chips one-click (`#sugerencias-inicio`):**

1. **Texto:** “Facturé $8M y compré equipos por $2M” (cifras en palabras para que `montos.py` las extraiga sin ambigüedad).
2. **XML:** descarga `/static/ejemplo_factura_ubl.xml` y lo adjunta como archivo real.
3. **Audio:** intenta `/static/nota_de_voz_demo.mp3`; si no existe, usa una transcripción de demo y fuerza las etapas de Whisper para que la Caja de Cristal muestre el pipeline.

El listener es delegado y reutiliza **todo** el pipeline (`requestSubmit`), así el rol, la exportación, la Caja de Cristal y el render siguen siendo una sola fuente de verdad.

**Resumen fiscal exportable:**

- Botón **“📄 Copiar Resumen para Contador”**: informe plano autocontenido con fecha, origen, proveedor de IA, datos del comprobante, cifras en COP, retención y tarifa, gasto, ahorro, neto, artículos, RAG, alertas, radar y puntaje.
- **PDF para contador:** generador propio (PDF 1.4, Helvetica/WinAnsi, sin librerías externas), con portada, KPIs, cifras y fórmulas, sustento legal, radar, alertas, **pre-llenado del Formulario 210** y calendario. Funciona sin conexión.
- **PDF de lote:** informe consolidado del tablero anual.

**Por qué vende:** el contador es el aliado, no el enemigo. Tributum le entrega un informe listo; el usuario gana credibilidad y el contador gana tiempo.

### 3.7 Simulador “¿Y si…?”

Dos sliders (ingreso y gasto) y tres salidas en vivo: **retención**, **ahorro por deducción** y **neto**. El cálculo se valida contra `POST /api/simular`, que usa el mismo motor determinista y los mismos redondeos. Si el backend no está disponible, el frontend muestra una estimación local marcada como tal.

**Por qué vende:** convierte el miedo en juego. El usuario puede ver, en segundos, qué pasa si deduce el monitor o si sube el ingreso. Es la palanca de decisión que un formulario nunca da.

### 3.8 Calendario DIAN personalizado

- **Entrada:** NIT o cédula y, opcionalmente, el valor a cargo.
- **Renta de personas naturales:** tabla oficial 2026 de 50 fechas, asignadas por los **dos últimos dígitos** del NIT.
- **Retención e IVA:** por el **último dígito**, con días hábiles y festivos de Colombia.
- **Sanción estimada:** 5 % mensual, tope 100 %, mínimo 10 UVT (Arts. 639/641 ET).
- **API:** `GET/POST /api/calendario?nit=…&anio=2026`.
- **UX:** estados “al día”, “por vencer”, “vencida”, con la sanción en pesos.

**Por qué vende:** el usuario no solo calcula; sabe **cuándo** actuar. La fecha es el gatillo emocional.

### 3.9 Tablero anual / lote

Sube varios XML o un ZIP y obtiene:

- Total de archivos, base, IVA, retenciones, ahorros y neto.
- Distribución de riesgo (verde/ámbar/rojo).
- Códigos de alerta únicos.
- Tabla por factura con emisor, base, retención, ahorro y riesgo.
- PDF consolidado y calendario.

**Por qué vende:** convierte 14 facturas dispersas en una visión de año. Es el puente entre “copiloto” y “plataforma”.

### 3.10 Ahorro acumulado

Una franja muestra cuánto ha ahorrado el usuario en el año (`localStorage`, por año). Cada análisis con ahorro positivo registra una huella para no duplicar. Es un mecanismo de hábito y recompensa emocional: “Tributum te ha ahorrado COP X este año”.

**Cuidado en el pitch:** es una estimación del ahorro fiscal por deducción, no dinero en la cuenta. Decirlo con precisión.

### 3.11 Failover de IA y badges de proveedor

- Cadena Gemini → Groq → OpenAI → local.
- La respuesta expone `origen` (`llm`/`fallback`), `proveedor` (`gemini`/`groq`/`openai`/`local`) y `modelo`.
- El frontend muestra un badge con color: 🟢 Gemini, ⚡ Groq, 🟣 OpenAI, ⚙️ Motor Determinista Local.
- Si Gemini agota su cuota gratuita (20 req/día por modelo), la demo sigue.

**Por qué vende:** demuestra madurez de producción y transparencia. No ocultamos quién respondió.

### 3.12 Interfaz visual: Cyber-FinTech + Glassmorphism

- **Paleta:** teal primario (`#3FA68B`), ámbar (`#E9B44C`), fondo verde profundo, texto claro.
- **Vidrio:** gradientes, `backdrop-filter: blur`, bordes translúcidos, sombras.
- **Tipografía:** Outfit (display), Inter (texto), JetBrains Mono (cifras y código).
- **Componentes:** burbujas, bloques A/B/C, radar, Caja de Cristal, panel de telemetría lateral, gráfico de cascada “Del ingreso a tu bolsillo”, chips, dropzone, simulador, calendario.
- **Responsive:** una columna sin panel; dos columnas (`1fr 280px`, máx. 1150 px) cuando el panel de telemetría está visible; una columna (`1fr`, máx. 850 px) cuando se oculta.
- **Movimiento:** animaciones de barras, radar, progreso, destellos; respeta `prefers-reduced-motion`.

**Por qué vende:** la primera impresión es “esto es un producto, no un script”. La estética fintech reduce la ansiedad fiscal y hace que la demo se sienta premium.

### 3.13 Contrato técnico visible (para el jurado técnico)

| Endpoint | Función | Valor en el pitch |
|---|---|---|
| `POST /api/consultar_agente` | Análisis principal (XML, audio, texto) | El corazón del producto |
| `GET /api/trazas/{trace_id}` | Traza SSE en vivo | Caja de Cristal real |
| `POST /api/simular` | Simulador determinista, sin LLM/RAG | Milisegundos, cero alucinación |
| `POST /api/consultar_lote` | Varios XML/ZIP, agregado anual | Escala y tablero |
| `GET/POST /api/calendario` | Fechas DIAN por NIT y sanción | Acción, no solo cálculo |
| `GET /api/salud` | Health check | Transparencia operativa |
| `GET /` + `/static/*` | Frontend estático | Cero dependencia de build |

**Datos duros del build (seguros para citar):**

- 1 motor determinista; 2 tasas locales (10 % honorarios, 11 % servicios técnicos) + 0 % para exportación y compras.
- 11 bloques normativos indexados (Arts. 107, 108, 241, 383, 392, 481, 484/485, 616-1, 647, 648, 771-2).
- 6 categorías de riesgo fiscal.
- 4 eslabones posibles en la cadena de IA (Gemini, Groq, OpenAI opcional, local); por defecto operan Gemini, Groq y el analizador local, y OpenAI se suma solo si hay clave.
- 4 formas de entrada + lote ZIP.
- 0 base de datos: privacidad por diseño.
- 50 comprobantes por lote; 2 MB por XML; 25 MB por audio; 8 MB por imagen.
- UVT 2025: **$49.799**; puntaje 0–100.

### 3.14 Mapa “el jurado puede tocar”

| Acción del jurado | Función que se enciende | Frase de cierre |
|---|---|---|
| Escribir “facturé 8M y compré equipos por 2M” | Texto libre + montos + motor | “Sin formularios” |
| Adjuntar `factura_ubl_dian.xml` | Parser UBL + NIT/CUFE + motor | “La factura habla sola” |
| Grabar una nota de voz | Whisper + intención | “Habla, no llenes campos” |
| Escanear `monitor.jpg` | Visión simulada + UBL reconstruido | “La foto se vuelve deducción” |
| Cargar `factura_spa.xml` | Radar + Arts. 107/647/648 | “El riesgo se ve antes de declarar” |
| Activar exportador | Art. 481 + TRM | “Cobra en dólares sin fricción” |
| Mover sliders | Simulador determinista | “¿Y si…? en segundos” |
| Descargar PDF | Informe contador + Formulario 210 | “Tu contador lo entiende” |
| Subir ZIP | Tablero anual | “14 facturas, una visión” |

---

## 4. Estructura sugerida para el pitch (slide by slide)

### 4.1 Principios de diseño del deck

- **Una idea por diapositiva.** Si hay dos ideas, hay dos diapositivas.
- **Mostrar, no contar.** La demo vale más que tres bullets.
- **Seis diapositivas + portada.** 5 minutos de narrativa + 2–3 minutos de demo + cierre.
- **Cada slide responde una pregunta del jurado:** ¿duele? ¿funciona? ¿por qué ustedes? ¿es real? ¿es grande? ¿qué necesitan?
- **Números verificables.** No inventar TAM/SAM/SOM ni usuarios. Si no hay dato, decir “hipótesis a validar” y explicar el experimento.

### 4.2 Diapositiva 0 — Portada (15 s)

**Título:** Tributum  
**Subtítulo:** “De la factura a tu bolsillo, sin alucinaciones.”  
**Elementos:** logo/ícono, nombre del equipo, una línea de stack (Colombia · COP · DIAN UBL 2.1).

**Decir:**

> “Facturar es fácil. Lo difícil es saber cuánto de esa plata es tuya. Nosotros construimos el copiloto que lo responde en segundos.”

**Visual:** fondo verde profundo con vidrio, la frase grande, el gráfico de cascada asomando.

### 4.3 Diapositiva 1 — El problema (60–75 s)

**Titular:** “El freelancer no tiene un problema de impuestos. Tiene un problema de traducción.”

**Tres dolores:**

1. **No sabe cuánto le queda:** 10 % vs 11 %, IVA, retenciones, gastos.
2. **No sabe qué puede deducir:** el monitor sí, el spa no; el Art. 107 no perdona.
3. **No sabe cuándo ni cómo defenderse:** calendario, sanciones, contador costoso.

**Contraste visual:** a la izquierda, un formulario largo y gris; a la derecha, una conversación de tres líneas con una cifra clara.

**Decir:**

> “Ana factura 8 millones, compra un monitor de 2 y quiere saber cuánto le queda. Hoy necesita un Excel, un contador y un curso de Estatuto Tributario. Tributum le responde en una frase.”

**Cierre del slide:**

> “La información existe. Lo que no existe es la traducción a una decisión.”

**Nota:** si se usan cifras de mercado, validarlas con DIAN/DANE/Fedesarrollo antes del pitch. No inventar “X millones de freelancers”.

### 4.4 Diapositiva 2 — La solución (75–90 s)

**Titular:** “Habla, adjunta o escanea. Tributum entiende, cita y calcula.”

**Visual central:** el diagrama de cuatro capas (Entrada → Semántica → RAG → Motor → Auditoría), con una flecha que dice “la IA nunca toca el número”.

**Tres bullets:**

- **Entiende:** XML UBL 2.1, voz, recibo, texto.
- **Cita:** artículo exacto del Estatuto Tributario.
- **Calcula:** Python + `Decimal`, en COP, con redondeo DIAN.

**Decir:**

> “No le pedimos a la IA que sea contadora. Le pedimos que escuche. El artículo lo busca el RAG. La matemática la hace el motor determinista. Así el usuario obtiene una respuesta que puede defender.”

**Cierre:**

> “Cero formularios. Cero alucinaciones. Una decisión.”

### 4.5 Diapositiva 3 — El foso defensivo técnico (75–90 s)

**Titular:** “Cualquiera puede llamar a Gemini. Casi nadie puede confiar en su número.”

**Visual:** los seis candados en forma de escudo o cadena; al lado, el failover Gemini → Groq → local.

**Los seis candados (resumir 3 en pantalla, contar 6):**

1. Montos extraídos por código, no por IA.
2. La IA solo señala; no calcula.
3. Barrera matemática.
4. Deducibilidad con doble llave.
5. Riesgo determinista (Art. 107/647/648).
6. Explicación por cifra: fórmula + artículo + RAG.

**Decir:**

> “Nuestro foso no es el modelo: es la arquitectura que lo obliga a comportarse. Si Gemini falla, Groq responde; si todo falla, el motor local sigue calculando. La IA es reemplazable; la capa fiscal no.”

**Prueba de credibilidad:** mencionar la suite de regresión (parser tolerante, riesgo fiscal, trazas SSE, simulador, explicaciones, calendario y lote) y que el cálculo usa `Decimal` con `ROUND_HALF_UP`.

### 4.6 Diapositiva 4 — Demo en vivo (2–3 min)

**Titular:** “Del miedo a la claridad en 90 segundos.”

**Guion recomendado (elegir 4 momentos, no 8):**

| Tiempo | Acción | Qué decir | Qué debe ver el jurado |
|---|---|---|---|
| 0:00–0:15 | Abrir app en modo IA, saludar | “Este es el copiloto.” | UI glass, estado del motor |
| 0:15–0:45 | Chip de texto “8M / 2M” | “Sin escribir nada.” | Caja de Cristal + retención $880k, ahorro $700k, neto $7.12M |
| 0:45–1:15 | Abrir “¿Por qué este número?” en retención | “La IA no lo calculó; el motor sí.” | Fórmula + Art. 383 + RAG |
| 1:15–1:45 | Cargar `factura_spa.xml` | “El radar no perdona.” | Rojo, Art. 107/647/648, ahorro 0 |
| 1:45–2:15 | Activar exportador | “Cobra en dólares sin retención.” | IVA exento, retención 0, TRM |
| 2:15–2:40 | Descargar PDF | “Tu contador lo entiende.” | Formulario 210 + calendario |

**Regla de oro de la demo:** no mostrar todo. Un momento “wow” bien contado vale más que cinco features a medias.

**Frase de transición:**

> “Esto no es una maqueta: el XML se parsea, el artículo se busca y el número se calcula con el mismo motor que usaría un contador.”

### 4.7 Diapositiva 5 — Escalabilidad LatAm y modelo (60–75 s)

**Titular:** “Un motor fiscal, muchos países.”

**Visual:** mapa de LatAm con tres capas: `normativa.md` local, tabla de UVT/tarifas, calendario; el motor y la UX se comparten.

**Explicar el “country adapter”:**

- El motor de cálculo y la UX son agnósticos.
- Cada país aporta su corpus legal, sus tasas, su UVT y su calendario.
- Colombia primero; México, Chile y Perú como siguientes mercados naturales para freelancers de tecnología.
- Socios locales (contadores, fintechs, plataformas de facturación) para validar la norma.

**Modelo de negocio (hipótesis a validar, no promesa):**

- **Freemium:** cálculos básicos gratis; hábito y adquisición.
- **Pro:** suscripción mensual para deducciones ilimitadas, PDF, calendario y alertas.
- **B2B:** licencias para contadores (multi-cliente), plataformas de facturación y fintechs.
- **API / white-label:** el motor fiscal dentro de otras apps.
- **Costo marginal bajo:** la IA solo entiende; el cálculo y el RAG son deterministas.

**Decir:**

> “No estamos construyendo un chatbot colombiano. Estamos construyendo la capa de decisión fiscal para el trabajador independiente de LatAm. Colombia es el laboratorio; el motor es el activo.”

**Si preguntan por mercado:** no inventar cifras; decir qué dato falta y cómo se validaría (DIAN, DANE, encuestas a comunidades freelance, pilots con contadores).

### 4.8 Diapositiva 6 — Cierre y ask (30–45 s)

**Titular:** “La IA entiende. El código decide. Tú duermes.”

**Tres líneas:**

- **Visión:** que ningún freelancer vuelva a declarar a ciegas.
- **Tracción técnica:** producto funcional, demo en vivo, suite de regresión, arquitectura resiliente.
- **Ask:** pilotos con freelancers y contadores; alianzas con plataformas de facturación; retroalimentación del jurado; siguientes pasos.

**Decir:**

> “No venimos a pedir permiso para usar IA. Venimos a demostrar que se puede usar IA sin renunciar a la exactitud. Tributum ya calcula, ya cita y ya se defiende. Ayúdennos a llevarlo a cada freelancer de Colombia.”

**Visual:** la frase final sobre el gráfico de cascada; QR al demo o al repo.

### 4.9 Guion de tiempos (según el formato)

| Slide | Tema | Versión completa | Versión express (5–6 min) | Objetivo |
|---|---|---|---|---|
| 0 | Portada | 0:15 | 0:10 | Enganchar |
| 1 | Problema | 1:15 | 0:50 | Doler |
| 2 | Solución | 1:30 | 1:00 | Entender |
| 3 | Foso | 1:30 | 1:00 | Confiar |
| 4 | Demo | 2:30 | 1:45 | Creer |
| 5 | Escalabilidad | 1:15 | 0:45 | Soñar |
| 6 | Cierre | 0:45 | 0:30 | Actuar |

**Versión completa:** ~9 minutos con demo. **Versión express:** ~6 minutos, recortando la demo a 1:45 y fusionando solución + foso en una sola diapositiva si el formato es de 5 minutos.

---

## 5. Anexos para el equipo

### 5.1 Runbook de demo (para el día del pitch)

**Antes de entrar:**

1. Probar `./iniciar.sh ia` y verificar `GET /api/salud` (`trazas: true`, `simulador: true`).
2. Tener a mano `./iniciar.sh local` como plan B si la red o las APIs fallan.
3. Verificar `GEMINI_API_KEY` y `GROQ_API_KEY`; recordar que Gemini free tier tiene ~20 req/día por modelo. **No quemar la cuota antes de la demo.**
4. Cargar la página una vez y dejar los ejemplos listos: `factura_ubl_dian.xml`, `factura_spa.xml`, `monitor.jpg` (si existe), ZIP de lote.
5. Probar el PDF y el copiado del resumen.
6. Subir el zoom del navegador a 110–125 % para que el jurado lea las cifras.
7. Tener un video pregrabado de 60 s como último recurso.

**Plan B por fallo:**

| Fallo | Plan B | Frase |
|---|---|---|
| Gemini sin cuota | Failover a Groq/local; seguir | “Justamente para esto construimos el failover.” |
| Sin internet | `./iniciar.sh local`; usar XML/texto | “El motor determinista no necesita la nube.” |
| Whisper falla | Usar chip de texto | “La voz es una entrada; no es el producto.” |
| Escáner falla | Usar XML de gasto | “La visión es el roadmap; el motor ya funciona.” |
| PDF falla | Mostrar resumen copiado | “El informe también existe en texto.” |

**No hacer en la demo:**

- No decir “OCR real” si se usa el escáner simulado.
- No decir “la IA calcula”.
- No prometer asesoría legal personalizada.
- No mostrar claves, `.env` ni consola.
- No matar procesos con `pkill`; usar el lanzador.

### 5.2 Preguntas del jurado y respuestas sugeridas

**1. “¿No es solo un wrapper de ChatGPT?”**  
No. El LLM solo extrae intención. El cálculo vive en Python con `Decimal`, el RAG busca el artículo y la auditoría valida NIT/CUFE. El modelo es reemplazable; la capa fiscal no.

**2. “¿Cómo garantizan que no alucine?”**  
Con seis candados: montos extraídos por código, la IA solo señala, barrera matemática, deducibilidad con doble llave, riesgo determinista y explicación por cifra. La IA no toca el número final.

**3. “¿Qué pasa si Gemini se cae?”**  
Failover a Groq, luego OpenAI si hay clave y, por último, analizador local. La matemática y el XML siguen funcionando sin red.

**4. “¿Reemplazan al contador?”**  
No. Lo potenciamos: le entregamos un PDF con fórmulas, artículos, alertas, Formulario 210 y calendario. La firma y la responsabilidad siguen siendo humanas.

**5. “¿Cómo ganan dinero?”**  
Freemium + suscripción Pro + licencias B2B para contadores y plataformas + API/white-label. El costo marginal es bajo porque el cálculo es determinista y la IA solo entiende.

**6. “¿Por qué no lo hace la DIAN?”**  
La DIAN administra el cumplimiento; no es un copiloto de decisión personal. La oportunidad está en la traducción y en la experiencia, no en reemplazar al regulador.

**7. “¿Qué tan exacto es el cálculo?”**  
Usa `Decimal` y `ROUND_HALF_UP`; las tasas y artículos están codificados y probados. No es una estimación probabilística. Aun así, no sustituye la revisión de un contador.

**8. “¿Cómo escalan a otros países?”**  
“Country adapter”: el motor y la UX se comparten; cada país aporta corpus legal, UVT, tasas y calendario. Colombia es el laboratorio.

**9. “¿Qué falta?”**  
Visión real (OCR), persistencia opt-in con cifrado, más años/UVT, integraciones con facturación y bancos, y validación con contadores. El escáner actual es una simulación de producto.

**10. “¿Por qué ustedes?”**  
Porque construimos el producto completo, no un mockup: parser tolerante, motor determinista, RAG, radar, SSE, PDF, failover y suite de regresión. Y porque entendemos que la confianza fiscal no se improvisa.

### 5.3 Glosario mínimo para todo el equipo

| Término | Qué es | Por qué importa en el pitch |
|---|---|---|
| **UBL 2.1** | Estándar XML de factura electrónica de la DIAN | Es el dato de entrada real |
| **CUFE** | Código Único de Factura Electrónica (96 hex) | Prueba de validez del comprobante |
| **NIT** | Identificación tributaria; dígito de verificación módulo 11 | Validación estructural |
| **UVT** | Unidad de Valor Tributario; 2025 = $49.799 | Base de sanciones y umbrales |
| **Retención en la fuente** | Anticipo del impuesto que un agente descuenta | 10 % honorarios / 11 % servicios técnicos |
| **Art. 107 ET** | Criterio de deducibilidad y causalidad | El spa no pasa; el monitor sí |
| **Art. 481 ET lit. c** | IVA exento en exportación de servicios | El modo exportador |
| **Art. 647 ET** | Sanción por no enviar información / riesgo de auditoría | El radar |
| **RAG** | Recuperación de fragmentos legales antes de responder | Cita exacta, no memoria del modelo |
| **Determinista** | Misma entrada → misma salida, sin probabilidad | Cero alucinación matemática |
| **Failover** | Cadena de respaldo entre proveedores | Resiliencia en demo |
| **Glassmorphism** | Estética de vidrio translúcido | Primera impresión premium |

### 5.4 Mensajes que NO se deben decir

- ❌ “La IA calcula los impuestos.” → ✅ “La IA entiende; el motor calcula.”
- ❌ “Hacemos OCR real.” → ✅ “El escáner es una visión simulada para el demo; el OCR real está en roadmap.”
- ❌ “Reemplazamos a tu contador.” → ✅ “Le damos a tu contador un informe listo.”
- ❌ “Cero errores.” → ✅ “Cero aritmética probabilística; validación determinista y revisión humana.”
- ❌ “Somos como ChatGPT.” → ✅ “Somos la capa fiscal que ChatGPT no tiene.”
- ❌ “Esto es asesoría legal.” → ✅ “Es una herramienta de apoyo; no sustituye la firma del contador.”

### 5.5 Checklist pre-pitch

- [ ] El deck tiene una sola idea por slide.
- [ ] La demo dura menos de 3 minutos y tiene plan B.
- [ ] Las cifras del slide coinciden con el producto (8M → 880k → 700k → 7.12M).
- [ ] El escáner se presenta como simulación.
- [ ] La TRM se declara como referencia.
- [ ] El calendario se declara como 2026.
- [ ] No hay claves ni datos sensibles en pantalla.
- [ ] El equipo sabe responder las 10 preguntas del anexo.
- [ ] Hay un video de respaldo.
- [ ] Alguien cronometra y alguien maneja la demo.

### 5.6 Fuentes internas consolidadas

- `AGENTS.md` — arquitectura, endpoints, convenciones, gotchas.
- `docs/SRS_TRIBUTUN.md` — requisitos funcionales y no funcionales.
- `backend/tax_engine.py` — tasas, reglas, `Decimal`, referencias legales.
- `backend/rag_legal.py` y `backend/normativa.md` — corpus y búsqueda.
- `backend/riesgo_fiscal.py` — categorías y radar.
- `backend/main.py` — pipeline, endpoints, validaciones, alertas, puntaje.
- `backend/ai_agent.py` y `backend/audio_transcriber.py` — failover y Whisper.
- `backend/calendario.py` — calendario 2026 y sanciones.
- `frontend/script.js` — Caja de Cristal, PDF, simulador, lote, calendario, ahorro.
- `frontend/style.css` e `index.html` — estética y estructura.
- `ejemplos/` — facturas de demo (incluida `factura_spa.xml`).

> **Nota de consolidación:** el archivo `hackaton` no estaba presente en el árbol del proyecto al redactar este documento. Si aparece, incorporen sus cifras, reglas o restricciones en la sección 0 y en el checklist. Este maestro se construyó con el código y la documentación reales del repositorio.

---

## Cierre: la idea que debe quedar en la cabeza del jurado

**Tributum no es una IA que responde sobre impuestos. Es un sistema que obliga a la IA a no equivocarse en el número, mientras la usa para entender al humano.**

- La IA escucha.
- El RAG cita.
- El motor decide.
- La Caja de Cristal demuestra.
- El radar protege.
- El PDF convence al contador.

**Frase final para el pitch:**

> **“La IA entiende. El código decide. Tú duermes.”**
