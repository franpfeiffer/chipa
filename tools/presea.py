"""
Consultas a Presea desde la terminal, via server/presea_bridge.py (solo lectura).

    python tools/presea.py tablas
    python tools/presea.py TRANSPOR
    python tools/presea.py TRANSPOR -c codigo,nombre,formula -f "nombre contiene andreani"
    python tools/presea.py TRANSPOR -f "codigo = 1032" -f "minimo > 0" -n 10

Necesita PRESEA_MCP_TOKEN (y opcional PRESEA_MCP_URL, default http://127.0.0.1:8765/mcp).
"""

import argparse
import asyncio
import json
import os

from fastmcp import Client

OPS = ["contiene", ">=", "<=", "<>", "=", ">", "<"]


def filtro(texto: str) -> dict:
    for op in OPS:
        izq, sep, der = texto.partition(f" {op} ")
        if sep:
            return {"campo": izq.strip(), "op": op, "valor": der.strip()}
    raise argparse.ArgumentTypeError(f"filtro invalido: {texto!r} (ej: \"nombre contiene oca\")")


async def main() -> None:
    p = argparse.ArgumentParser(description="Consultar Presea (solo lectura)")
    p.add_argument("tabla", help="nombre de la tabla, o 'tablas' para listarlas")
    p.add_argument("-c", "--campos", help="campos separados por coma (default: todos)")
    p.add_argument("-f", "--filtro", type=filtro, action="append", default=[],
                   help=f"'campo op valor', op: {', '.join(OPS)}. Repetible (AND)")
    p.add_argument("-n", "--limite", type=int, default=100)
    a = p.parse_args()

    url = os.environ.get("PRESEA_MCP_URL", "http://127.0.0.1:8765/mcp")
    async with Client(url, auth=os.environ["PRESEA_MCP_TOKEN"]) as c:
        if a.tabla == "tablas":
            r = await c.call_tool("presea_tablas", {})
        else:
            r = await c.call_tool("presea_consultar", {
                "tabla": a.tabla,
                "campos": a.campos.split(",") if a.campos else None,
                "filtros": a.filtro,
                "limite": a.limite,
            })
    print(json.dumps(r.data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
