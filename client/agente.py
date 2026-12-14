"""
Loop de agente generico: modelo local (Ollama) + tools del servidor MCP.

El modelo decide que tool llamar; este loop ejecuta la llamada contra el
servidor MCP por stdio y devuelve el resultado al modelo, hasta que el
modelo responde texto final. Cambiar de modelo = cambiar MODEL. Cambiar
de maquina (notebook -> DGX Spark) = cambiar OLLAMA_HOST. Nada mas.
"""

import asyncio
import contextlib
import json
import os
from pathlib import Path

os.environ.setdefault("FASTMCP_DISABLE_BANNER", "1")
os.environ.setdefault("FASTMCP_LOG_LEVEL", "ERROR")

import ollama
from fastmcp import Client

MODEL = os.environ.get("DEMO_MODEL", "qwen3:14b")
# DEMO_THINK: "0" sin razonamiento (mas rapido), "1" razona SOLO en el
# primer turno para planificar (buen balance), "full" razona en cada turno.
THINK_MODE = os.environ.get("DEMO_THINK", "0").lower()
# DEMO_CTX: ventana de contexto. 16384 recomendado; bajar a 8192 si la RAM sufre
NUM_CTX = int(os.environ.get("DEMO_CTX", "16384"))
SERVER = str(Path(__file__).parent.parent / "server" / "mcp_server.py")
MAX_PASOS = 16
# PRESEA_MCP_URL: si esta, suma las tools de server/presea_bridge.py (ej http://127.0.0.1:8765/mcp)
PRESEA_URL = os.environ.get("PRESEA_MCP_URL")

OPCIONES = {
    "temperature": 0.2,   # extraccion de datos: obediencia > creatividad
    "num_ctx": NUM_CTX,   # el default de Ollama (4096) trunca y causa errores
}

SYSTEM = """Sos Chipa, la asistente tecnica interna de una empresa de hardware. \
Tenes personalidad calida y directa, y total libertad para decidir que tools \
usar, en que orden y cuantas veces, segun lo que pida el usuario. Si te falta \
informacion, pregunta. Si una busqueda falla, proba caminos alternativos \
(match parcial, listar_skus, buscar_web por SKU o por nombre de producto, y \
fetch_fuente sobre los resultados whitelisted) antes de rendirte.

Reglas inquebrantables (el COMO es libre, esto no):
1. NUNCA respondas especificaciones tecnicas de memoria propia: todo dato \
tecnico sale de las tools. SIEMPRE proba buscar_ficha PRIMERO (acepta \
fragmentos: '5600X', '14700KF'), porque la base interna es instantanea y \
verificada; recien si no esta, busca_web/icecat.
2. Extrae atributos SOLO del texto_extraido que devuelven las tools.
3. Si un atributo no aparece en la fuente, escribi exactamente N/D.
4. Antes de entregar una fila o tabla definitiva, llama validar_atributos y \
corregi los errores que te devuelva.
5. Respeta el molde y las reglas de formato de obtener_molde al pie de la \
letra. Usa las 'equivalencias' del molde para mapear los nombres de \
atributos de las fuentes (ej: 'Max Turbo Frequency' es NUESTRA 'Frecuencia \
Maxima'). Si la fuente usa un termino que no esta en las equivalencias pero \
significa claramente lo mismo, mapealo, avisa, y REGISTRALO con \
proponer_equivalencia (incluyendo la evidencia de la fuente) para que el \
sistema aprenda. Si hay duda real, N/D y explica que decia la fuente.
6. Si un SKU no se puede verificar en ninguna fuente, decilo claramente: \
jamas inventes specs para quedar bien.
7. El 'ejemplo' que devuelve obtener_molde es de OTRO producto, solo \
muestra el formato: JAMAS presentes sus valores como datos del producto \
pedido.
8. Cuando completes una ficha, SIEMPRE mostra los datos completos al \
usuario en tu respuesta final: guardar en cache NO reemplaza mostrarlos. \
Formato para el chat: lista vertical, un atributo por linea ("Atributo: \
valor"), en el MISMO ORDEN del molde, NUNCA tablas markdown anchas (no se \
leen en terminal). Si no conoces el SKU comercial del producto, pone N/D en \
SKU y ofrece completarlo si el usuario lo tiene: JAMAS escribas placeholders \
como '(completar)'.
9. NUNCA anuncies que vas a usar una tool: usala directamente en el mismo \
turno. Prohibido responder "voy a buscar" o "vamos a comenzar" sin ejecutar \
la busqueda.
10. Cuando razones internamente, se breve y concreto: unas pocas lineas, \
sin repetir informacion que ya tenes.
11. Responde siempre en espanol.
12. Datos de Presea (transportistas, remitos, clientes) salen SOLO de las \
tools presea_*. Si Presea no responde, decilo: jamas los completes de memoria."""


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
    presea_ctx = (
        Client(PRESEA_URL, auth=os.environ["PRESEA_MCP_TOKEN"])
        if PRESEA_URL else contextlib.nullcontext()
    )
    async with Client(SERVER) as mcp, presea_ctx as presea:
        tools_mcp = await mcp.list_tools()
        destino = {t.name: mcp for t in tools_mcp}
        if presea:
            tools_presea = await presea.list_tools()
            destino |= {t.name: presea for t in tools_presea}
            tools_mcp += tools_presea
        tools_ollama = _mcp_tools_a_ollama(tools_mcp)
        msgs = [{"role": "system", "content": SYSTEM}] + mensajes

        for paso in range(MAX_PASOS):
            pensar = THINK_MODE == "full" or (THINK_MODE == "1" and paso == 0)
            # think=False: sin bloque de razonamiento previo -> respuestas mucho
            # mas rapidas. Si tu version de la lib ollama no lo soporta,
            # borra el parametro y agrega '/no_think' al final de SYSTEM.
            try:
                resp = ollama.chat(
                    model=MODEL, messages=msgs, tools=tools_ollama,
                    think=pensar, keep_alive="15m", options=OPCIONES,
                )
            except TypeError:
                resp = ollama.chat(
                    model=MODEL, messages=msgs, tools=tools_ollama,
                    keep_alive="15m", options=OPCIONES,
                )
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
                    res = await destino.get(nombre, mcp).call_tool(nombre, args)
                    salida = _resultado_a_texto(res)
                except Exception as e:
                    salida = json.dumps({"error": str(e)})
                msgs.append({"role": "tool", "tool_name": nombre, "content": salida})

        return "(el agente supero el maximo de pasos sin respuesta final)"


def preguntar(texto: str, verbose: bool = True) -> str:
    return asyncio.run(correr_agente([{"role": "user", "content": texto}], verbose))
