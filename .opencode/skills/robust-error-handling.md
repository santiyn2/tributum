---
name: robust-error-handling
description: Exige y valida el control estructurado de excepciones, tipos de error explícitos y registros (logging) adecuados en el código.
---

# Skill: Manejo Estructurado de Errores y Logging

## Reglas Obligatorias de Código

1. **Sin Bloques Silenciosos:**
   - Queda estrictamente prohibido usar bloques `try/catch` vacíos o que solo impriman con `console.log` / `print` sin gestionar el error.

2. **Excepciones y Tipos de Error Explícitos:**
   - Captura y lanza errores específicos del dominio o módulo en lugar de clases genéricas (`Error` o `Exception`).
   - Define mensajes claros que incluyan el contexto de la falla (parámetros involucrados, ID de recurso, etc.) sin exponer datos sensibles.

3. **Uso de Logger Centralizado:**
   - Reemplaza cualquier salida simple por consola por el servicio de *Logging* del proyecto (ej. `winston`, `pino`, `logback`, `logging` de Python).
   - Utiliza los niveles adecuados:
     - `error`: Fallas que interrumpe la ejecución o rompen un flujo.
     - `warn`: Comportamientos inesperados recuperables o degradaciones.
     - `info`: Eventos relevantes del ciclo de vida de la aplicación.
     - `debug`: Información detallada de diagnóstico.

4. **Trazabilidad y Respuestas de API:**
   - En APIs/servicios, mapea las excepciones a respuestas de error estructuradas (ej. RFC 7807 / Problem Details) con códigos HTTP acordes (4xx/5xx).
   - Nunca expongas trazas del sistema (*stack traces*) ni datos internos de la infraestructura hacia el cliente final.
