"""
Servidor MCP: fuente única de verdad técnica para SKUs de hardware.

Principio de diseño: el modelo NUNCA responde specs de memoria propia.
Toda ficha técnica sale de estas tools, que consultan:
  1. Cache local verificado (server/cache/)
  2. Fetch en vivo restringido a dominios whitelisted (fuentes.json)

Correr standalone:  python server/mcp_server.py
O conectarlo a Claude Desktop / cualquier cliente MCP via stdio.
"""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from fastmcp import FastMCP
from jsonschema import Draft202012Validator

BASE = Path(__file__).parent
CACHE_DIR = BASE / "cache"
SCHEMAS_DIR = BASE / "schemas"
MOLDES = json.loads((BASE / "moldes.json").read_text(encoding="utf-8"))
FUENTES = json.loads((BASE / "fuentes.json").read_text(encoding="utf-8"))

mcp = FastMCP(
    "chipa",
    instructions=(
        "Chipa: fuente unica de verdad tecnica para productos de hardware. "
        "Los datos tecnicos salen SIEMPRE de estas tools, nunca de la memoria "
        "del modelo. Para filas definitivas: extraer atributos SOLO del texto "
        "devuelto por las tools, usar 'N/D' si un dato no aparece en la fuente, "
        "y pasar validar_atributos antes de entregar. El orden y la combinacion "
        "de tools es libre segun lo que pida el usuario."
    ),
)


def _cache_path(sku: str) -> Path:
    return CACHE_DIR / (sku.replace("/", "-").replace(" ", "_") + ".json")


@mcp.tool
def listar_categorias() -> list[str]:
    """Lista las categorias de producto soportadas (procesadores, memorias, ...)."""
    return sorted(MOLDES.keys())


@mcp.tool
def obtener_molde(categoria: str) -> dict:
    """Devuelve el molde de una categoria: lista ordenada de atributos,
    un ejemplo correcto y las reglas de formato que la salida DEBE respetar."""
    cat = categoria.strip().lower()
    if cat not in MOLDES:
        return {"error": f"Categoria '{categoria}' no existe. Disponibles: {sorted(MOLDES)}"}
    return MOLDES[cat]


@mcp.tool
def buscar_ficha(sku: str) -> dict:
    """Busca la ficha tecnica verificada de un SKU en la base interna (cache).
    Acepta SKU completo o parcial (ej: ultimos digitos, fragmento del codigo).
    Con una sola coincidencia devuelve la ficha; con varias, lista candidatos.
    Sin coincidencias, devuelve URLs de busqueda sugeridas para fetch_fuente."""
    sku = sku.strip()
    p = _cache_path(sku)

    # 1. Match exacto
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        data["origen"] = "cache_verificado"
        return data

    # 2. Match parcial contra todo el cache (case-insensitive)
    q = sku.lower()
    candidatos = []
    for f in CACHE_DIR.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        if q in d.get("sku", "").lower():
            candidatos.append(d)

    if len(candidatos) == 1:
        data = candidatos[0]
        data["origen"] = "cache_verificado_match_parcial"
        data["nota"] = f"Encontrado por coincidencia parcial con '{sku}'."
        return data
    if len(candidatos) > 1:
        return {
            "origen": "multiples_coincidencias",
            "mensaje": "Varios SKUs coinciden. Pedir al usuario que precise cual.",
            "candidatos": [d["sku"] for d in candidatos],
        }

    # 3. Sin coincidencias: sugerir fuentes externas whitelisted
    return {
        "origen": "no_encontrado",
        "sku": sku,
        "mensaje": (
            "SKU sin ficha verificada en cache (ni por match parcial). "
            "Siguiente paso: buscar_web con el SKU (y/o marca y nombre del "
            "producto), luego fetch_fuente sobre el mejor resultado. Si se "
            "confirma el producto, guardar_ficha_verificada para futuras "
            "consultas. Si ninguna fuente lo confirma, reportar NO VERIFICADO."
        ),
    }


@mcp.tool
def listar_skus() -> list[dict]:
    """Lista todos los productos verificados en la base interna, con SKU,
    fuente y fecha de captura. Util para responder preguntas sobre el
    inventario cargado, comparar productos o detectar faltantes."""
    out = []
    for f in sorted(CACHE_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        out.append(
            {
                "sku": d.get("sku"),
                "fuente": d.get("fuente"),
                "fecha_captura": d.get("fecha_captura", "s/d"),
            }
        )
    return out


UA_NAVEGADOR = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
}


def _dominio_permitido(url: str) -> bool:
    dominio = urlparse(url).netloc.lower().removeprefix("www.")
    return any(
        dominio == d or dominio.endswith("." + d)
        for d in FUENTES["dominios_permitidos"]
    )


@mcp.tool
def buscar_web(consulta: str) -> dict:
    """Busca en la web por SKU, nombre de producto o palabras clave, y devuelve
    SOLO los resultados cuyos dominios estan en la whitelist de fuentes
    confiables. Usar cuando buscar_ficha no encuentra el SKU en cache, o cuando
    el usuario da un nombre de producto en vez de un SKU. Despues usar
    fetch_fuente sobre el link mas prometedor."""
    try:
        r = httpx.get(
            "https://html.duckduckgo.com/html/",
            params={"q": consulta},
            headers=UA_NAVEGADOR,
            follow_redirects=True,
            timeout=20,
        )
        r.raise_for_status()
    except Exception as e:
        return {"error": f"No se pudo buscar: {e}"}

    from urllib.parse import parse_qs, unquote

    soup = BeautifulSoup(r.text, "html.parser")
    resultados, vistos = [], set()
    for a in soup.select("a.result__a"):
        href = a.get("href", "")
        # DuckDuckGo envuelve los links: /l/?uddg=<url real codificada>
        if "uddg=" in href:
            qs = parse_qs(urlparse(href).query)
            href = unquote(qs.get("uddg", [""])[0])
        if not href.startswith("http") or href in vistos:
            continue
        vistos.add(href)
        if _dominio_permitido(href):
            resultados.append({"titulo": a.get_text(" ", strip=True), "url": href})
        if len(resultados) >= 6:
            break
    if not resultados:
        return {
            "resultados": [],
            "mensaje": (
                "Ninguna fuente whitelisted aparecio en la busqueda. Probar "
                "reformulando (ej: agregar la marca, el nombre del producto o "
                "'specifications') o reportar NO VERIFICADO."
            ),
        }
    return {"resultados": resultados}


@mcp.tool
def fetch_fuente(url: str) -> dict:
    """Descarga y extrae el texto de una URL, SOLO si su dominio esta en la
    whitelist de fuentes confiables. Devuelve texto plano para extraer atributos."""
    if not _dominio_permitido(url):
        dominio = urlparse(url).netloc.lower().removeprefix("www.")
        return {
            "error": f"Dominio '{dominio}' NO esta en la whitelist.",
            "dominios_permitidos": FUENTES["dominios_permitidos"],
        }
    try:
        r = httpx.get(url, follow_redirects=True, timeout=20, headers=UA_NAVEGADOR)
        r.raise_for_status()
    except Exception as e:
        return {"error": f"No se pudo descargar la fuente: {e}"}
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    texto = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
    dominio = urlparse(url).netloc.lower().removeprefix("www.")
    if len(texto) < 300:
        return {
            "url": url,
            "dominio": dominio,
            "texto_extraido": texto,
            "aviso": (
                "La pagina devolvio muy poco texto (probablemente se renderiza "
                "con JavaScript). Probar otro resultado de buscar_web."
            ),
        }
    return {"url": url, "dominio": dominio, "texto_extraido": texto[:8000]}


@mcp.tool
def buscar_icecat(marca: str, codigo_producto: str) -> dict:
    """Consulta la API de Open Icecat (catalogo estructurado de fichas tecnicas)
    por marca + codigo de producto del fabricante (MPN/SKU, ej: Intel +
    BX8071514700KF). Fuente determinista en JSON: ideal como primera opcion
    antes de buscar_web. Requiere cuenta gratuita configurada."""
    usuario = os.environ.get("ICECAT_USER", "").strip()
    if not usuario:
        return {
            "error": "Icecat no configurado.",
            "como_configurar": (
                "Crear cuenta gratuita Open Icecat en icecat.biz (registro de "
                "usuario), y correr el chat/pipeline con ICECAT_USER=<usuario>. "
                "Mientras tanto, usar buscar_web + fetch_fuente."
            ),
        }
    try:
        r = httpx.get(
            "https://live.icecat.biz/api",
            params={
                "shopname": usuario,
                "lang": "es",
                "Brand": marca.strip(),
                "ProductCode": codigo_producto.strip(),
            },
            headers=UA_NAVEGADOR,
            timeout=25,
        )
        datos = r.json()
    except Exception as e:
        return {"error": f"No se pudo consultar Icecat: {e}"}

    if r.status_code != 200 or "data" not in datos:
        return {
            "origen": "icecat_sin_resultado",
            "detalle": str(datos.get("msg") or datos)[:300],
            "mensaje": "Icecat no tiene este producto o el codigo/marca no coinciden. Probar buscar_web.",
        }

    d = datos["data"]
    info = d.get("GeneralInfo", {})
    lineas = [
        f"Titulo: {info.get('Title', 'N/D')}",
        f"Marca: {(info.get('Brand') or {}).get('Value', info.get('Brand', 'N/D'))}",
        f"Codigo de producto (MPN): {info.get('BrandPartCode', 'N/D')}",
    ]
    for grupo in d.get("FeaturesGroups", []) or []:
        nombre_grupo = (((grupo.get("FeatureGroup") or {}).get("Name") or {}).get("Value")) or ""
        for feat in grupo.get("Features", []) or []:
            nombre = (((feat.get("Feature") or {}).get("Name") or {}).get("Value")) or "?"
            valor = feat.get("PresentationValue") or feat.get("Value") or "N/D"
            lineas.append(f"{nombre_grupo} - {nombre}: {valor}")
    return {
        "origen": "icecat_api",
        "url": f"https://icecat.biz/es/search?keyword={codigo_producto.strip()}",
        "texto_extraido": "\n".join(lineas)[:8000],
    }


@mcp.tool
def validar_atributos(categoria: str, atributos: dict) -> dict:
    """Valida un dict de atributos contra el JSON Schema de la categoria.
    Devuelve valido=true/false y la lista exacta de errores de formato.
    OBLIGATORIO llamar antes de entregar una fila como definitiva."""
    cat = categoria.strip().lower()
    schema_path = SCHEMAS_DIR / f"{cat}.json"
    if not schema_path.exists():
        return {"valido": False, "errores": [f"No hay schema para '{categoria}'"]}
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    # 'N/D' es aceptable en cualquier campo no-enum: dato no disponible en fuente
    errores = []
    for err in Draft202012Validator(schema).iter_errors(atributos):
        campo = ".".join(str(x) for x in err.path) or "(raiz)"
        if atributos.get(campo) == "N/D" and err.validator == "pattern":
            continue
        errores.append(f"{campo}: {err.message}")
    return {"valido": not errores, "errores": errores}


@mcp.tool
def guardar_ficha_verificada(sku: str, url: str, texto_extraido: str) -> dict:
    """Persiste en el cache interno una ficha obtenida por fetch_fuente,
    para que futuras consultas del mismo SKU sean instantaneas y deterministas."""
    dominio = urlparse(url).netloc.lower().removeprefix("www.")
    if not any(
        dominio == d or dominio.endswith("." + d)
        for d in FUENTES["dominios_permitidos"]
    ):
        return {"error": "Solo se pueden guardar fichas de dominios whitelisted."}
    p = _cache_path(sku.strip())
    p.write_text(
        json.dumps(
            {
                "sku": sku.strip(),
                "fuente": dominio,
                "url": url,
                "verificado": True,
                "texto_extraido": texto_extraido[:8000],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return {"guardado": True, "path": str(p)}


if __name__ == "__main__":
    import logging

    logging.getLogger("fastmcp").setLevel(logging.ERROR)
    logging.getLogger("FastMCP").setLevel(logging.ERROR)
    mcp.run(show_banner=False)
