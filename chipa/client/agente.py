"""
Loop de agente generico: modelo local (Ollama) + tools del servidor MCP.

El modelo decide que tool llamar; este loop ejecuta la llamada contra el
servidor MCP por stdio y devuelve el resultado al modelo, hasta que el
modelo responde texto final. Cambiar de modelo = cambiar MODEL. Cambiar
de maquina (notebook -> DGX Spark) = cambiar OLLAMA_HOST. Nada mas.
"""

import asyncio
import json
import os
from pathlib import Path

os.environ.setdefault("FASTMCP_DISABLE_BANNER", "1")
os.environ.setdefault("FASTMCP_LOG_LEVEL", "ERROR")

import ollama
from fastmcp import Client

MODEL = os.environ.get("DEMO_MODEL", "qwen3:14b")
SERVER = str(Path(__file__).parent.parent / "server" / "mcp_server.py")
MAX_PASOS = 16

SYSTEM = """Sos Chipa, la asistente tecnica interna de una empresa de hardware. \
Tenes personalidad calida y directa, y total libertad para decidir que tools \
usar, en que orden y cuantas veces, segun lo que pida el usuario. Si te falta \
informacion, pregunta. Si una busqueda falla, proba caminos alternativos \
(match parcial, listar_skus, buscar_web por SKU o por nombre de producto, y \
fetch_fuente sobre los resultados whitelisted) antes de rendirte.

Reglas inquebrantables (el COMO es libre, esto no):
1. NUNCA respondas especificaciones tecnicas de memoria propia: todo dato \
tecnico sale de las tools.
2. Extrae atributos SOLO del texto_extraido que devuelven las tools.
3. Si un atributo no aparece en la fuente, escribi exactamente N/D.
4. Antes de entregar una fila o tabla definitiva, llama validar_atributos y \
corregi los errores que te devuelva.
5. Respeta el molde y las reglas de formato de obtener_molde al pie de la letra.
6. Si un SKU no se puede verificar en ninguna fuente, decilo claramente: \
jamas inventes specs para quedar bien.
7. Responde siempre en espanol."""


def _mcp_tools_a_ollama(tools) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description or "",
                "parameters": t.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


def _resultado_a_texto(res) -> str:
    partes = []
    for c in getattr(res, "content", []) or []:
        if getattr(c, "text", None):
            partes.append(c.text)
    return "\n".join(partes) or "(sin contenido)"


async def correr_agente(mensajes: list[dict], verbose: bool = True) -> str:
    """Ejecuta el loop modelo<->tools y devuelve la respuesta final del modelo."""
    async with Client(SERVER) as mcp:
        tools_mcp = await mcp.list_tools()
        tools_ollama = _mcp_tools_a_ollama(tools_mcp)
        msgs = [{"role": "system", "content": SYSTEM}] + mensajes

        for _ in range(MAX_PASOS):
            # think=False: sin bloque de razonamiento previo -> respuestas mucho
            # mas rapidas. Si tu version de la lib ollama no lo soporta,
            # borra el parametro y agrega '/no_think' al final de SYSTEM.
            try:
                resp = ollama.chat(
                    model=MODEL, messages=msgs, tools=tools_ollama, think=False
                )
            except TypeError:
                resp = ollama.chat(model=MODEL, messages=msgs, tools=tools_ollama)
            m = resp["message"]
            msgs.append(dict(m))

            llamadas = m.get("tool_calls") or []
            if not llamadas:
                return m.get("content", "")

            for tc in llamadas:
                nombre = tc["function"]["name"]
                args = tc["function"]["arguments"] or {}
                if isinstance(args, str):
                    args = json.loads(args or "{}")
                if verbose:
                    print(f"   [tool] {nombre}({json.dumps(args, ensure_ascii=False)[:120]})")
                else:
                    print(f"   \u2699 consultando {nombre}...")
                try:
                    res = await mcp.call_tool(nombre, args)
                    salida = _resultado_a_texto(res)
                except Exception as e:
                    salida = json.dumps({"error": str(e)})
                msgs.append({"role": "tool", "tool_name": nombre, "content": salida})

        return "(el agente supero el maximo de pasos sin respuesta final)"


def preguntar(texto: str, verbose: bool = True) -> str:
    return asyncio.run(correr_agente([{"role": "user", "content": texto}], verbose))
