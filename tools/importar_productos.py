"""
Importador de productos reales -> cache verificado de Chipa.

Acepta CSVs de datos de productos (una fila por producto con SKU) y:
  1. Crea/actualiza el molde de la categoria en server/moldes.json (merge,
     no pisa las demas categorias) + su schema.
  2. Crea una ficha verificada en server/cache/ por cada SKU, con los
     atributos ya estructurados (origen: base interna de la empresa).

Formatos soportados (deteccion automatica por encabezado):
  - NOTEBOOKS (planilla COMPUTO): SEGMENTO WEB, ..., SKU, DETALLES, specs...
  - INSUMOS: SKU, Detalle presea, Modelo/Serie, ...

Uso:
    python tools/importar_productos.py archivo1.csv [archivo2.csv ...]
"""

import csv
import json
import sys
from pathlib import Path

BASE = Path(__file__).parent.parent
SERVER = BASE / "server"
CACHE = SERVER / "cache"
SCHEMAS = SERVER / "schemas"

MARCAS_CONOCIDAS = ["HP", "EPSON", "BROTHER", "CANON", "SAMSUNG", "XEROX", "LEXMARK", "KODAK"]


def leer(path: str) -> list[list[str]]:
    crudo = open(path, encoding="utf-8-sig").read()
    primera = crudo.splitlines()[0] if crudo.splitlines() else ""
    sep = ";" if primera.count(";") > primera.count(",") else ","
    return [
        [c.strip() for c in fila]
        for fila in csv.reader(crudo.splitlines(), delimiter=sep)
    ]


def guardar_ficha(sku: str, categoria: str, atributos: dict) -> None:
    lineas = [f"{k}: {v}" for k, v in atributos.items()]
    p = CACHE / (sku.replace("/", "-").replace(" ", "_") + ".json")
    p.write_text(
        json.dumps(
            {
                "sku": sku,
                "fuente": "base_interna_empresa",
                "url": "",
                "verificado": True,
                "categoria": categoria,
                "atributos": atributos,
                "texto_extraido": "PRODUCTO VERIFICADO (base interna de la empresa). "
                + " | ".join(lineas),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def asegurar_molde(categoria: str, atributos: list[str], ejemplo: dict) -> None:
    moldes_path = SERVER / "moldes.json"
    moldes = json.loads(moldes_path.read_text(encoding="utf-8")) if moldes_path.exists() else {}
    if categoria not in moldes:
        moldes[categoria] = {
            "nombre_original": categoria.upper(),
            "atributos": atributos,
            "ejemplos": [ejemplo],
            "ejemplo": ejemplo,
            "reglas": [
                "Respetar EXACTAMENTE el formato del ejemplo (unidades, mayusculas, espacios).",
                "Si un atributo no aparece en la fuente, usar N/D.",
                "Estos productos provienen de la base interna verificada de la empresa.",
            ],
        }
        moldes_path.write_text(json.dumps(moldes, ensure_ascii=False, indent=2), encoding="utf-8")
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": categoria,
        "type": "object",
        "additionalProperties": False,
        "required": atributos,
        "properties": {a: {"type": "string", "minLength": 1} for a in atributos},
    }
    (SCHEMAS / (categoria.replace(" ", "_") + ".json")).write_text(
        json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def importar_notebooks(filas: list[list[str]]) -> int:
    header = filas[0]
    # columnas de taxonomia interna que no son atributos del producto
    excluir = {"SEGMENTO WEB", "SUB-RUBRO WEB", "RUBRO PRESEA", "CODIGO"}
    idx = {h: i for i, h in enumerate(header)}
    cols_attr = [h for h in header if h.upper() not in excluir and h.upper() not in {"SKU", "MARCA", "RUBRO WEB"}]
    atributos = ["SKU", "Marca", "Linea"] + [c.title() if c.isupper() else c for c in cols_attr]
    n, ejemplo = 0, None
    for fila in filas[1:]:
        if len(fila) < 7 or not fila[idx.get("SKU", 6)].strip():
            continue
        sku = fila[idx["SKU"]].strip()
        atrs = {
            "SKU": sku,
            "Marca": fila[idx.get("MARCA", 4)].strip() or "N/D",
            "Linea": fila[idx.get("RUBRO WEB", 2)].strip() or "N/D",
        }
        for c in cols_attr:
            v = fila[idx[c]].strip() if idx[c] < len(fila) else ""
            atrs[c.title() if c.isupper() else c] = v or "N/D"
        guardar_ficha(sku, "notebooks", atrs)
        ejemplo = ejemplo or atrs
        n += 1
    if ejemplo:
        asegurar_molde("notebooks", atributos, ejemplo)
    return n


def importar_insumos(filas: list[list[str]]) -> int:
    header = filas[0]
    atributos = ["SKU", "Marca"] + [h for h in header if h.upper() != "SKU"]
    n, ejemplo = 0, None
    for fila in filas[1:]:
        if not fila or not fila[0].strip():
            continue
        sku = fila[0].strip()
        detalle = fila[1].strip() if len(fila) > 1 else ""
        marca = next((m for m in MARCAS_CONOCIDAS if m in detalle.upper()), "N/D")
        atrs = {"SKU": sku, "Marca": marca.title() if marca != "N/D" else "N/D"}
        for h, v in zip(header[1:], fila[1:]):
            atrs[h] = v.strip() or "N/D"
        guardar_ficha(sku, "insumos", atrs)
        ejemplo = ejemplo or atrs
        n += 1
    if ejemplo:
        asegurar_molde("insumos", atributos, ejemplo)
    return n


def main(paths: list[str]) -> None:
    total = 0
    for p in paths:
        filas = leer(p)
        header_up = [h.upper() for h in filas[0]]
        if "SEGMENTO WEB" in header_up:
            n = importar_notebooks(filas)
            tipo = "notebooks"
        elif header_up and header_up[0] == "SKU":
            n = importar_insumos(filas)
            tipo = "insumos"
        else:
            print(f"AVISO: no reconozco el formato de {p}, salteado. "
                  "(Si es una planilla de moldes, usar tools/convertir_bd.py)")
            continue
        print(f"OK {Path(p).name}: {n} productos importados como '{tipo}'")
        total += n
    print(f"\nTotal: {total} fichas verificadas en server/cache/")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Uso: python tools/importar_productos.py <csv1> [csv2 ...]")
    main(sys.argv[1:])
