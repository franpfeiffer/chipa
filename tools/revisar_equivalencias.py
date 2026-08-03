"""
Revision humana de equivalencias propuestas por Chipa.

Chipa propone mapeos nuevos (termino de fuente -> atributo nuestro) mientras
trabaja; quedan en server/equivalencias_pendientes.json. Este script los
muestra uno por uno para aprobar (se agregan a equivalencias.json y quedan
activos) o rechazar.

Uso:  python tools/revisar_equivalencias.py
"""

import json
import sys
from pathlib import Path

BASE = Path(__file__).parent.parent
PEND = BASE / "server" / "equivalencias_pendientes.json"
EQUIV = BASE / "server" / "equivalencias.json"


def main() -> None:
    if not PEND.exists():
        sys.exit("No hay propuestas pendientes.")
    pendientes = json.loads(PEND.read_text(encoding="utf-8"))
    if not pendientes:
        sys.exit("No hay propuestas pendientes.")
    equiv = json.loads(EQUIV.read_text(encoding="utf-8")) if EQUIV.exists() else {}
    equiv.setdefault("atributos", {})

    restantes, aprobadas, rechazadas = [], 0, 0
    print(f"{len(pendientes)} propuesta(s) pendiente(s)\n")
    for p in pendientes:
        print(f"Categoria : {p['categoria']}")
        print(f"Mapeo     : '{p['termino']}'  ->  {p['atributo']}")
        if p.get("evidencia"):
            print(f"Evidencia : {p['evidencia'][:150]}")
        print(f"Fecha     : {p.get('fecha', 's/d')}")
        try:
            resp = input("[a]probar / [r]echazar / [s]altar / [q] salir > ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            resp = "q"
        if resp == "a":
            destino = equiv["atributos"].setdefault(p["categoria"], {}).setdefault(
                p["atributo"], []
            )
            if p["termino"] not in destino:
                destino.append(p["termino"])
            aprobadas += 1
        elif resp == "r":
            rechazadas += 1
        elif resp == "q":
            restantes.append(p)
            idx = pendientes.index(p)
            restantes.extend(pendientes[idx + 1:])
            break
        else:
            restantes.append(p)
        print()

    EQUIV.write_text(json.dumps(equiv, ensure_ascii=False, indent=2), encoding="utf-8")
    PEND.write_text(json.dumps(restantes, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"Listo: {aprobadas} aprobada(s) (ya activas), {rechazadas} rechazada(s), "
        f"{len(restantes)} pendiente(s)."
    )


if __name__ == "__main__":
    main()
