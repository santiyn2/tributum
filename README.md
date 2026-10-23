# Tributum — Agente Tributario Colombia

Tributum analiza facturas electrónicas DIAN (UBL 2.1), consultas escritas y notas de voz para estimar retenciones, deducciones y ahorro fiscal. **La aritmética es determinista**: la IA sólo interpreta el lenguaje; nunca calcula los impuestos.

> Herramienta de apoyo y estimación. No sustituye la asesoría de un contador público.

## Funcionalidades

- **Facturas DIAN**: parser UBL 2.1 + XML genérico, con reparación tolerante de etiquetas, entidades y prefijos rotos.
- **Consultas en texto**: detecta cifras como “8 millones” o “2.000.000” y devuelve el desglose completo.
- **Notas de voz**: transcripción con Groq Whisper.
- **Motor determinista**: retención 10% (honorarios) / 11% (servicios técnicos), ahorro por deducción al 35%, régimen de exportación de servicios exento de IVA.
- **Radar de riesgo fiscal**: detecta gastos personales o de entretenimiento (spa, turismo, recreación) y cita Arts. 107, 647 y 648 ET.
- **Extras**: simulador “¿Y si…?”, trazas SSE del pipeline, carga por lote, exportación de la renta a Excel y calendario DIAN 2026 por NIT.
- **Frontend estático** servido por el mismo backend.

## Inicio rápido

Requisitos: Python 3.13+ y un navegador.

```bash
git clone <URL_DEL_REPO>
cd agente_tributario

python3 -m venv venv
./venv/bin/pip install -r requirements.txt

cp .env.example .env
# Edita .env y agrega tus claves si quieres usar IA.
# Sin claves, el modo local determinista funciona igual.

./iniciar.sh
```

El lanzador muestra un menú:

```text
1) Motor determinista local (sin IA)
2) IA (Gemini → OpenRouter → local)
3) Salir
```

También puedes arrancar directo:

```bash
./iniciar.sh local    # USAR_LLM=false
./iniciar.sh ia       # USAR_LLM=true
PORT=8001 ./iniciar.sh local
```

Por defecto escucha **sólo en localhost**: `http://localhost:8000`. Para exponerlo en la red de forma explícita:

```bash
HOST=0.0.0.0 ./iniciar.sh local
```

## API

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/api/consultar_agente` | Consulta principal: XML, texto o audio. |
| `GET` | `/api/salud` | Health check y capacidades (`trazas`, `simulador`). |
| `GET` | `/api/trazas/{trace_id}` | Traza del pipeline en vivo por SSE. |
| `POST` | `/api/simular` | Cálculo rápido sin LLM ni RAG. |
| `POST` | `/api/consultar_lote` | Agrega varios comprobantes (XML/ZIP). |
| `POST` | `/api/exportar_renta` | Genera un `.xlsx` con el resumen de renta. |
| `GET`/`POST` | `/api/calendario` | Vencimientos DIAN 2026 por NIT y sanción estimada. |
| `GET` | `/` | Frontend. |

Ejemplo:

```bash
curl -X POST http://localhost:8000/api/consultar_agente \
  -H "Content-Type: application/json" \
  -d '{"mensaje":"facturé 8000000 y compré equipos por 2000000"}'
```

## Variables de entorno

Copia `.env.example` a `.env`. **`.env` está en `.gitignore` y nunca debe subirse.**

| Variable | Default | Uso |
|---|---|---|
| `HOST` | `127.0.0.1` | Interfaz de escucha. |
| `PORT` | `8000` | Puerto. |
| `USAR_LLM` | `false` | `true` activa Gemini directo → Gemini vía OpenRouter → local. |
| `GEMINI_API_KEY` | — | Cerebro principal: Gemini directo con `google-genai` (opcional). |
| `GEMINI_MODEL` | `gemini-flash-latest` | Modelo de Gemini directo. |
| `OPENROUTER_API_KEY` | — | Respaldo: Gemini vía OpenRouter (clave `sk-or-v1-…`, opcional). |
| `OPENROUTER_MODEL` | `google/gemini-2.5-flash` | Modelo de Gemini servido por OpenRouter. |
| `GROQ_API_KEY` | — | Sólo transcripción de voz con Whisper (opcional). |
| `MONEDA` | `COP` | Moneda de los cálculos. |
| `MAX_XML_MB` | `2` | Tamaño máximo del XML. |

## Pruebas

```bash
USAR_LLM=false ./venv/bin/python -m unittest discover -s backend/tests -v
```

La suite usa `unittest` + `fastapi.testclient`; no requiere `pytest`.

## Estructura

```text
backend/    FastAPI, parser XML, motor tributario, RAG, riesgo, Excel, calendario
frontend/   HTML, CSS y JavaScript estáticos
ejemplos/   Facturas XML de ejemplo (válida, riesgosa, exportación)
docs/       Especificación de requisitos (SRS)
iniciar.sh  Lanzador con selección de motor y bind localhost
AGENTS.md   Arquitectura y convenciones detalladas del proyecto
```

## Aviso legal

Los valores y referencias legales son estimaciones de apoyo basadas en el Estatuto Tributario colombiano. Verifica siempre con un contador público y con la normativa vigente antes de declarar o pagar impuestos.
