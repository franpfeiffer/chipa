"""
Conversor: base de conocimiento (CSV de la empresa) -> moldes.json + schemas.

Uso:
    python tools/convertir_bd.py "ruta/al/BD - ATRIBUTOS.csv"

Formato esperado del CSV (el que usa el equipo):
    INDICE,ATRIBUTO 1,...,ATRIBUTO N
    <CATEGORIA>,Modelo,<attr2>,...        <- fila de atributos (empieza en Modelo)
    <CATEGORIA>,<ejemplo1>,...            <- una o mas filas de ejemplo

Esto elimina el mantenimiento manual del prompt: categoria nueva o atributo
nuevo = editar el CSV de la empresa y volver a correr este script.
"""

import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

BASE = Path(__file__).parent.parent
SERVER = BASE / "server"
SCHEMAS = SERVER / "schemas"

# Correcciones de tipeo/inconsistencias conocidas en la base
CORRECCIONES = {
    "pend rives - pen drives": "pen drives - pen drives",
    "memorias pc - memorias pc": "memorias ram - memorias pc",
}


def normalizar(nombre: str) -> str:
    n = " ".join(nombre.strip().lower().split())
    n = CORRECCIONES.get(n, n)
    return n


def slug(nombre_normalizado: str) -> str:
    """'procesadores - procesadores desktop' -> 'procesadores desktop'"""
    partes = [p.strip() for p in nombre_normalizado.split(" - ")]
    s = partes[-1] if partes else nombre_normalizado
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def main(csv_path: str) -> None:
    filas = list(csv.reader(open(csv_path, encoding="utf-8-sig")))[1:]  # sin header
    moldes: dict[str, dict] = {}
    orden_original: dict[str, str] = {}

    for fila in filas:
        if not fila or not fila[0].strip():
            continue
        cat_norm = normalizar(fila[0])
        s = slug(cat_norm)
        celdas = [c.strip() for c in fila[1:]]
        # recortar colas vacias
        while celdas and not celdas[-1]:
            celdas.pop()
        if not celdas:
            continue

        if celdas[0].lower() == "modelo":  # fila de definicion de atributos
            atributos = ["SKU", "Marca"] + [c for c in celdas if c]
            if s in moldes:
                # segunda definicion de la misma categoria: unificar (gana la primera)
                continue
            moldes[s] = {
                "nombre_original": fila[0].strip(),
                "atributos": atributos,
                "ejemplos": [],
                "reglas": [
                    "Respetar EXACTAMENTE el formato del ejemplo: unidades, "
                    "mayusculas, espacios y simbolos (ej: '2.50GHz', 'DDR5-4800MHz').",
                    "Si un atributo no aparece en la fuente oficial, usar N/D.",
                    "SI/NO en mayusculas para atributos booleanos.",
                ],
            }
            orden_original[s] = fila[0].strip()
        else:  # fila de ejemplo
            if s not in moldes:
                print(f"  AVISO: ejemplo de '{fila[0]}' sin fila de atributos previa, salteado")
                continue
            attrs = moldes[s]["atributos"][2:]  # sin SKU/Marca
            ejemplo = {"SKU": "(completar)", "Marca": "(completar)"}
            for nombre, valor in zip(attrs, celdas):
                ejemplo[nombre] = valor or "N/D"
            moldes[s]["ejemplos"].append(ejemplo)

    # compatibilidad: 'ejemplo' singular = el primero
    for s, m in moldes.items():
        m["ejemplo"] = m["ejemplos"][0] if m["ejemplos"] else {}

    (SERVER / "moldes.json").write_text(
        json.dumps(moldes, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Schemas automaticos: todos los atributos requeridos, string no vacio.
    # (Los patterns finos por categoria se agregan a mano cuando haga falta.)
    SCHEMAS.mkdir(exist_ok=True)
    for viejo in SCHEMAS.glob("*.json"):
        viejo.unlink()
    for s, m in moldes.items():
        schema = {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": s,
            "type": "object",
            "additionalProperties": False,
            "required": m["atributos"],
            "properties": {a: {"type": "string", "minLength": 1} for a in m["atributos"]},
        }
        nombre_archivo = s.replace(" ", "_") + ".json"
        (SCHEMAS / nombre_archivo).write_text(
            json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(f"OK: {len(moldes)} categorias -> server/moldes.json + {len(moldes)} schemas")
    for s in moldes:
        n_ej = len(moldes[s]["ejemplos"])
        print(f"  - {s} ({len(moldes[s]['atributos'])} atributos, {n_ej} ejemplo/s)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Uso: python tools/convertir_bd.py <ruta al CSV de la base>")
    main(sys.argv[1])
