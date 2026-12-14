"""
Puente Presea <-> MCP.

Presea no recibe conexiones: un .fxp (vfp/presea_poll.prg) corre dentro de
Presea y pregunta cada pocos segundos si hay trabajo. Este servidor guarda los
pedidos que hacen las tools MCP, se los entrega a Presea y espera la respuesta.

    agente.py --MCP (Bearer PRESEA_MCP_TOKEN)--> /mcp
    presea_poll.fxp --GET  /presea/jobs   (X-Presea-Token)--> recibe "id|op|arg"
    presea_poll.fxp --POST /presea/result (X-Presea-Token)--> devuelve XML

Todo es de lectura. Presea solo ejecuta ping, tablas y consultar; consultar
lee solo tablas de su presea_tablas.txt, abiertas NOUPDATE. Este servidor
valida nombres y operadores y manda los valores en base64: el modelo nunca
puede mandar SQL ni codigo.
"""

import asyncio
import base64
import hmac
import os
import re
import uuid
import xml.etree.ElementTree as ET
from typing import Literal

from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from pydantic import BaseModel
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

MCP_TOKEN = os.environ["PRESEA_MCP_TOKEN"]
POLL_TOKEN = os.environ["PRESEA_POLL_TOKEN"]
TIMEOUT = float(os.environ.get("PRESEA_TIMEOUT", "30"))
LONG_POLL = 10.0  # presea_poll waits asynchronously, so Presea stays usable
NOMBRE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,127}$")

mcp = FastMCP(
    "presea",
    auth=StaticTokenVerifier(tokens={MCP_TOKEN: {"client_id": "chipa", "scopes": []}}),
)

pendientes: asyncio.Queue = asyncio.Queue()
esperando: dict[str, asyncio.Future] = {}


async def _pedir(op: str, arg: str = "") -> dict:
    id_ = uuid.uuid4().hex[:12]
    fut = asyncio.get_running_loop().create_future()
    esperando[id_] = fut
    await pendientes.put((id_, op, arg))
    try:
        return await asyncio.wait_for(fut, TIMEOUT)
    except asyncio.TimeoutError:
        return {"error": "Presea no respondio a tiempo. Esta corriendo presea_poll en Presea?"}
    finally:
        esperando.pop(id_, None)


def _token_ok(request: Request) -> bool:
    return hmac.compare_digest(request.headers.get("x-presea-token", ""), POLL_TOKEN)


def _texto(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def xml_a_filas(texto: str) -> list[dict]:
    """CURSORTOXML (formato 1, sin schema) -> lista de dicts."""
    texto = re.sub(r"^\s*<\?xml[^>]*\?>", "", texto)
    raiz = ET.fromstring(texto)
    return [
        {c.tag: (c.text or "").strip() for c in fila}
        for fila in raiz
        if "}" not in fila.tag  # schema inline, si viniera
    ]


@mcp.custom_route("/presea/jobs", methods=["GET"])
async def jobs(request: Request) -> Response:
    if not _token_ok(request):
        return PlainTextResponse("forbidden", status_code=403)
    deadline = asyncio.get_running_loop().time() + LONG_POLL
    while (restante := deadline - asyncio.get_running_loop().time()) > 0:
        try:
            id_, op, arg = await asyncio.wait_for(pendientes.get(), restante)
        except asyncio.TimeoutError:
            break
        if id_ in esperando:  # descarta pedidos que ya vencieron
            # never end on an empty field: VFP ALINES drops a trailing empty token
            return PlainTextResponse(f"{id_}|{op}|{arg or '-'}")
    return Response(status_code=204)


@mcp.custom_route("/presea/result", methods=["POST"])
async def result(request: Request) -> Response:
    if not _token_ok(request):
        return PlainTextResponse("forbidden", status_code=403)
    fut = esperando.get(request.query_params.get("id", ""))
    if fut is None or fut.done():
        return PlainTextResponse("unknown or expired id", status_code=404)
    texto = _texto(await request.body())
    if request.query_params.get("ok") != "1":
        fut.set_result({"error": f"Presea: {texto[:500]}"})
    else:
        try:
            fut.set_result({"filas": xml_a_filas(texto)} if texto.strip() else {"ok": True})
        except ET.ParseError as e:
            fut.set_result({"error": f"respuesta de Presea ilegible: {e}"})
    return PlainTextResponse("ok")


@mcp.tool
async def presea_ping() -> dict:
    """Verifica que Presea este conectado y respondiendo."""
    return await _pedir("ping")


@mcp.tool
async def presea_tablas() -> dict:
    """Lista las tablas de Presea que se pueden consultar, con sus campos
    (tipo C=texto, N=numero, D=fecha, T=fecha-hora, L=logico, M=memo)."""
    return await _pedir("tablas")


class Filtro(BaseModel):
    campo: str
    op: Literal["=", "<>", ">", ">=", "<", "<=", "contiene"]
    valor: str  # fechas como AAAA-MM-DD, logicos como true/false


@mcp.tool
async def presea_consultar(
    tabla: str,
    campos: list[str] | None = None,
    filtros: list[Filtro] | None = None,
    limite: int = 100,
) -> dict:
    """Lee filas de una tabla de Presea (solo lectura). Usa presea_tablas para
    ver tablas y campos. Filtros combinados con AND; 'contiene' busca texto sin
    distinguir mayusculas. Devuelve como maximo `limite` filas (1-500)."""
    campos = campos or []
    filtros = filtros or []
    nombres = [tabla, *campos, *(f.campo for f in filtros)]
    if malos := [n for n in nombres if not NOMBRE.match(n)]:
        return {"error": f"nombres invalidos: {malos}"}
    if len(filtros) > 5:
        return {"error": "maximo 5 filtros"}
    if not 1 <= limite <= 500:
        return {"error": "limite entre 1 y 500"}
    filtros_txt = "^".join(
        f"{f.campo}~{f.op}~{base64.b64encode(f.valor.encode('cp1252', 'replace')).decode()}"
        for f in filtros
    )
    arg = f"{tabla}|{','.join(campos) or '*'}|{limite}|{filtros_txt or '-'}"
    return await _pedir("consultar", arg)


if __name__ == "__main__":
    mcp.run(
        transport="http",
        host="127.0.0.1",
        port=int(os.environ.get("PRESEA_PORT", "8765")),
        show_banner=False,
        # PRESEA_PUBLIC_HOST: hostname of the tunnel in front (e.g. x.trycloudflare.com);
        # without it the loopback Host guard answers 421 to the tunnel.
        allowed_hosts=[h for h in [os.environ.get("PRESEA_PUBLIC_HOST")] if h],
    )
