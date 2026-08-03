# Chipa — Fuente única de verdad técnica (MCP + modelo local)

Prueba de concepto de la arquitectura propuesta: un **servidor MCP** que actúa
como única fuente de datos técnicos (cache verificado + fetch restringido a
dominios whitelisted + validación por JSON Schema), y un **modelo open source
local** que solo extrae y formatea. El modelo nunca responde specs de memoria:
si la fuente no lo confirma, el SKU sale como **NO VERIFICADO**.

La misma arquitectura escala sin cambios de código: hoy Qwen3-8B en una
notebook, mañana Qwen3-32B en un DGX Spark (solo cambia `DEMO_MODEL` y el
host de Ollama).

## Estructura

```
server/
  mcp_server.py     Servidor MCP (fastmcp, stdio)
  moldes.json       Moldes por categoría (atributos, ejemplo, reglas)
  schemas/          JSON Schema por categoría (validación determinista)
  fuentes.json      Whitelist de dominios y búsquedas sugeridas
  cache/            Fichas verificadas (la "base de datos" incremental)
client/
  agente.py         Loop modelo <-> tools MCP
  pipeline.py       Batch: CSV de SKUs -> tabla Markdown validada
  chat.py           Demo conversacional por consola (futuro bot Telegram)
data/skus_demo.csv  4 SKUs de prueba (incluye uno falso, a propósito)
tools/convertir_bd.py  Base de conocimiento (CSV empresa) -> moldes + schemas
```

## Setup (Windows/Linux/Mac, 16 GB RAM alcanza)

1. Instalar [Ollama](https://ollama.com) y bajar el modelo:

   ```bash
   ollama pull qwen3:8b        # ~5 GB. Si va muy lento: ollama pull qwen3:4b
   ```

2. Dependencias Python (3.10+):

   ```bash
   pip install -r requirements.txt
   ```

3. Correr la demo batch:

   ```bash
   python client/pipeline.py data/skus_demo.csv
   # resultado en outputs/resultado.md
   ```

4. Correr la demo conversacional:

   ```bash
   python client/chat.py
   ```

   Para usar otro modelo: `DEMO_MODEL=qwen3:4b python client/chat.py`

## Guión sugerido para la presentación (10 min)

1. **El problema** (2 min): mostrar la tabla de dificultades del enfoque
   actual con Gemini (alucinaciones, formato inconsistente, SKUs no
   verificables, límites de lote).
2. **Batch** (3 min): correr `pipeline.py`. Señalar que el cuarto SKU es
   inventado y el sistema lo reporta **NO VERIFICADO** en vez de inventar
   specs. Ese es el momento clave de la venta.
3. **Validación** (2 min): abrir `outputs/resultado.md` y un schema. Explicar
   que el formato ya no depende del "criterio" del modelo: si la fila no
   valida, el agente la corrige solo antes de entregarla.
4. **Conversacional** (2 min): `chat.py`, preguntar por un SKU. Explicar que
   este mismo cerebro se conecta a Telegram en una tarde.
5. **Escala** (1 min): "esto corre en mi notebook con un modelo de 8B. Con el
   DGX Spark corre un modelo 4x más grande, 10x más rápido, con el mismo
   código. El presupuesto compra velocidad y calidad, no otra arquitectura."

## Bonus: conectar el MCP a Claude Desktop

El mismo servidor sirve para demostrar que es estándar/portable. En
`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "chipa": {
      "command": "python",
      "args": ["C:/ruta/completa/a/demo-skus/server/mcp_server.py"]
    }
  }
}
```

## Notas

- El fetch en vivo (`fetch_fuente`) solo acepta dominios de
  `server/fuentes.json`. Agregar fuentes = editar ese archivo.
- `guardar_ficha_verificada` va llenando `server/cache/`: cada SKU consultado
  una vez queda determinista para siempre (el embrión de la "base de datos de
  productos propia" del roadmap).
- Nueva categoría = agregar molde en `moldes.json` + schema en `schemas/`.
  Sin tocar prompts gigantes.
- En redes corporativas con proxy SSL, si `fetch_fuente` da error de
  certificado: `pip install truststore` y agregar al inicio de
  `mcp_server.py`: `import truststore; truststore.inject_into_ssl()`.
- Qwen3 en CPU DDR4 genera ~4-6 tokens/seg. Para la demo, anticipar la
  lentitud como argumento: "esto es lo que compra el hardware".

## Actualizar la base de conocimiento

Cuando el equipo agregue o cambie categorías/atributos en su CSV maestro:

```bash
python tools/convertir_bd.py "ruta/al/BD - ATRIBUTOS - COMPONENTES.csv"
```

Regenera `server/moldes.json` y todos los schemas automáticamente. Ese era
uno de los dolores del enfoque anterior (mantenimiento manual del prompt):
acá la base de conocimiento vive en el CSV de la empresa, no en el código.
