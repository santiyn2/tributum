#!/usr/bin/env bash
# Tributum — lanzador con selección de motor y bind local.
#
# Uso:
#   ./iniciar.sh                  # menú: motor + bind
#   ./iniciar.sh local            # motor determinista local (USAR_LLM=false)
#   ./iniciar.sh ia               # IA con failover (USAR_LLM=true)
#   ./iniciar.sh local wifi       # local + bind 0.0.0.0 (red)
#   ./iniciar.sh ia localhost     # IA + bind 127.0.0.1 (solo local)
#   ./iniciar.sh --libre [modo] [bind]  # no mata el servidor anterior
#   PORT=8001 ./iniciar.sh local
#   HOST=0.0.0.0 ./iniciar.sh local  # opcional: exponer en la red (gana sobre menú)
#
# Por defecto escucha sólo en localhost (127.0.0.1). No lee HOST de .env para
# que un HOST=0.0.0.0 olvidado no exponga el servidor en la red.
#
# La elección se exporta como USAR_LLM y gana sobre .env (load_dotenv() no
# sobreescribe variables de entorno).
#
# Al arrancar libera el puerto: si lo ocupa un uvicorn anterior, lo termina por
# PID con SIGTERM y, si hace falta, SIGKILL. Nunca usa pkill -f. Si el ocupante
# no es uvicorn, no lo toca y sale con un aviso. --libre desactiva el kill.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$RAIZ"

VENV="$RAIZ/venv"
UVICORN="$VENV/bin/uvicorn"

leer_env() {
  local variable="$1" linea valor
  [[ -f "$RAIZ/.env" ]] || return 1
  linea="$(grep -E "^[[:space:]]*${variable}[[:space:]]*=" "$RAIZ/.env" | tail -n 1 || true)"
  [[ -n "$linea" ]] || return 1
  valor="${linea#*=}"
  valor="${valor%%#*}"
  printf '%s' "$valor" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^["'\'']//' -e 's/["'\'']$//'
}

# Localhost por defecto. HOST=0.0.0.0 sólo si se exporta a propósito.
HOST="${HOST:-127.0.0.1}"
PORT="${PORT:-$(leer_env PORT || true)}"
PORT="${PORT:-8000}"

MODO_LIBRE=0
MODO=""

if [[ ! -x "$UVICORN" ]] || ! "$UVICORN" --version >/dev/null 2>&1; then
  printf 'El entorno virtual está roto o incompleto (%s).\n' "$VENV" >&2
  printf 'Recrea el entorno:\n' >&2
  printf '  rm -rf venv && python3 -m venv venv && ./venv/bin/pip install -r requirements.txt\n' >&2
  exit 1
fi

tiene_clave() {
  local variable="$1"
  if [[ -n "${!variable:-}" ]]; then
    return 0
  fi
  [[ -f "$RAIZ/.env" ]] && grep -Eq "^[[:space:]]*${variable}[[:space:]]*=[[:space:]]*[^[:space:]#]+" "$RAIZ/.env"
}

mostrar_claves() {
  local gemini="no" openrouter="no" groq="no"
  if tiene_clave GEMINI_API_KEY; then gemini="sí"; fi
  if tiene_clave OPENROUTER_API_KEY; then openrouter="sí"; fi
  if tiene_clave GROQ_API_KEY; then groq="sí"; fi
  printf '  Claves detectadas: Gemini=%s · OpenRouter=%s · Groq Whisper=%s\n' "$gemini" "$openrouter" "$groq"
}

elegir_modo() {
  local opcion
  printf '\n'
  printf '==============================================\n'
  printf '  Tributum — Agente Tributario\n'
  printf '==============================================\n'
  printf '  1) Motor determinista local (sin IA)\n'
  printf '  2) IA (Gemini → OpenRouter → local)\n'
  printf '  3) Salir\n'
  printf '==============================================\n'
  mostrar_claves
  printf '\nElige una opción [1-3]: '
  read -r opcion || true
  case "$opcion" in
    1|local|sin-ia|determinista) MODO="local" ;;
    2|ia|con-ia) MODO="ia" ;;
    3|salir|q) printf 'Hasta luego.\n'; exit 0 ;;
    *) printf 'Opción no válida: %s\n' "$opcion" >&2; exit 2 ;;
  esac
}

elegir_bind() {
  local opcion
  printf '\n¿Dónde escuchar?\n'
  printf '  1) Solo este equipo (localhost / 127.0.0.1)\n'
  printf '  2) Red local / Wi-Fi (0.0.0.0 — accesible desde otros dispositivos)\n'
  printf 'Elige [1-2]: '
  read -r opcion || true
  case "$opcion" in
    1|local|localhost) HOST="127.0.0.1" ;;
    2|wifi|red|0.0.0.0) HOST="0.0.0.0" ;;
    *) printf 'Opción no válida: %s\n' "$opcion" >&2; exit 2 ;;
  esac
  export HOST
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help|ayuda)
      awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
      exit 0
      ;;
    --libre|libre|sin-matar)
      MODO_LIBRE=1
      ;;
    --host)
      shift
      case "${1:-}" in
        0.0.0.0|wifi|red) HOST="0.0.0.0" ;;
        127.0.0.1|localhost|local) HOST="127.0.0.1" ;;
        *) printf 'Host no válido: %s\n' "${1:-}" >&2; exit 2 ;;
      esac
      export HOST
      HOST_ARG=1
      ;;
    local|sin-ia|determinista|1)
      MODO="local"
      ;;
    ia|con-ia|2)
      MODO="ia"
      ;;
    wifi|red|0.0.0.0)
      HOST="0.0.0.0"
      export HOST
      HOST_ARG=1
      ;;
    localhost|local-bind|127.0.0.1)
      HOST="127.0.0.1"
      export HOST
      HOST_ARG=1
      ;;
    *)
      printf 'Opción no reconocida: %s\n' "$1" >&2
      printf 'Usa: ./iniciar.sh [local|ia] [wifi|localhost] [--libre] [--host 0.0.0.0]\n' >&2
      exit 2
      ;;
  esac
  shift
done

# Marca para saber si entramos en modo interactivo (sin argumentos de modo).
INTERACTIVO=0
if [[ -z "$MODO" ]]; then
  INTERACTIVO=1
  elegir_modo
fi

# Bind: si no vino por variable de entorno ni por argumento (--host, wifi, localhost),
# y estamos en modo interactivo, preguntar.
# Nota: HOST ya puede venir exportado del entorno del shell (gana sobre todo).
if [[ "$INTERACTIVO" -eq 1 && -z "${HOST_ARG:-}" ]]; then
  elegir_bind
else
  # Valor por defecto si no se especificó nada (ni env, ni arg, ni menú)
  HOST="${HOST:-127.0.0.1}"
fi
export HOST

if [[ "$MODO" == "ia" ]]; then
  USAR_LLM="true"
else
  USAR_LLM="false"
fi
export USAR_LLM

if [[ "$USAR_LLM" == "true" ]] && ! tiene_clave GEMINI_API_KEY && ! tiene_clave OPENROUTER_API_KEY; then
  printf '\nAviso: no detecté claves de IA (Gemini/OpenRouter). El backend usará el analizador local.\n' >&2
fi

puerto_libre() {
  ! (command -v ss >/dev/null 2>&1 && ss -ltnH "sport = :${PORT}" 2>/dev/null | grep -q .)
}

pids_en_puerto() {
  # Sin `|| true` moriría con set -e cuando ss no encuentra coincidencias.
  ss -ltnpH "sport = :${PORT}" 2>/dev/null | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -un || true
}

pids_uvicorn_en_puerto() {
  # Incluye el proceso que escucha y, si existe, su padre reloader de uvicorn.
  # Matar sólo al hijo haría que --reload lo levantara otra vez.
  local pid args ppid p_args
  for pid in $(pids_en_puerto); do
    args="$(ps -o args= -p "$pid" 2>/dev/null || true)"
    if [[ "$args" == *uvicorn* ]]; then
      printf '%s\n' "$pid"
      ppid="$(ps -o ppid= -p "$pid" 2>/dev/null | tr -d ' ' || true)"
      if [[ -n "$ppid" ]]; then
        p_args="$(ps -o args= -p "$ppid" 2>/dev/null || true)"
        if [[ "$p_args" == *uvicorn* ]]; then
          printf '%s\n' "$ppid"
        fi
      fi
    fi
  done | sort -un
}

liberar_puerto() {
  puerto_libre && return 0

  if [[ "$MODO_LIBRE" -eq 1 ]]; then
    printf '\nEl puerto %s ya está ocupado (--libre: no se mata nada).\n' "$PORT" >&2
    printf 'Detén el servidor actual o usa otro puerto, por ejemplo:\n' >&2
    printf '  PORT=8001 ./iniciar.sh\n' >&2
    printf 'Para identificar el proceso: ss -ltnpH "sport = :%s"\n' "$PORT" >&2
    exit 1
  fi

  local pids pids_txt intento
  pids="$(pids_uvicorn_en_puerto)"

  if [[ -z "$pids" ]]; then
    pids_txt="$(pids_en_puerto | tr '\n' ' ')"
    pids_txt="${pids_txt% }"
    if [[ -z "$pids_txt" ]]; then
      printf '\nEl puerto %s está ocupado, pero no pude identificar el PID.\n' "$PORT" >&2
      printf 'Revísalo con: ss -ltnpH "sport = :%s"\n' "$PORT" >&2
    else
      printf '\nEl puerto %s está ocupado por un proceso que NO es uvicorn (PID: %s).\n' "$PORT" "$pids_txt" >&2
      printf 'No lo toco por seguridad. Revísalo con: ps -o pid,args -p %s\n' "${pids_txt%% *}" >&2
    fi
    printf 'O arranca en otro puerto: PORT=8001 ./iniciar.sh\n' >&2
    exit 1
  fi

  pids_txt="$(printf '%s\n' "$pids" | tr '\n' ' ')"
  pids_txt="${pids_txt% }"
  printf 'Puerto %s ocupado por un servidor anterior (PID %s); liberando…\n' "$PORT" "$pids_txt"

  # shellcheck disable=SC2086
  kill $pids 2>/dev/null || true
  for ((intento = 0; intento < 10; intento++)); do
    if puerto_libre; then
      printf 'Puerto liberado.\n'
      return 0
    fi
    sleep 0.5
  done

  pids="$(pids_en_puerto)"
  if [[ -n "$pids" ]]; then
    pids_txt="$(printf '%s\n' "$pids" | tr '\n' ' ')"
    pids_txt="${pids_txt% }"
    printf 'No respondió a SIGTERM; forzando el cierre (SIGKILL) a: %s\n' "$pids_txt"
    # shellcheck disable=SC2086
    kill -9 $pids 2>/dev/null || true
    sleep 1
  fi

  if ! puerto_libre; then
    printf 'No pude liberar el puerto %s. Mátalo a mano: ss -ltnpH "sport = :%s"\n' "$PORT" "$PORT" >&2
    exit 1
  fi
  printf 'Puerto liberado.\n'
}

liberar_puerto

if [[ "$MODO" == "ia" ]]; then
  printf '\nModo: IA con failover (USAR_LLM=true)\n'
else
  printf '\nModo: motor determinista local (USAR_LLM=false · sin IA)\n'
fi
printf 'Servidor: http://localhost:%s  (bind %s:%s)\n' "$PORT" "$HOST" "$PORT"
if [[ "$HOST" == "127.0.0.1" || "$HOST" == "localhost" ]]; then
  printf 'Acceso sólo desde este equipo (localhost).\n'
else
  printf 'Aviso: bind %s; el servidor será accesible desde la red.\n' "$HOST"
fi
printf 'Detén con Ctrl+C (el próximo ./iniciar.sh lo libera solo).\n\n'

exec "$UVICORN" backend.main:app --reload --host "$HOST" --port "$PORT"
