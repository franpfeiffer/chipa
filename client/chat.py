"""
Chat conversacional por consola contra el mismo agente + MCP.

Este es exactamente el "cerebro" que despues se conecta a Telegram:
python-telegram-bot recibe el mensaje, se lo pasa a correr_agente() con el
historial, y devuelve la respuesta. La logica no cambia.

Uso:  python client/chat.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from agente import correr_agente  # noqa: E402


async def main() -> None:
    print("Chipa - asistente tecnica de hardware (escribi 'salir' para terminar)")
    print("Proba: 'que productos tenes cargados?' o 'specs del que termina en 65BOX'\n")
    historial: list[dict] = []
    while True:
        try:
            user = input("vos > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not user or user.lower() in {"salir", "exit", "quit"}:
            break
        historial.append({"role": "user", "content": user})
        respuesta = await correr_agente(list(historial), verbose=False)
        historial.append({"role": "assistant", "content": respuesta})
        print(f"\nchipa > {respuesta}\n")


if __name__ == "__main__":
    asyncio.run(main())
