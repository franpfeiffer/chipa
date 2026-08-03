# CLAUDE.md — Proyecto Chipa

## Qué es esto

Chipa es la **fuente única de verdad técnica** de una empresa de hardware (retail de componentes, notebooks e insumos en Argentina). Es un agente de IA **local** (Ollama + Qwen3) conectado por **MCP** a herramientas controladas, que genera fichas técnicas de productos verificadas contra fuentes confiables. Reemplaza un flujo anterior basado en Gemini + prompt gigante que alucinaba datos, rompía formatos y no verificaba SKUs.

**Estado actual: demo funcional CONGELADA para presentación a gerencia** (se pide aprobar ~US$ 5.000 de hardware dedicado). Hasta que la presentación pase: arreglar bugs sí, features nuevas solo si se piden explícitamente.

## Principios de diseño INNEGOCIABLES

Estos principios son la razón de ser del proyecto. Ningún cambio puede violarlos:

1. **El modelo NUNCA responde specs de memoria.** Todo dato técnico sale de las tools del MCP. Si ninguna fuente lo confirma → "NO VERIFICADO". Dato ausente en la fuente → "N/D". Jamás inventar.
2. **Extracción solo desde texto devuelto por tools.** El fetch web está restringido a dominios whitelisted (`server/fuentes.json`).
3. **Validación determinista antes de entregar**: toda ficha pasa por `validar_atributos` (JSON Schema por categoría).
4. **El conocimiento vive en archivos editables/versionables, no en el modelo ni en prompts**: moldes, schemas, whitelist, equivalencias. Si se cambia de modelo de IA, el conocimiento queda.
5. **Aprendizaje con humano en el loop**: el modelo PROPONE (equivalencias nuevas), un humano APRUEBA (`tools/revisar_equivalencias.py`). Nada escrito por el modelo se vuelve "verdad" sin revisión. No automatizar la aprobación.
6. **El ejemplo del molde es de OTRO producto**: solo referencia de formato, jamás presentarlo como datos del producto pedido.

## Cómo correr

```bash
source .venv/bin/activate          # macOS (MacBook Air M5, 24 GB)
DEMO_MODEL=qwen3:14b python client/chat.py            # chat conversacional
DEMO_MODEL=qwen3:14b python client/pipeline.py data/skus_demo.csv   # batch CSV → Markdown
```

Variables de entorno:
- `DEMO_MODEL`: modelo de Ollama (default `qwen3:14b`; alternativas `qwen3:30b-a3b`, `qwen3:4b`)
- `DEMO_THINK`: `0` sin razonamiento (default) · `1` razona SOLO en el primer turno (planificación) · `full` en todos
- `DEMO_CTX`: ventana de contexto (default `16384`; NO bajar de eso sin razón: el default de Ollama de 4096 truncaba y causaba errores graves)
- `ICECAT_USER`: username de Open Icecat (API gratuita). **Aún sin configurar** — el usuario está por registrarse en icecat.biz. Sin la variable, `buscar_icecat` degrada con gracia.

Opciones de inferencia fijas en `client/agente.py`: `temperature: 0.2` (extracción, no creatividad), `keep_alive: "15m"`.

## Estructura

```
server/
  mcp_server.py            Servidor MCP (fastmcp 3.x, stdio). 9 tools.
  moldes.json              18 categorías: atributos, ejemplo, reglas (16 del CSV de la empresa + notebooks + insumos)
  schemas/                 JSON Schema por categoría (nombre de archivo: espacios → guiones bajos)
  fuentes.json             Whitelist de dominios + config
  equivalencias.json       Diccionario de mapeo semántico (términos de fuentes → atributos nuestros) + alias de categorías
  equivalencias_pendientes.json   Propuestas del modelo esperando aprobación humana
  cache/                   269+ fichas verificadas (JSON por SKU). ES LA BASE DE DATOS. No borrar masivamente.
client/
  agente.py                Loop modelo↔MCP (ollama.chat con tools). SYSTEM prompt vive acá.
  chat.py                  REPL conversacional (verbose=False → indicador ⚙ discreto)
  pipeline.py              Batch: CSV de SKUs → tablas Markdown validadas (lectura de CSV tolerante: BOM, ; o ,, alias de columnas)
tools/
  convertir_bd.py          CSV de moldes de la empresa → moldes.json + schemas (regenera TODO el archivo)
  importar_productos.py    CSVs de datos de productos → cache verificado + molde de la categoría (merge, no pisa)
  revisar_equivalencias.py CLI de aprobación humana de equivalencias propuestas
```

## Las 9 tools del MCP

`listar_categorias` · `obtener_molde` (fuzzy: tolera variaciones/alias/acentos; inyecta equivalencias y advertencia sobre el ejemplo) · `buscar_ficha` (cache: exacto → parcial → sugerir búsqueda externa) · `listar_skus` · `buscar_web` (DuckDuckGo HTML, filtra a dominios whitelisted) · `fetch_fuente` (httpx con UA de navegador; fallback automático a `curl_cffi impersonate="chrome"` ante 403/bloqueo anti-bot; avisa si la página devuelve <300 chars = JavaScript) · `buscar_icecat` (API Open Icecat por marca+MPN; requiere ICECAT_USER) · `validar_atributos` (JSON Schema; misma resolución fuzzy de categoría que los moldes) · `guardar_ficha_verificada` (persiste al cache; solo dominios whitelisted) · `proponer_equivalencia` (registra mapeo pendiente con evidencia, deduplica).

Orden de fuentes que sigue el agente: **cache interno → Icecat → buscar_web + fetch_fuente**. Cache primero SIEMPRE (acepta fragmentos: "5600X" matchea "100-100000065BOX").

## Bugs ya arreglados — NO REGRESIONAR

- Schemas se buscan con espacios→guiones bajos y fallback a espacios (bug: "placas de video" no encontraba `placas_de_video.json`).
- Acentos normalizados en resolución de categorías y atributos (`_sin_acentos`, `_canonizar_atributo`): el molde dice "Frecuencia Máxima", el modelo escribe "Frecuencia Maxima" — deben matchear.
- El modelo presentaba el EJEMPLO del molde como respuesta (mostró un i9 cuando pidieron un i7) → campo "ATENCION" en el molde + regla en SYSTEM.
- Placeholders "(completar)" eliminados de moldes (se filtraban a las respuestas).
- Modelo "anunciaba" tools sin ejecutarlas ("voy a buscar...") → regla en SYSTEM: ejecutar en el mismo turno.
- Banner de fastmcp: se apaga con `mcp.run(show_banner=False)` + logging ERROR (las env vars FASTMCP_* NO funcionan en fastmcp 3.4.x).
- `num_ctx` default de Ollama (4096) truncaba contexto silenciosamente → fijado 16384.

## Limitaciones conocidas (no son bugs)

- **amd.com**: las specs se renderizan 100% por JavaScript; el HTML no las contiene NI en JSON embebido (verificado). Scraping simple imposible → el dato queda N/D honesto. Solución real: Icecat API.
- **techpowerup.com**: bloquea IPs de datacenter incluso con curl_cffi; desde IP residencial suele pasar.
- **intel.com/ark**: protección Akamai; el fallback curl_cffi la pasa (verificado con el 14700KF).
- Schemas de las 16 categorías de la empresa validan solo **completitud** (todos los campos, string no vacío). Los patterns finos por campo (unidades, formatos) están solo en los 2 schemas artesanales originales. Refinar categoría por categoría es trabajo pendiente de fase 2, con el equipo priorizando campos críticos.
- Modelo 14B: ejecutor confiable de 2-4 pasos; puede fallar en cadenas largas o superlativos ("el último procesador"). Es esperado; el salto de calidad viene con `qwen3:30b-a3b` o hardware dedicado.
- El "SKU" que la empresa usa es el código de caja/MPN del fabricante (ej: BX8071514700KF); el modelo a veces usa el nombre de modelo como SKU si el usuario no lo da — en ese caso pone N/D y pide el SKU comercial.

## Convenciones

- Respuestas del bot: **español**, tono cálido y directo (rioplatense suave). Fichas en chat: **lista vertical "Atributo: valor" en el orden del molde**, nunca tablas markdown anchas (no se leen en terminal). Citar fuente al final.
- Strings/keys en código y JSON de conocimiento: sin acentos cuando se comparan programáticamente (la canonización cubre el resto).
- Los archivos de conocimiento (`moldes.json`, `equivalencias.json`, `fuentes.json`, schemas) los edita también gente no técnica: mantener JSON legible, con indent=2 y ensure_ascii=False.
- Testear tools sin Ollama usando `fastmcp.Client("server/mcp_server.py")` directo (patrón usado en todo el desarrollo).

