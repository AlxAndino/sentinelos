"""Envía las alertas nuevas a Telegram (opcional: solo si hay token configurado)."""
import json
import os
import threading
import urllib.request

TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")


def activo():
    """Indica si las notificaciones están configuradas."""
    return bool(TOKEN and CHAT_ID)


def _enviar(texto):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    datos = json.dumps({"chat_id": CHAT_ID, "text": texto}).encode()
    pedido = urllib.request.Request(url, data=datos, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(pedido, timeout=5)
    except Exception as error:
        print(f"No se pudo enviar a Telegram: {error}", flush=True)


def notificar(texto):
    """Manda el mensaje en un hilo aparte para no frenar al monitor."""
    if activo():
        threading.Thread(target=_enviar, args=(texto,), daemon=True).start()
