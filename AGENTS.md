# AGENTS.md — Tributum (Agente Tributario Colombia)

## Quickstart

**Start the backend:**

```bash
./venv/bin/uvicorn backend.main:app --reload
```

**O arranca con el lanzador (elige motor):**

```bash
./iniciar.sh          # menú: local (sin IA) o IA
./iniciar.sh local    # motor determinista local (USAR_LLM=false)
./iniciar.sh ia       # IA con failover (USAR_LLM=true)
PORT=8001 ./iniciar.sh
```

Server runs at `http://localhost:8000` by default (override with `HOST`/`PORT`; `HOST=0.0.0.0` expone en la red). El lanzador escucha en `127.0.0.1` salvo que exportes `HOST`, y no lee `HOST` de `.env`. **Libera el puerto antes de arrancar**: si lo ocupa un uvicorn anterior lo termina por PID con SIGTERM y, si hace falta, SIGKILL; nunca usa `pkill -f`. Con `--libre` no mata nada y falla si el puerto está ocupado. La opción del menú se exporta como `USAR_LLM` y gana sobre `.env`.

**Send a request:**

- **POST** `/api/consultar_agente` — multipart/form-data, JSON or raw XML. Fields:
  - `archivo` — XML de factura electrónica DIAN o **audio** (`.mp3`, `.wav`, `.m4a`, `.ogg`, `.webm`). Aliases: `xml`, `file`. El backend **lee un solo archivo por petición**; cuando la UI del frontend adjunta un ZIP o varios XML, ella misma los descomprime y repite la llamada (una por factura). Las imágenes **no** se leen en el backend: el escáner del frontend reconstruye el recibo como UBL 2.1 y lo envía como XML.
  - `mensaje` — texto libre. Si llega con un audio, el texto transcrito se **concatena** al mensaje. Si el mensaje declara cifras (ingreso y/o gasto) y no hay XML, el motor igual devuelve el desglose completo (`tipo_consulta = "calculo_texto"`); si no hay cifras, la respuesta es informativa (`"consulta_libre"`).
  - `exportacion` — `true` activa el régimen de exportación de servicios (IVA exento, sin retención).
  - `rol` — `ingreso` (default) si el comprobante lo emites tú, `gasto` si es una compra tuya.
  - `trace_id` — opcional (uuid `[A-Za-z0-9_-]{1,64}`). Activa las trazas SSE de esa consulta;
    sin él el endpoint responde igual que antes.
- **GET** `/api/trazas/{trace_id}` — traza en vivo por SSE (`text/event-stream`). Replay de lo ya
  emitido + eventos nuevos, heartbeat `: ping` cada 15 s, cierra con `event: fin` `{"ok":…}`.
- **POST** `/api/simular` — JSON `{ingreso, gasto, rol, exportacion, categoria_concepto, es_deducible}`.
  Devuelve `{retencion_fuente, ahorro_por_deduccion, costo_neto}` calculado sólo con `tax_engine.py`
  (sin LLM/RAG). Rangos fuera de `[0, 1e12]` → 422. Responde en pocos milisegundos.
- **POST** `/api/consultar_lote` — agrega varios comprobantes con el motor determinista (sin LLM/RAG).
  Acepta multipart con varios archivos en `archivos` (XML o un ZIP) y el campo `rol`, o un ZIP/XML
  como cuerpo crudo. Devuelve `total_archivos`, `total_base`, `total_iva`, `total_retenciones`,
  `total_ahorros`, `total_neto`, `distribucion_riesgo`, `alertas` (códigos) y el detalle por factura.
- **POST** `/api/exportar_renta` — JSON con el historial de la sesión. Genera **en memoria**
  (`io.BytesIO`, sin tocar el disco) un `.xlsx` con dos hojas: «Resumen Formulario 210»
  (ingresos brutos, gastos deducibles, renta líquida, impuesto estimado, retenciones, ahorro y
  saldo a pagar/favor) y «Detalle de Movimientos» (Fecha, Concepto, Base Ingreso, Gasto Deducible,
  Retención, Ahorro, Total Neto). Acepta `{movimientos: [...]}` (o la lista sola / bajo
  `historial`/`calculos`) con el contrato explícito o las claves crudas de `datos.calculo`
  (`base_gravable`, `retencion_fuente`…). Responde `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
  con `Content-Disposition: attachment`; historial vacío → 400 `solicitud_invalida`.
- **GET** `/api/calendario?nit=…&anio=2026[&desde=…&valor=…&meses=…]` — fechas límite por NIT
  (renta por los dos últimos dígitos, retención/IVA por el último), `sancion_estimada` (5 % mensual,
  tope 100 %, mínimo 10 UVT) y `uvt` (UVT 2025 = 49.799, `uvt_anio=2025`). También acepta POST con query params.
- **GET** `/api/salud` — health check; incluye `trazas: true` y `simulador: true`.
- **GET** `/` — serve the frontend. Static assets under `/static/*`.

## Architecture

- **Backend** (`backend/`) — FastAPI app wired in `main.py`.
- **Frontend** (`frontend/`) — static HTML (`index.html`) + single stylesheet (`style.css`) + `script.js`, served at `/`.
- **Pipeline** (per request): audio?→Groq Whisper → XML parse (con reparación tolerante) → RAG legal → Semantic analysis → Risk radar determinista → Tax engine → JSON response.
- **Formats** detected automatically: `UBL_DIAN` (UBL 2.1 DIAN) and `GENERICO`.
- **Key modules** (all in `backend/`):
  - `xml_parser.py` — UBL 2.1 DIAN + generic XML extraction; exposes `version` ("UBL 2.1") and `cufe`. Incluye una capa de reparación tolerante (etiquetas desbalanceadas, mayúsculas, entidades, prefijos sin declarar) que sólo se activa si el parseo normal falla.
  - `riesgo_fiscal.py` — clasificador determinista de gastos personales/entretenimiento (spa, turismo, recreación, bienes personales, alimentación) con reporte legal Art. 107/647/648 ET.
  - `tax_engine.py` — deterministic retention / deduction math. The LLM never computes.
  - `excel_renta.py` — construye el `.xlsx` de la Declaración de Renta consolidada con `openpyxl`
    **en memoria**: hoja «Resumen Formulario 210» (ingresos, gastos, renta líquida, impuesto,
    retenciones, ahorro y saldo) y hoja «Detalle de Movimientos»; estilos corporativos
    (`#0D3A12`, texto blanco, `$ #,##0.00`), autofiltro, paneles congelados y totales. No escribe
    en disco ni conoce FastAPI.
  - `montos.py` — deterministic extractor of amounts declared in the user's text ("8 millones", "2.000.000", "2M"). Feeds the anti-hallucination control.
  - `rag_legal.py` — TF-IDF lexical search over `normativa.md`.
  - `ai_agent.py` — semantic brain with a failover chain: Gemini directo (`google-genai`) → Gemini vía OpenRouter (JSON forzado) → analizador determinista local.
  - `audio_transcriber.py` — Groq Whisper audio→text.
  - `trazas.py` — bus en memoria de trazas SSE (`BusTrazas`, `Trazador`): buffer con replay,
    `asyncio.Queue` por traza, heartbeat, TTL de 180 s y emisión desde hilos con
    `loop.call_soon_threadsafe`. El pipeline síncrono corre en `asyncio.to_thread` cuando hay
    `trace_id`, para que los eventos lleguen en vivo.
  - `validaciones.py` — NIT (módulo 11 DIAN), cédula, tipo de identificación and CUFE (96 hex) validation.
  - `calendario.py` — calendario DIAN 2026 y sanción estimada, sin red: tabla oficial de renta
    de personas naturales por los dos últimos dígitos del NIT, plazos de retención/IVA por el
    último dígito (días hábiles y festivos de Colombia) y Arts. 639/641 ET.
  - `normativa.md` — Colombian Estatuto Tributario index driving the RAG citations.
  - `errors.py` — domain exceptions → HTTP Problem Details (RFC 7807).
  - `models.py` — Pydantic schemas of the whole API (`ConsultaRequest`, `DatosFactura`, `CalculoImpuesto`, `AnalisisSemantico`, `RiesgoFiscal`, `AlertaTributaria`, `ExplicacionCifra`, `RespuestaConsulta`, `SimulacionRequest/Response`, `RespuestaSalud`, `ProblemDetails`).
  - `logging_config.py` — `configurar_logging(LOG_LEVEL)`: un único handler raíz a stdout (`nivel | logger | mensaje`) y `uvicorn.access` bajado a WARNING. Se ejecuta al importar `main.py`; todos los módulos usan `logging.getLogger(__name__)`.

## Environment

Copy `.env` and adjust as needed. Key vars:

| Variable | Default | Meaning |
|---|---|---|
| `HOST` | `127.0.0.1` | Server bind address. `iniciar.sh` usa localhost salvo que exportes `HOST`; no lee `HOST` de `.env`. |
| `PORT` | `8000` | Server port |
| `ENTORNO` | `local` | Environment label |
| `LOG_LEVEL` | `INFO` | Logging level |
| `MONEDA` | `COP` | Currency symbol (Colombian pesos) |
| `TASA_RETENCION_HONORARIOS` | `10` | Retención % for honorarios (Art. 392 ET) |
| `TASA_RETENCION_SERVICIOS` | `11` | Retención % for servicios técnicos (Art. 383 ET) |
| `TASA_MARGINAL_RENTA` | `35` | Marginal income-tax rate used for the deduction saving (Art. 241 ET) |
| `GEMINI_API_KEY` | — | Primary semantic brain (Gemini) |
| `GEMINI_MODEL` | `gemini-flash-latest` | Gemini model. Free tier = **20 req/day per model**; swap the model for a fresh quota |
| `GEMINI_TIMEOUT_S` / `GEMINI_INTENTOS` | `30` / `2` | Gemini timeout and retry count |
| `OPENROUTER_API_KEY` | — | Gemini vía OpenRouter: respaldo del cerebro semántico |
| `OPENROUTER_MODEL` | `google/gemini-2.5-flash` | Modelo de Gemini servido por OpenRouter |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Base de la API compatible con OpenAI |
| `OPENROUTER_TIMEOUT_S` / `OPENROUTER_INTENTOS` | `25` / `2` | OpenRouter timeout and retry count |
| `GROQ_API_KEY` | — | Groq: sólo transcripción de audio (Whisper) |
| `GROQ_WHISPER_MODEL` | `whisper-large-v3-turbo` | Whisper model name |
| `USAR_LLM` | `false` | Por defecto local: `.env` lo deja en `false`. `./iniciar.sh ia` (o `USAR_LLM=true` exportado) activa la cadena Gemini → OpenRouter → local y gana sobre `.env`. |
| `IA_ESTRICTA` | `false` | Set to `true` to return 502 instead of the local fallback |
| `MAX_XML_MB` | `2` | Max size of the attached XML |

**Max XML size:** configurable via `MAX_XML_MB` (default `2` MB). Enforced in `backend/main.py` (`_decodificar_archivo`) and mirrored in `frontend/script.js` (`MAX_XML_BYTES`). Images allow up to 8 MB (`MAX_IMAGEN_BYTES`), audio 25 MB (`MAX_AUDIO_BYTES`) y ZIP de lote 25 MB (`MAX_ZIP_BYTES`, sólo en el cliente).

## Common workflows

### Parse a DIAN invoice XML

```python
from backend.xml_parser import parsear_factura
factura = parsear_factura(xml_string)   # .formato, .version, .cufe, .base_gravable, .iva_monto, .total
```

### Calculate retention, deduction and export regime

```python
from backend.tax_engine import calcular_impuesto_freelance

# Ingreso de 8.000.000 con gasto declarado de 2.000.000 (ahorro = 2.000.000 × 35%)
resultado = calcular_impuesto_freelance(
    base_gravable=8_000_000.0,
    es_deducible=True,
    tipo_concepto="Desarrollo de software backend",   # -> servicios_tecnicos (11%)
    gasto_deducible=2_000_000.0,
)

# Exportación de servicios: IVA exento (Art. 481 ET lit. c) y sin retención
resultado = calcular_impuesto_freelance(
    8_000_000.0, True, "Desarrollo de software backend", exportacion=True
)

# El comprobante es una compra tuya (recibo escaneado): sin retención, IVA descontable
resultado = calcular_impuesto_freelance(
    2_000_000.0, True, "Monitor y teclado para desarrollo de software", rol="gasto"
)
```

Returned keys include `tasa_retencion`, `retencion_fuente`, `base_deducible`, `origen_gasto`,
`ahorro_por_deduccion`, `costo_neto`, `rol`, `regimen`, `iva_exento`, `referencias_legales`,
`detalle_calculo` and `advertencias`.

### Clasificar el riesgo de un gasto personal

```python
from backend.riesgo_fiscal import evaluar_riesgo_fiscal

riesgo = evaluar_riesgo_fiscal("Servicio de spa, masaje relajante y descanso personal")
riesgo.nivel          # "rojo"
riesgo.no_deducible   # True
riesgo.referencias_legales  # Arts. 107, 647, 648, 485, 771-2 y 684 ET
```

El endpoint ya aplica esta clasificación a `factura.concepto` (y al gasto declarado en texto):
un `rol="gasto"` con riesgo alto queda con `es_deducible=False`, `ahorro_por_deduccion=0` y
dos alertas de severidad alta (`GASTO_SIN_CAUSALIDAD`, `SANCION_INEXACTITUD`).

### Validate a NIT / CUFE

```python
from backend.validaciones import validar_nit, validar_cufe, validar_identificacion
```

### Run the tests

```bash
USAR_LLM=false ./venv/bin/python -m unittest discover -s backend/tests -v
```

Las pruebas usan `unittest` + `fastapi.testclient` (no requieren pytest). Fuerzan `USAR_LLM=false`
para ser deterministas. `requirements-dev.txt` deja `pytest`/`httpx` disponibles si se prefiere
`pytest backend/tests -q`.

## Gotchas & conventions

- **Retención:** 10% for "honorarios", 11% for "servicios_tecnicos". The category is auto-detected via keyword matching in `tax_engine.py:clasificar_concepto()`. "software", "desarrollo", "programacion", "sistema", "aplicacion", "nube" map to **servicios técnicos (11%)**. If the concept matches nothing, a warning is logged and the general service tariff applies. The rate the LLM is *told* to use depends on how it phrases `tipo_concepto`: "honorarios profesionales" → 10%, "desarrollo de software" → 11%.
- **Two distinct bases:** `base_gravable` is the **income** (drives retention and the net to receive) and `gasto_deducible` is the **expense** (drives the fiscal saving). Never mix them. `origen_gasto` is `factura` when the voucher *is* the expense (only with `rol="gasto"`), `declarado_por_usuario` when the amount came from the user's text, and `sin_gasto` when the income invoice has no declared expense. **A `rol="ingreso"` voucher is never deducted as if it were an expense.**
- **Sin gasto declarado:** `calcular_impuesto_freelance(base, True, "…")` with the default `rol="ingreso"` returns `origen_gasto="sin_gasto"`, `base_deducible=0`, `ahorro_por_deduccion=0` and the advisory *"El ingreso facturado no se puede deducir a sí mismo"*. Only `rol="gasto"` uses `base_gravable` as the expense. In `main.py:_analizar_comprobante`, an income XML with no declared expense sets `rol_factura="ingreso"` and `es_deducible=False` (it still verifies NIT/CUFE/IVA of the invoice).
- **Redondeo COP:** retention and fiscal saving (`retencion_fuente`, `ahorro_por_deduccion`, `saldo_a_favor_estimado`) are rounded to **whole pesos with `ROUND_HALF_UP`** when `moneda="COP"`; base and `costo_neto` keep cents. Other currencies keep two decimals. `base_gravable` always excludes IVA.
- **Consulta escrita con cifras** (`main.py:_respuesta_informativa`): el LLM devuelve `base_gravable` (lo que el usuario facturó/cobró) y `monto_gasto` (lo que gastó) como **copias literales**; `ai_agent.IntencionUsuario` acepta además el alias histórico `monto_gasto_declarado` (`AliasChoices`). `_resolver_montos_libres()` verifica ambos contra las cifras que `montos.py` extrae del mensaje y `_senal_monto()` clasifica cada cifra por la señal más cercana (ventana de 90 caracteres: "facturé/compré/pagué…"). Reglas: el ingreso y el gasto no pueden ser la misma cifra (`MONTO_AMBIGUO`), sin ingreso no hay cálculo (la consulta pide el dato que falta), y **`es_deducible` se neutraliza a `false` cuando el usuario no declaró ningún gasto** (no se inventa un ahorro del 35% sobre el ingreso).
- **Deducibilidad:** `es_deducible=True` in an expense voucher requires BOTH the LLM's semantic analysis AND structural verification via `comprobante_sustenta_gasto()`. The final deducibility is the AND of both. `comprobante_sustenta_gasto()` accepts a `tipo_comprobante` of `Factura electrónica de venta` and treats a 0% IVA voucher as deductible (with a warning). In an **income** invoice with no declared expense the structural check is skipped and `es_deducible=False` by definition (`sin_gasto`), because the invoice is not an expense.
- **Anti-hallucination control on amounts** (`main.py:_resolver_gasto_declarado`): (1) `montos.py` deterministically lists every figure the user declared; (2) the LLM may only *point at* one of them (`coincidencia`); if it proposes a figure absent from the list the alert `MONTO_IA_DESCARTADO` is raised and it is discarded; (3) otherwise the deterministic non-invoice amount is used (`determinista`). On ambiguity no expense is invented. `GASTO_DECLARADO_NO_VERIFICADO` (severity `baja`) records that the saving was computed on a declared expense that is not backed by the attached invoice (Art. 771-2 ET). The same triple control applies to free text via `main.py:_resolver_montos_libres` (`MONTO_IA_DESCARTADO` also fires when the user declared no figures at all).
- **`tipo_concepto` describe el INGRESO:** de ese concepto depende la tarifa que aplica `clasificar_concepto()` (10% honorarios / 11% servicios técnicos), así que el prompt le pide al LLM describir lo que el usuario **facturó o cobró**, no el gasto. Si el concepto no coincide con ninguna palabra clave, el motor cae a servicios técnicos (11%).
- **`rol`** (`ingreso` | `gasto`): with `rol=gasto` the voucher is the user's own purchase, so the engine sets the retention rate to 0 and the declared-expense resolver is skipped (the figures in the message belong to the receipt itself). `origen_gasto` stays `factura`, which keeps the audit radar green. `referencias_legales` then cites Arts. 107 and 485 ET (IVA descontable). An invalid `rol` silently falls back to `ingreso`.
- **Export regime** (`exportacion=true`): `regimen="exportacion_servicios"`, `iva_exento=True`, `tasa_retencion=0` and `costo_neto == base_gravable`, because the foreign payer is not a Colombian withholding agent. Legal basis: **Art. 481 ET lit. c)**, which expressly mentions software-development services; the DUR 1080 (art. 2.10.2.6.12) requires RUT registration as a service exporter, the contract/purchase order and the exclusive-use-abroad certification. The RAG query is augmented with "exportacion de servicios al exterior" so `normativa.md` returns the Art. 481 section.
- **NIT validation:** módulo 11 with the DIAN weights. Persons are identified with their cédula and companies with the NIT; `validar_identificacion()` maps the DIAN identification type codes. A mismatch between base and check digit is accepted with a warning, never as a blocking error.
- **CUFE:** must be 96 hexadecimal characters. Validated by `validar_cufe()`. A missing CUFE is reported as an observation, not a rejection.
- **Semantic brain failover** (`ai_agent.py:analizar_intencion`): tries **Gemini directo (`google-genai`) → Gemini vía OpenRouter (JSON forzado) → analizador determinista local**. Any provider exception (503 high demand, timeout, quota, bad JSON/schema) falls through to the next. With `IA_ESTRICTA=true`, exhausting the chain raises `error_integracion_ia` (502) instead of degrading. Result metadata exposes `origen` (`llm`/`fallback`), `proveedor` (`gemini`/`openrouter`/`local`) and `modelo`.
- **Do NOT define `GOOGLE_API_KEY`:** if it coexists with `GEMINI_API_KEY`, `google-genai` warns *"Both GOOGLE_API_KEY and GEMINI_API_KEY are set. Using GOOGLE_API_KEY."* and may authenticate with the wrong key. `ai_agent._limpiar_variables_conflictivas()` removes it from `os.environ` before the Gemini client is created, so only `GEMINI_API_KEY` is used.
- **Gemini free-tier quota:** hard cap of **20 `generate_content` requests/day per model** (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`). When a model runs out it returns `429 RESOURCE_EXHAUSTED` for ~24 h (with a `retryDelay`). The failover chain absorbs it and the request lands on OpenRouter, but **for the demo switch `GEMINI_MODEL` to a model with a fresh bucket** — each model id has its own quota. Observed: `gemini-flash-latest` currently resolves to `gemini-3.8-flash`; `gemini-2.5-flash-lite` and `gemini-2.5-pro` return `404` for this key.
- **OpenRouter fallback** (`ai_agent._analizar_con_openrouter`): POST a `https://openrouter.ai/api/v1/chat/completions` con `httpx`, cabeceras `Authorization: Bearer $OPENROUTER_API_KEY`, `HTTP-Referer` y `X-Title`, y `response_format={"type": "json_object"}`. Valida la respuesta con el mismo `IntencionUsuario` y pasa por `_revisar_matematica`, igual que Gemini directo. Cualquier error HTTP/red/JSON se registra y se degrada al analizador local (o 502 con `IA_ESTRICTA=true`). La clave de OpenRouter debe ser una clave real de OpenRouter (`sk-or-v1-…`); una clave de Google AI Studio no autentica contra ese servicio.
- **Audio transcription** (`audio_transcriber.py`): requires `GROQ_API_KEY`. Accepts `.mp3`, `.wav`, `.m4a`, `.ogg`, `.webm`, `.mp4`, `.mpeg`, `.mpga`, `.opus`, `.flac` up to 25 MB. Returns Spanish text. **The upload must carry a valid extension** (`transcribir_audio_groq(bytes, nombre_archivo)`) because Groq infers the format from the filename suffix; otherwise the API returns `400 unsupported_audio_format`. An empty transcription on an audio-only request returns `400 solicitud_invalida`. If the request also carries a `mensaje`, the transcription is **appended to it**.
- **Frontend: adjuntos (una sola ranura en el flujo simple).** El input `#archivo` acepta `.xml` y `.zip` con `multiple`; XML, nota de voz y foto de recibo comparten el mismo campo `archivo` de FormData, así que en el flujo simple elegir uno limpia los demás (el backend lee un solo `archivo`). **Un solo XML** → flujo normal; **un ZIP o varios XML** → `procesarLote()` (tablero anual, ver más abajo). La foto de recibo se reconstruye como UBL 2.1 en un `File` llamado `recibo_escaneado.xml` y sigue entrando por la misma ranura.
- **Frontend: voice notes** (🎙️ `#grabar`): `MediaRecorder`, picks the first supported MIME from `FORMATOS_GRABACION` (`.ogg` → `.webm` → `.m4a` → `.wav`), auto-stops at 60 s, and releases the mic stream and timer on stop/`pagehide`. Requires a secure context (HTTPS or `localhost`) for `getUserMedia`.
- **Frontend: physical-receipt scanner** (📷 `#escanear` → `#escaneo`, `.jpg`/`.png`): **simulated vision only — there is no OCR backend.** `CATALOGO_ESCANEO` in `script.js` holds the receipts the "vision" can read; the receipt is chosen by filename keyword (e.g. `monitor.jpg`, `viaje.png`) or rotated through the tech ones. The client then rebuilds a full **UBL 2.1 DIAN** invoice (`xmlDeRecibo()`) and POSTs it with `rol=gasto`, so the deterministic engine does the real math. The OCR stages are shown inside the Caja de Cristal via `ETAPAS_ESCANEO`.
- **Frontend: audit radar** (Art. 647 ET), `bloqueRadar()` in `script.js`: rendered client-side from the backend response. **Rojo** if `datos.riesgo_fiscal.nivel === "rojo"`, if the user's text contains a `PALABRAS_RIESGO` term (spa, masaje, descanso, viaje, turismo, entretenimiento, ropa, personal, no deducible…; coincidencia de palabra completa), if `es_deducible === false` **y hay un gasto en juego** (`calculo.rol === "gasto"` o `analisis_semantico.monto_gasto_declarado`; una factura de ingreso sin gasto declarado no arriesga deducción), or if any alert has severity `alta`. **Ámbar** if `origen_gasto === "declarado_por_usuario"` (expense declared without an attached invoice), if there are `media` alerts, or if `puntaje < 90`. **Verde** ("Cumplimiento Legal") when the expense is technology with a valid electronic invoice, so scanning a receipt turns it green while a voice-declared expense stays amber; sin gasto en juego el motivo verde habla de la retención sobre el ingreso.
- **Frontend: render de una respuesta con cálculo.** `renderRespuesta()` pinta el panel lateral y compone una **tarjeta resumen** (`tarjetaResumen()`: tres cifras clave, gráfico cascada, chips de acción y botones ⬇ PDF / 📄 copiar) más un **detalle desplegable** (`crearDetalle()`, "Ver más") con: recibo/evidencia, cabecera del comprobante, análisis legal, matemática, simulador, radar, exportación, alertas, calendario y resumen técnico (`datos.resumen`). Dibuja todo esto **haya o no `datos.factura`**: `cabeceraComprobante()` adapta la fila ("Origen: cifras de tu mensaje · sin comprobante adjunto") y `bloqueMatematica()` omite las filas de IVA y total del comprobante cuando no hay XML. Si no hay `datos.calculo` pero sí sustento legal, sólo pinta el bloque legal.
- **Frontend: chips de consulta rápida** (`class="sugerencias"`, `id="sugerencias-inicio"` en `index.html`, dentro de `#composer_wrap`): tres botones `[data-accion="texto"|"xml"|"audio"]` (texto con cifras, XML de ejemplo, audio simulado). El contenedor se localiza con `porIds("sugerencias-inicio", "sugerencias")` y como último recurso `document.querySelector(".sugerencias")`: el id se ha renombrado varias veces y un renombrado no debe dejar la feature muerta. Un único listener delegado en el contenedor mapea la acción a `ACCIONES_RAPIDAS` y reutiliza **todo** el pipeline con `formulario.requestSubmit()` (así `bloquear()`, la Caja de Cristal, `rol`, `exportacion` y `renderRespuesta()` siguen siendo de una sola fuente). `texto` inyecta `CONSULTA_RAPIDA_TEXTO` (cifras en palabras para que `montos.py` las extraiga sin ambigüedad); `xml` baja `/static/ejemplo_factura_ubl.xml` con `archivoDesdeStatic()` y lo adjunta como `File` real; `audio` intenta `/static/nota_de_voz_demo.mp3` y, si no existe, envía `TRANSCRIPCION_DEMO` con `etapasForzadas = ETAPAS_AUDIO` para que la Caja de Cristal muestre igual el pipeline de Whisper. Mientras hay una petición en vuelo `bloquear()` las oculta y deshabilita (`sugerencias.hidden = estado`); **no existe** `ocultarSugerencias()` ni ocultado permanente: al terminar vuelven a verse. `etapasForzadas` se consume una sola vez (se anula al inicio de `enviarFormulario`). Se ocultan con el atributo `hidden`, de ahí la guarda `.sugerencias[hidden] { display: none; }` (`.sugerencias` define `display: flex`).
- **Frontend: panel fiscal de telemetría** (`#panel_derecho`, oculto hasta que llega un cálculo): `renderRespuesta()` llama a `pintarPanelFiscal(datos)`, que vuelca **las claves reales del motor** — `retencion_fuente`, `ahorro_por_deduccion`, `costo_neto` (nunca `retencion`/`ahorro_deduccion`/`neto_recibir`, que no existen y renderizaban `NaN`)— más `#panel_legal_valor` (primera `referencias_legales` o el título del RAG) y `#panel_alertas_valor` (conteo + severidad máxima). Cada nodo va con `escribir()` (guarda) y las celdas llevan `title` con la tarifa, la base y el artículo. `panel.dataset.severidad` colorea el borde. Los `#..._valor` son decorativos respecto al pipeline: si faltan, el render degrada pero no rompe.

- **Frontend: badge del proveedor de IA** (`datosProveedor()`, `badgeProveedor()`): traduce `analisis_semantico.proveedor` a 🟢 Gemini / 🌐 OpenRouter (Gemini vía OpenRouter) / ⚙️ Motor Determinista Local y acorta el `modelo` (`google/gemini-2.5-flash` → `gemini-2.5-flash`). Se dibuja **tres veces** (redundancia visible): en `cabeceraComprobante()` (`.doc__estado`), en la cabecera de Análisis Legal y en las insignias de la tarjeta resumen, sustituyendo al antiguo chip `llm · modelo`. El `data-proveedor` controla el color y el `title` conserva `proveedor/origen/modelo` crudos.
- **Frontend: copiar resumen para el contador** (`resumenFiscal()`, `copiarTexto()`, `botonResumenFiscal()`): al final de los bloques de una respuesta con cálculo aparece `📄 Copiar Resumen para Contador`. El texto es un informe plano autocontenido: fecha, origen (factura vs mensaje), cerebro de IA, datos del comprobante (documento, emisor, NIT, fecha, CUFE, formato), concepto/categoría/rol/régimen, valores en COP (base, IVA, total, retención + tarifa, gasto declarado, ahorro, neto), `referencias_legales` + título/fuente del RAG, alertas con severidad y código, nivel del radar y puntaje, y la nota de que la aritmética es determinista. Usa `navigator.clipboard.writeText` con respaldo `document.execCommand("copy")` (funciona sin HTTPS ni permiso) y el botón muestra `✓ Resumen copiado` durante 2,4 s.
- **Frontend: composer (iconos).** `.composer__shell` agrupa `.composer__actions` (los tres botones `.file`: adjuntar `＋`, escanear 📷, grabar 🎙️, con `.file__icon` y un `span.file__texto`/`.sr-only` de etiqueta accesible), `#mensaje` (`composer__input`, ocupa el centro) y `#enviar` (`.composer__send`). **`#enviar` es texto plano "Enviar" sin hijos**: el glifo lo pinta el CSS y el JS escribe su `textContent` directamente. El JS alterna `file--cargado` / `file--grabando` / `file--escaneando` sólo para el estado visual. **No renombrar esas clases ni quitar los `id`** (`#archivo_texto`, `#escanear_texto`, `#grabar_texto` existen de nuevo): el CSS y el JS dependen de ellos.
  - `bloquear(estado)` escribe `botonEnviar.textContent = estado ? "← Analizando…" : "Enviar"` (ya no hay glifo `↑` interno que borrar) y oculta/deshabilita los chips `#sugerencias-inicio`.
  - **`#cancelar` ya NO existe en el HTML**: la cancelación vive en el `AbortController` (`controladorAbort`, el envío repetido cancela) y en el botón "Cancelar" de la tarjeta de lote. Si alguien reintroduce `#cancelar`, el JS lo tolera con guardas, pero la fuente de verdad es el controller.
  - `#limpiar` (`.hint__quitar`, "Quitar adjunto") llama a `quitarAdjunto()`: se muestra al adjuntar (`seleccionarAdjunto`) y oculta al quitar.
  - **Nunca reintroducir reglas que dibujen el `title`** (`.file[title]:hover::after { content: attr(title) }` o `.file--grabar[title]::after`): las dos últimas no llevaban `:hover`, así que el rótulo largo se pintaba siempre dentro de la píldora y, al pasar el cursor, la variante `:hover` le aplicaba `position: absolute` sin ancestro posicionado y el texto saltaba de sitio (el "parpadeo" reportado). El detalle de cada botón va en el `title` nativo.

- **Frontend: Exportación de servicios** (`#modo_exportador`, `#trm_badge`): the switch sets the `exportacion` form field, so the *engine* (not the browser) applies the exempt regime, and shows the TRM badge. `TRM_COP_USD` is a plain constant in `script.js` (`4050`, se muestra como `TRM: COP 4.050` con `formatoCop`) — update it by hand on demo day; there is no FX API dependency. El PDF y el resumen para el contador también citan esa TRM.
- **Frontend: tablero anual (carga múltiple o ZIP)** (`procesarLote()` en `script.js`): al elegir **un ZIP o varios XML** (`manejarArchivosSeleccionados()` decide: ZIP o >1 XML → lote; un archivo → flujo normal), el cliente arma el tablero **sin usar `/api/consultar_lote`**: descomprime el ZIP en el navegador con la API nativa `DecompressionStream("deflate-raw")` (`extraerXmlDeZip()` lee el directorio central; sin soporte avisa y aborta), valida cada XML (`errorXmlSilencioso()`) y luego llama a `/api/consultar_agente` **una vez por factura** con `pedirAnalisis(mensaje, archivo, rol, { trazas: false })` y una piscina de `CONCURRENCIA_LOTE = 3` trabajadores. Límites: `MAX_ZIP_BYTES = 25 MB`, `MAX_LOTE = 60` XML (el resto se avisa y se recorta), `LOTE_MAX_*` del backend no intervienen porque no se usa el endpoint de lote. El usuario elige el rol (ventas/compras) en `elegirRolLote()` antes de procesar. La tarjeta (`crearTarjetaLote()`) muestra KPIs (`KPIS_LOTE`), gráfico de barras, tabla por factura, bloque de alertas (`bloqueAlertasLote()`, códigos de severidad), bloque de calendario y botón de PDF; se puede cancelar a mitad (muestra lo procesado). El resultado se agrega en el cliente (`agregarLote()`), se pinta el panel lateral (`pintarPanelLote()`) y se suma al contador de ahorro con huella por lista de archivos.
- **Frontend: dropzone de arrastre** (`iniciarDropzone()`, `#dropzone`): overlay animado (partículas + órbita) al arrastrar archivos sobre la página; adapta icono/título/subtítulo según el tipo detectado (XML suelto, varios XML, ZIP, audio, imagen) y al soltar deriva a `manejarArchivosSeleccionados()` o al flujo de escaneo. No modifica el pipeline: sólo enruta la entrada.
- **Frontend: PDF generado en casa** (clase `PDF`/documento en `script.js`, sin librerías externas): escribe un PDF 1.4 a mano (Helvetica, multi-página, xref, `descargarPdf()` → Blob + `URL.createObjectURL`). `construirPdfAnalisis()` informa una consulta (cifras, fórmulas, artículos citados, radar, alertas, Formulario 210 sugerido y calendario por NIT) y `construirPdfLote()` el tablero anual; ambos se ofrecen con `botonDescargaPdf()`. La codificación es WinAnsi/latin-1: el texto va por `escaparPdf()`/`aBytesPdf()`.
- **Frontend: contador de ahorro acumulado** (`iniciarAhorro()`, franja `#ahorro_acumulado` "Tributum te ha ahorrado COP X este año"): **no persiste nada**. `limpiarAlmacenFinanciero()` borra al arrancar (y al pulsar reiniciar) las claves heredadas `tributun:ahorro:*` y cualquier otro `tributun:*` que no sea `CLAVE_NIT` (identificación del calendario); `limpiarSesionFinanciera()` vacía `historialSesion`, resetea `estadoAhorro` y deja la franja oculta con `COP 0`. El dedupe de análisis sigue en memoria (`estadoAhorro.vistos`, topado a 300) y `#ahorro_reiniciar` limpia ahorro **e historial** de inmediato. La franja permanece oculta mientras el total sea 0. Un `pageshow` con `event.persisted` repite la limpieza al volver desde bfcache.
- **Frontend: historial de sesión → Declaración de Renta en Excel** (`historialSesion`, `registrarEnHistorial()`, `descargarExcelRenta()`): el historial vive **sólo en memoria** (nunca en `localStorage` ni en el backend) y se llena al final de `renderRespuesta()` con cada respuesta que trae `datos.calculo` (también desde el tablero de lote). Cada fila normaliza `fecha` (la del comprobante o el instante del análisis), `concepto` (`factura.concepto` → `calculo.tipo_concepto` → mensaje), `base_ingreso` (0 en `rol="gasto"`), `gasto_deducible`, `retencion`, `ahorro`, `total_neto`, `rol` y `moneda`; se topa a `MAX_HISTORIAL = 500` (el mismo límite del modelo). El botón `#descargar_excel` («📊 Descargar Declaración Excel», en la fila `.topbar__excel` de la cabecera) hace `fetch` a `/api/exportar_renta`, recibe el Blob y dispara la descarga con `URL.createObjectURL` + `<a download>`; el `filename` sale de `Content-Disposition` (`nombreDesdeCabecera()`), el contador `#excel_contador` y la pista `#historial_meta` se refrescan con `actualizarContadorExcel()`. Con el historial vacío muestra una burbuja de error y **no** llama al backend. El botón `#ahorro_reiniciar` también vacía `historialSesion` y devuelve el contador `#excel_contador` a 0. El diseño de la cabecera no comprime el switch/TRM/estado: la fila del botón ocupa `grid-column: 1 / -1` y en móvil se estira.
- **Frontend: calendario por NIT en el cliente** (`bloqueCalendario()`, sección "📅 Calendario tributario · personalizado por NIT"): **no llama a `/api/calendario`** — `script.js` duplica las tablas oficiales 2026 (`CAL_RENTA_2026`, vencimientos por último dígito, `UVT_2025 = 49799`, `SANCION_MINIMA_UVT = 10`) y calcula con `calcularVencimientos()`. El NIT se escribe en un campo persistido en `localStorage` (`tributun:nit`, `CLAVE_NIT`), se interpreta con `parsearNit()` (acepta `900123456-8`, `900123456` o cédula; ignora el DV) y por defecto se precarga con el NIT del emisor (`nitDe()`). Se inyecta en el detalle de la respuesta y en el PDF (`seccionCalendarioPdf()`). Si el backend cambia su tabla, habrá que replicar el cambio aquí a mano.
- **Frontend: badge de salud y flags de capacidades** (`verificarServicio()` al cargar la página): consulta `GET /api/salud`, pinta `#estado_servicio` (`data-estado="ok|error"`, "Motor activo · vX" o "Backend no disponible") y guarda dos flags globales que gobiernan el resto de la UI: `backendTrazas` (`datos.trazas`) y `backendSimulador` (`datos.simulador`). Los `#..._valor` y el badge son degradables: si desaparecen del HTML, todo lo demás sigue funcionando con guardas.
- **Frontend: trazas SSE reales en la Caja de Cristal** (`abrirTrazas()`/`cerrarTrazas()`): si `/api/salud` anunció `trazas: true` y el navegador soporta `EventSource`, cada envío genera un `trace_id` (`crypto.randomUUID()` con fallback), abre `EventSource("/api/trazas/<id>")` **antes** del POST y adjunta el `trace_id` al FormData; los eventos `traza` se acumulan y se reenvían al listener de la Caja de Cristal, que así muestra el pipeline real en vez de la simulación. El evento `fin` y `onerror` cierran la fuente sin reintentos. El flujo de lote pasa `{ trazas: false }` para no abrir 60 streams.
- **Frontend: "¿Por qué este número?", gráfico cascada y simulador** (`datoCifra()` + `.why-btn[data-porque]`): cada cifra de la matemática lleva un botón `?` que abre la ficha de `datos.explicaciones` del backend (fórmula + artículos + fragmento RAG; hay fallback local por clave). `pasosCascada()`/`dibujarCascada()` dibujan el gráfico de recorrido ingreso → retención → ahorro → neto (o gasto → ahorro → costo real) y `bloqueSimulador()` monta el simulador "¿Y si…?": usa `POST /api/simular` si `backendSimulador` está activo y si no estima en local (chip "≈ estimación local").
- **RAG legal:** zero-dependency lexical search over `backend/normativa.md` (Arts. 107, 108, 241, 383, 392, 481, 484/485, 616-1, 647/648, 684, 771-2). No vector DB. Queries are tokenized, stopwords removed, and scored by IDF + keyphrase boost.
- **Parser tolerante:** `xml_parser.parsear_factura` intenta `ElementTree.fromstring` y, sólo si falla, aplica `_reparar_xml`: elimina caracteres de control, normaliza entidades HTML, escapa `&` sueltos, corrige cierres con mayúsculas distintas, auto-cierra etiquetas, descarta cierres huérfanos, envuelve múltiples raíces e inyecta prefijos `xmlns` ausentes. Si la reparación funciona, agrega una advertencia a `FacturaParseada.advertencias`, que `_auditar_factura` convierte en `PARSER_ADVERTENCIA` (severidad baja). Un XML irrecuperable sigue devolviendo `XmlMalFormadoError` (422).
- **Riesgo fiscal determinista:** `riesgo_fiscal.evaluar_riesgo_fiscal()` clasifica conceptos de spa/bienestar, turismo, entretenimiento, recreación/deporte, bienes personales y alimentación personal. Usa palabras completas (evita `spa` en `espacio`, `ocio` en `negocio`, `bar` en `barato`) e ignora el contexto de cliente («software para restaurante/hotel», «consultoría para spa») para no marcar un servicio profesional como gasto personal. Devuelve `nivel="rojo"`, `no_deducible=True`, motivos, recomendaciones y referencias (Arts. 107, 647, 648, 485, 771-2 y 684 ET). No depende del LLM.
- **Radar rojo por riesgo:** en `_analizar_comprobante`, un concepto riesgoso agrega dos alertas de severidad alta (`GASTO_SIN_CAUSALIDAD` y `SANCION_INEXACTITUD`), fuerza `es_deducible=False`, `base_deducible=0` y `ahorro_por_deduccion=0` cuando el comprobante es una compra (`rol="gasto"`), retira las referencias de retención y deja el IVA como no descontable. El `mensaje`, `resumen`, `explicacion_legal` y `calculo.referencias_legales` citan Art. 107 ET y la sanción por inexactitud. El campo `riesgo_fiscal` de la respuesta expone `{nivel, categoria, descripcion, no_deducible, motivos, recomendaciones, referencias_legales}`. Una factura riesgosa cargada con `rol="ingreso"` también devuelve `nivel="rojo"` y las dos alertas (el requisito es que el radar se encienda al cargarla); la deducción sólo se fuerza a cero en `rol="gasto"`.
- **Texto con gasto personal:** `_respuesta_informativa` aplica la misma regla si el usuario declara un gasto (p. ej. "gasté 500.000 en un spa"), fuerza el ahorro a cero y devuelve `riesgo_fiscal`. Sin gasto declarado no clasifica el mensaje como riesgo para no confundir un ingreso por servicios de spa con un gasto personal.
- **Frontend: radar de riesgo y falsos positivos.** `evaluarRiesgo()` consume `datos.riesgo_fiscal` (si `nivel === "rojo"` pinta rojo y muestra los motivos) y `PALABRAS_RIESGO` con `contienePalabra()`/`\b` para evitar falsos positivos por subcadena (`spa` en `espacio`, `ocio` en `negocio`, `ropa` en `Europa`, `bar` en `barato`). `hayGastoEnJuego` es `calculo.rol === "gasto" || monto_gasto_declarado > 0`: una factura de ingreso sin gasto declarado ya no enciende el radar por `es_deducible=false`. `resumenFiscal()` incluye el bloque "RIESGO FISCAL DETECTADO".
- **RAG reforzado:** cuando hay riesgo, `_componer_consulta()` se amplía con "gasto personal ... relación de causalidad sanción por inexactitud rechazo de costos", para que el RAG recupere Art. 107/647/648. `normativa.md` incluye una sección propia del Art. 648 ET y palabras clave de gastos personales.
- **Encoding de entrada:** `_decodificar_archivo` respeta BOM UTF-8/UTF-16 y el `encoding` declarado en el XML; si no puede, cae a `latin-1` (no a UTF-8 con reemplazo), para no corromper tildes/ñ de proveedores colombianos.
- **Pipeline latency:** the frontend simulates ~5.2 s of staged latency (`LATENCIA_SIMULADA_MS = 5200`) with a turbo curve (`TURBO_INICIO = 0.74`: la barra de la Caja de Cristal avanza despacio y sube de golpe al acercarse al cierre). The backend itself runs in milliseconds. Set `LATENCIA_SIMULADA_MS` to `0` for real-time responses. The scan flow's 1.8 s "OCR" wait is absorbed by the same budget.
- **Moneda:** `COP` by default, overridable via `MONEDA`. Amounts are formatted with `es-CO` and no decimals for COP.
- **Hojas de estilo.** `frontend/style.css` es la única hoja (se sirve con cache-buster `?v=marca-4` en `index.html`): el bloque `<style>` **en línea** que arrastraba el rediseño "cockpit" ya **no existe** en `index.html` (era una generación anterior y ganaba en el cascade, anulando reglas de `style.css`). Si aparece de nuevo, bórralo. Las tipografías cargan desde Google Fonts: Inter (texto), JetBrains Mono (cifras) y Outfit (títulos).
- **Marca (logo + wordmark).** La cabecera usa los SVG de marca, no la tipografía del `h1` ni el glifo `.ph-scales`: `.brand__icon` es un contenedor de 56 px (48 px en móvil) con placa color crema `#F6F4EE` que aloja `<img src="/static/tributum-icono-claro.svg">` al 74 %, y `.brand__texto h1` contiene `<img class="brand__wordmark" src="/static/tributum-logotipo-mayus-oscuro.svg">` (26 px de alto, 22 px en móvil) con `alt="Tributum"` — el `alt` es el nombre accesible, no se sustituye por texto visible. Los `.svg` se copian de `public/` a `frontend/` porque sólo `frontend/` está montado en `/static`; si cambia el arte, hay que recopiarlos. El icono también se declara como favicon en `index.html`.
- **Reglas de CSS que parecen inocentes y no lo son:** `.trm[hidden] { display: none; }` es imprescindible porque `.trm` define `display: inline-flex` y anularía el atributo `hidden` (el badge TRM se veía en modo local). `.alerta` debe ser **flexbox de una sola columna**: el JS mete el mensaje y el código en un único `<div>`, así que un `grid-template-columns` de dos columnas empuja el texto a la celda de 14px y lo parte palabra por palabra. `--text` tiene que ser un hex de **6 dígitos** (`#e8eef2`): con `#e8eef` (5) el valor es inválido, el color se descarta y todo el texto hereda negro. `.doc__estado` agrupa el badge de IA y el chip de estado a la derecha para que la cabecera no se fragmente en la columna estrecha.
- **Trazas SSE (`backend/trazas.py`):** el `trace_id` llega como campo de formulario (multipart) o
  en el JSON. La entrada se crea al conectar el SSE o al recibir la consulta; el buffer guarda hasta
  200 eventos y se reproduce completo al suscribirse (replay), sin duplicar los que llegan después.
  `ms` se mide desde la creación de la traza. La emisión desde el hilo del pipeline usa
  `loop.call_soon_threadsafe`; `Trazador.fin(True/False)` se emite siempre (también en errores).
  Etapas: `parseo·transcripcion·interpretacion·ocr·reconstruccion·clasificacion·rag·motor·calculo`;
  tags: `UBL·STT·NLP·OCR·LLM·RAG·TAX·OK·ERR·NET`. El stream se autolimita a 120 s y las entradas
  vencen a los 180 s.
- **Simulador (`POST /api/simular`):** no llama al LLM ni al RAG; usa `calcular_impuesto_freelance`
  con los mismos redondeos. En `rol="gasto"` la base es el `gasto` (el comprobante ES el gasto) y
  `costo_neto` es ese gasto; el frontend calcula el neto como `gasto − ahorro`. En `rol="ingreso"`
  la base es `ingreso` y `gasto` es el deducible. El ejemplo del prompt (1.320.000 para
  "honorarios") es inconsistente: el motor aplica 10 % a honorarios y 11 % a servicios técnicos.
- **Calendario (`GET|POST /api/calendario`):** la renta de personas naturales usa la **tabla oficial
  2026** de 50 fechas (`RENTA_PERSONAS_NATURALES_2026`), no una fórmula: el calendario DIAN salta
  dos días hábiles de septiembre. Retención e IVA se calculan con días hábiles y festivos de
  Colombia: el dígito `1..9` vence el `(6+d)`-ésimo día hábil del mes y el `0` el 16.º. Sólo está
  cargado 2026 (UVT 2025 = 49.799); `desde=` fija la fecha de referencia del «próximo vencimiento» para
  que las pruebas sean deterministas. `sancion_estimada` = 5 % del valor por mes, tope 100 %,
  mínimo 10 UVT (Arts. 639/641 ET); `meses=0` la deja en cero. El NIT puede llegar con dígito de
  verificación (`900123456-7`): `_normalizar_nit()` lo separa y la respuesta expone `nit` sin DV
  y `digito_verificacion`.
- **Lote (`POST /api/consultar_lote`):** acepta varios archivos en el campo `archivos` (XML o un
  ZIP) con `rol`, o un ZIP/XML como cuerpo crudo. No llama al LLM ni al RAG: usa
  `calcular_impuesto_freelance` y `_auditar_factura`. En `rol="gasto"` deduce cada compra si
  `comprobante_sustenta_gasto()` lo acepta y el radar no lo marca rojo. `alertas` son **códigos**
  (`xml_invalido`, `CALCULO_ADVERTENCIA`…), no referencias legales. Límites: 10 MB de subida,
  20 MB descomprimidos y 50 comprobantes; un XML suelto de más de 2 MB sigue respondiendo 413.
  **El frontend del demo no lo usa**: su tablero anual prefiere llamadas individuales a
  `/api/consultar_agente` (ver arriba); este endpoint queda pensado para consumo por API/scripts.
- **`explicaciones` por cifra:** `RespuestaConsulta.explicaciones` (nivel raíz) trae `base`, `iva`,
  `total`, `retencion`, `deducible`, `ahorro`, `neto`; cada una con `formula` (tomada de
  `detalle_calculo`), `articulos[{ref,texto}]` y `fragmento_rag{titulo,fuente,puntaje,texto}`. Se
  construye en `_construir_explicaciones()` para facturas y consultas de texto. El frontend usa su
  fallback local si falta alguna clave.
- **Límite de tamaño:** un XML de más de `MAX_XML_MB` (2 MB) responde **413** con
  `codigo="archivo_demasiado_grande"` (Problem Details), tanto por `UploadFile.size` antes de leer
  como tras decodificar. Las cargas por lote (3 XML en paralelo, sin `trace_id`) no comparten estado:
  el motor y el RAG son de sólo lectura y el bus de trazas está aislado por `trace_id`.
- **CORS:** the backend allows `*` origins. Open for the demo; restrict for production.
- **Lanzador `iniciar.sh`:** menú (local/IA) o argumentos `local`/`ia`. Exporta `USAR_LLM` antes de `exec uvicorn`; como `load_dotenv()` no sobreescribe variables de entorno, la elección gana sobre `.env`. Por defecto bindea `127.0.0.1` (sólo localhost) y **no lee `HOST` de `.env`**; para exponer en la red hay que exportar `HOST=0.0.0.0` a propósito. **Al arrancar libera el puerto:** lista los PIDs con `ss -ltnpH "sport = :PORT"`, incluye el padre `--reload`, filtra con `ps -o args=` los que contienen `uvicorn` y los termina con SIGTERM (espera 5 s) y luego SIGKILL; nunca usa `pkill -f`, que mata la shell invocadora. Si el ocupante **no** es uvicorn, no lo toca y sale con el PID. `--libre` (o `libre`/`sin-matar`) falla en vez de matar. Las listas de PIDs llevan `|| true` para no morir con `set -e` cuando `ss` no devuelve coincidencias.
- **Never** kill the server with `pkill -f "uvicorn main:app"` — the pattern matches the invoking shell. Identify it by port: `ss -ltnpH "sport = :8000"` and `kill <pid>`.

## Directory ownership

| Directory | Owner / Purpose |
|---|---|
| `backend/` | Python package — all logic, FastAPI app, models, parsing, calculations, `normativa.md` |
| `backend/tests/` | Pruebas de regresión en cuatro archivos: `test_xml_y_riesgo.py` (parser tolerante + riesgo fiscal), `test_trazas_simulador.py` (salud, simulador, explicaciones, límite 413, trazas SSE), `test_calendario_lote.py` (calendario DIAN y lote) y `test_exportar_renta.py` (Excel en memoria: dos hojas, estilos, alias y 400 con historial vacío). |
| `frontend/` | Static frontend — `index.html`, `style.css`, `script.js`, `ejemplo_factura_ubl.xml` (copia servida en `/static`, la usa el chip 🧾), `tributum-icono-claro.svg` y `tributum-logotipo-mayus-oscuro.svg` (marca: copias servidas desde `/static`; el original vive en `public/`, que **no** está montado). **Restos sin uso**: `index.html.bak`, `style.css.bak`, `script.js.bak` y `_diag.html` (respaldos del rediseño; borrarlos no rompe nada). |
| `ejemplos/` | Example files (`factura_ubl_dian.xml` — 8.000.000 base + 19% IVA, NIT/CUFE valid; `factura_spa.xml` y `factura_riesgosa.xml` — gasto personal de alto riesgo, concepto de spa/bienestar; `factura_spa_variante.xml` — mismo comprobante con etiquetas rotas para probar la reparación; `Factura.jpeg` — foto de recibo para el escáner simulado) |
| `docs/` | `SRS_TRIBUTUN.md` — Especificación de Requisitos de Software (visión, requisitos funcionales, marco legal). |
| `notas` | Bloc de ideas sueltas del dueño (p. ej. integrar más del estatuto tributario, información exógena). No es código. |
| `venv/` | Python virtual environment |
| `iniciar.sh` | Lanzador de la raíz: menú local/IA, bind localhost por defecto, libera el puerto matando el uvicorn anterior por PID y lanza `uvicorn`. `--libre` desactiva el kill. |
| `.env` | Runtime configuration (never commit real keys) |
| `requirements.txt` | Pinned deps: `fastapi`, `uvicorn`, `python-dotenv`, `python-multipart`, `google-genai`, `groq`, `openpyxl` |

## Missing / TODO

- La suite vive en `backend/tests/` y corre con `unittest`; `pytest` es opcional (`requirements-dev.txt`).
- No CI/CD or GitHub Actions configured.
- No Dockerfile or deployment scripts.
- `GEMINI_API_KEY` (directo) y `OPENROUTER_API_KEY` (respaldo) deben estar configuradas para la cadena completa; `GROQ_API_KEY` sólo hace falta para audio. Sin claves, la app degrada al analizador local (Gemini → OpenRouter → local).
- The receipt scanner is simulated on the client. Making it real would need a vision call (Gemini Vision can read images with the existing key) plus an image branch in `_extraer_entrada`.
- The audio chip (🎙️) runs a **real** Groq Whisper transcription only if a voice note is dropped at `frontend/nota_de_voz_demo.mp3` (served as `/static/nota_de_voz_demo.mp3`); otherwise it sends `TRANSCRIPCION_DEMO` and forces the voice stages. No TTS is installed, so a genuine demo note must be recorded by hand.
- El panel fiscal (`#panel_derecho`) ya está cableado al backend (`pintarPanelFiscal()`), pero sus celdas son `hidden` hasta el primer cálculo: al recargar la página no se ven cifras. Para la demo basta con enviar una consulta con cifras.
- Los ids **decorativos** del composer: `#archivo_texto`, `#escanear_texto` y `#grabar_texto` **volveron** a `index.html` (como `span.file__texto`/`.sr-only`); `#grabar_send*` y `#cancelar` siguen fuera del HTML y `script.js` los tolera con guardas. Si se re-agregan, vuelven a funcionar sin tocar el JS.
- The frontend calendar duplicates the DIAN 2026 tables of `backend/calendario.py` inside `script.js` (`CAL_RENTA_2026`…): any calendar change must be replicated in **both** places (there are no JS tests).
- `/api/consultar_lote` existe en el backend pero el tablero anual del frontend no lo consume; si algún cliente externo lo usa, mantener su contrato (`alertas` = códigos) estable.
- The TRM is a hardcoded constant; a live source would need a backend endpoint or a public API call with a fallback.
