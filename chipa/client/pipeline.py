"""
Pipeline batch: CSV de SKUs -> tablas Markdown validadas, una por categoria.

Uso:
    python client/pipeline.py data/skus_demo.csv

Procesa un SKU por vez (clave para la demo: no hay limite de tokens de
salida como con lotes gigantes en Gemini; el lote se maneja afuera del
modelo, en este script).
"""

import asyncio
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from agente import correr_agente  # noqa: E402

BASE = Path(__file__).parent.parent
MOLDES = json.loads((BASE / "server" / "moldes.json").read_text(encoding="utf-8"))
SALIDA = BASE / "outputs" / "resultado.md"

PROMPT_SKU = """Procesa este producto:
- SKU: {sku}
- Marca declarada: {marca}
- Categoria: {categoria}

Pasos: obtener_molde("{categoria}"), buscar_ficha("{sku}"), extraer los
atributos del texto de la fuente, validar_atributos y corregir hasta que
valido=true. Respuesta final: SOLO el JSON de atributos validado, entre
```json y ```. Si el SKU no se puede verificar en ninguna fuente, responde
SOLO: {{"error": "NO VERIFICADO"}}"""


def extraer_json(texto: str) -> dict | None:
    m = re.search(r"```json\s*(\{.*?\})\s*```", texto, re.DOTALL)
    if not m:
        m = re.search(r"(\{.*\})", texto, re.DOTALL)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def fila_md(atributos: dict, columnas: list[str]) -> str:
    return "| " + " | ".join(str(atributos.get(c, "N/D")) for c in columnas) + " |"


ALIAS = {
    "sku": {"sku", "codigo", "mpn", "part number", "part_number", "pn"},
    "marca": {"marca", "brand", "fabricante"},
    "categoria": {"categoria", "category", "rubro", "tipo"},
}


def leer_csv_flexible(csv_path: str) -> list[dict]:
    """Lee CSVs 'reales': tolera BOM de Excel, separador ; o , y nombres de
    columna variados (SKU/sku/Codigo, Marca/Brand, Categoria/Rubro...)."""
    crudo = open(csv_path, encoding="utf-8-sig").read()
    sep = ";" if crudo.splitlines()[0].count(";") > crudo.splitlines()[0].count(",") else ","
    filas_crudas = list(csv.DictReader(crudo.splitlines(), delimiter=sep))
    filas = []
    for f in filas_crudas:
        limpia = {}
        for k, v in f.items():
            if k is None:
                continue
            k_norm = k.strip().lower().replace("\ufeff", "")
            for campo, alias in ALIAS.items():
                if k_norm in alias:
                    limpia[campo] = (v or "").strip()
        if limpia.get("sku"):
            limpia.setdefault("marca", "s/d")
            limpia.setdefault("categoria", "")
            filas.append(limpia)
    faltan = [c for c in ("sku", "categoria") if not any(f.get(c) for f in filas)]
    if faltan:
        raise SystemExit(
            f"El CSV no tiene columna reconocible de: {faltan}. "
            f"Columnas esperadas (o alias): {ALIAS}"
        )
    return filas


async def main(csv_path: str) -> None:
    filas = leer_csv_flexible(csv_path)
    print(f"CSV leido: {len(filas)} SKUs validos")
    por_categoria: dict[str, list[dict]] = defaultdict(list)
    errores: list[str] = []

    for i, fila in enumerate(filas, 1):
        sku, marca, cat = fila["sku"], fila["marca"], fila["categoria"].lower()
        if cat not in MOLDES:
            errores.append(f"{sku}: categoria '{cat}' sin molde definido (disponibles: {sorted(MOLDES)})")
            print(f"\n[{i}/{len(filas)}] {sku} -> categoria desconocida '{cat}', salteado")
            continue
        print(f"\n[{i}/{len(filas)}] {sku} ({cat})")
        prompt = PROMPT_SKU.format(sku=sku, marca=marca, categoria=cat)
        try:
            respuesta = await correr_agente([{"role": "user", "content": prompt}])
        except Exception as e:
            errores.append(f"{sku}: fallo del agente ({e})")
            continue
        datos = extraer_json(respuesta)
        if not datos or "error" in datos:
            errores.append(f"{sku}: {datos.get('error') if datos else 'sin JSON en la respuesta'}")
            print("   -> NO VERIFICADO")
            continue
        por_categoria[cat].append(datos)
        print(f"   -> OK: {datos.get('Modelo', '?')}")

    partes = ["# Fuente unica de verdad tecnica\n"]
    for cat, productos in por_categoria.items():
        cols = MOLDES[cat]["atributos"]
        partes.append(f"\n## {cat.capitalize()}\n")
        partes.append("| " + " | ".join(cols) + " |")
        partes.append("|" + "---|" * len(cols))
        partes.extend(fila_md(p, cols) for p in productos)
    if errores:
        partes.append("\n## No verificados / errores\n")
        partes.extend(f"- {e}" for e in errores)

    SALIDA.parent.mkdir(exist_ok=True)
    SALIDA.write_text("\n".join(partes) + "\n", encoding="utf-8")
    print(f"\nListo -> {SALIDA}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else str(BASE / "data" / "skus_demo.csv")))
