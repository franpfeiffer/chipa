# Chipa — a single source of technical truth (MCP + local LLM)

Chipa generates verified product spec sheets for hardware retail. It runs a
**local open-source model** (Ollama + Qwen3) wired through **MCP** to a set of
controlled tools. The model never answers specs from memory: every technical
value comes from a tool, and if no source confirms it, the SKU comes back as
**NO VERIFICADO** instead of a plausible-looking guess.

It replaces an earlier workflow built on a hosted model plus one giant prompt,
which hallucinated values, drifted from the required format, and could not
verify a SKU.

## Non-negotiable design principles

These are the reason the project exists. No change may violate them:

1. **The model never answers specs from memory.** Every technical value comes
   from an MCP tool. No source confirms it → `NO VERIFICADO`. Value missing
   from the source → `N/D`. Never invent.
2. **Extraction happens only on text returned by tools.** Live fetching is
   restricted to whitelisted domains (`server/fuentes.json`).
3. **Deterministic validation before delivery.** Every sheet goes through
   `validar_atributos` (JSON Schema per category).
4. **Knowledge lives in editable, version-controlled files** — templates,
   schemas, whitelist, term mappings — not in the model and not in prompts.
   Swap the model and the knowledge survives.
5. **Human in the loop for learning.** The model *proposes* new term mappings;
   a human *approves* them (`tools/revisar_equivalencias.py`). Nothing the
   model writes becomes truth without review.
6. **The example inside a template belongs to a different product.** It shows
   formatting only and is never presented as the requested product's data.

## Architecture

```
client/agente.py  ──►  Ollama (Qwen3, local)
       │
       └──► MCP server (stdio) ──► internal cache (verified sheets)
                                └─► Icecat API
                                └─► whitelisted web fetch
```

Source order the agent follows: **internal cache → Icecat → web search +
fetch**. Cache always comes first, and it accepts fragments (`5600X` matches
`100-100000065BOX`).

## Layout

```
server/
  mcp_server.py       MCP server (fastmcp 3.x, stdio). 9 tools.
  moldes.json         18 category templates: attributes, example, rules
  schemas/            JSON Schema per category (deterministic validation)
  fuentes.json        Domain whitelist + config
  equivalencias.json  Semantic mapping (source terms → our attributes)
  equivalencias_pendientes.json   Model proposals awaiting human approval
  cache/              Verified sheets, one JSON per SKU. This is the database.
client/
  agente.py           Model ↔ MCP loop. The SYSTEM prompt lives here.
  chat.py             Conversational REPL
  pipeline.py         Batch: CSV of SKUs → validated Markdown tables
tools/
  convertir_bd.py     Category CSV → moldes.json + schemas (regenerates both)
  importar_productos.py  Product CSVs → verified cache (merges, never clobbers)
  revisar_equivalencias.py  CLI for human approval of proposed mappings
```

## The 9 MCP tools

| Tool | What it does |
|---|---|
| `listar_categorias` | lists available categories |
| `obtener_molde` | returns a category template (fuzzy: tolerates aliases and accents) |
| `buscar_ficha` | cache lookup: exact → partial → suggest external search |
| `listar_skus` | lists cached SKUs |
| `buscar_web` | DuckDuckGo HTML search, filtered to whitelisted domains |
| `fetch_fuente` | fetch with a browser UA; falls back to `curl_cffi` on anti-bot blocks |
| `buscar_icecat` | Open Icecat API by brand + MPN |
| `validar_atributos` | JSON Schema validation |
| `guardar_ficha_verificada` | persists a sheet to the cache |
| `proponer_equivalencia` | records a proposed mapping with evidence, for review |

## Setup

Requires Python 3.10+ and [Ollama](https://ollama.com).

```bash
ollama pull qwen3:14b            # ~9 GB. Lighter option: qwen3:4b
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

Run it:

```bash
DEMO_MODEL=qwen3:14b python client/chat.py                    # conversational
DEMO_MODEL=qwen3:14b python client/pipeline.py data/skus_demo.csv   # batch
```

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_MODEL` | `qwen3:14b` | Ollama model (`qwen3:30b-a3b`, `qwen3:4b`, …) |
| `DEMO_THINK` | `0` | `0` no reasoning · `1` reason on the first turn only · `full` always |
| `DEMO_CTX` | `16384` | context window. Do not lower it: Ollama's 4096 default truncates silently |
| `ICECAT_USER` | — | Open Icecat username. Without it, `buscar_icecat` degrades gracefully |

Inference options are pinned in `client/agente.py`: `temperature: 0.2`
(extraction, not creativity) and `keep_alive: "15m"`.

## Try the interesting part

`data/skus_demo.csv` contains four SKUs and the fourth one is deliberately
fake. Run the batch pipeline and the system reports it as `NO VERIFICADO`
rather than inventing specs for it. That behaviour — not the formatting — is
the point of the whole architecture.

Then open a schema and a generated row: the output format no longer depends on
the model's judgement. If a row fails validation, the agent fixes it before
delivering.

## Web chat

There is a companion repo, **chipa-chat**, that exposes this agent over
HTTP/SSE and serves a Next.js chat UI, so testers can use it from a browser
instead of a terminal. The model still runs locally; only the frontend is
hosted.

## Connecting the MCP server to any MCP client

The server is standard stdio MCP, so it works with Claude Desktop and others:

```json
{
  "mcpServers": {
    "chipa": {
      "command": "python",
      "args": ["/full/path/to/chipa/server/mcp_server.py"]
    }
  }
}
```

## Adding knowledge

- **New category**: add a template to `moldes.json` and a schema to
  `schemas/`. No prompt surgery.
- **New source**: add the domain to `server/fuentes.json`. `fetch_fuente`
  accepts nothing else.
- **Bulk category update**: `python tools/convertir_bd.py "path/to/attributes.csv"`
  regenerates `moldes.json` and every schema.
- **New term mapping**: the model proposes it with evidence; approve it with
  `python tools/revisar_equivalencias.py`.

## Known limitations

These are properties of the sources, not bugs:

- **amd.com** renders specs entirely with JavaScript and the HTML contains
  nothing usable, not even embedded JSON. Simple scraping is impossible, so
  the value stays an honest `N/D`. The real fix is the Icecat API.
- **techpowerup.com** blocks datacenter IPs even through `curl_cffi`.
  Residential IPs usually get through.
- **intel.com/ark** sits behind Akamai; the `curl_cffi` fallback passes it.
- The 16 imported category schemas validate **completeness** only (every field
  present, non-empty string). Fine-grained per-field patterns (units, formats)
  exist only in the two hand-written schemas. Refining the rest is pending work.
- A 14B model is a reliable executor for 2–4 step chains but can fail on long
  chains or superlatives ("the latest processor"). Larger models or dedicated
  hardware close that gap.
- The "SKU" used here is the manufacturer's box code / MPN
  (e.g. `BX8071514700KF`). If the user supplies a model name instead, the agent
  records `N/D` and asks for the commercial SKU rather than guessing.

## Testing tools without Ollama

```python
from fastmcp import Client
# exercises the MCP tools directly, no model involved
```

## Conventions

- Bot responses are in Spanish. Spec sheets in chat are rendered as a vertical
  `Attribute: value` list in template order — never wide Markdown tables,
  which are unreadable in a terminal. Sources are cited at the end.
- Keys compared programmatically avoid accents; a canonicalization layer
  handles the rest.
- Knowledge files are edited by non-technical people too: keep the JSON
  readable, `indent=2`, `ensure_ascii=False`.
