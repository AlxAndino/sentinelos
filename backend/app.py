#!/usr/bin/env python3
# SentinelOS - Etapa 2: primer servidor web ("hola mundo")

import json                                           # para convertir datos de Python a texto JSON
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"   # escuchar solo dentro de la VM (más seguro)
PORT = 5000          # el "número de puerta" donde atiende el servidor


class Manejador(BaseHTTPRequestHandler):
    """Cada vez que llega una petición HTTP, Python llama a un método de esta clase."""

    def do_GET(self):                     # se ejecuta cuando llega una petición GET
        if self.path == "/hola":          # self.path es la ruta pedida, p. ej. /hola
            codigo = 200                  # 200 = OK
            respuesta = {"mensaje": "Hola desde SentinelOS", "estado": "funcionando"}
        else:
            codigo = 404                  # 404 = no encontrado
            respuesta = {"error": f"No existe la ruta {self.path}"}

        cuerpo = json.dumps(respuesta, ensure_ascii=False).encode("utf-8")  # dict -> texto JSON -> bytes
        self.send_response(codigo)                                          # 1) línea de estado
        self.send_header("Content-Type", "application/json; charset=utf-8") # 2) encabezados
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)                                            # 3) el cuerpo de la respuesta


print(f"Servidor escuchando en http://{HOST}:{PORT}  (Ctrl+C para detener)")
servidor = ThreadingHTTPServer((HOST, PORT), Manejador)   # crea el servidor
servidor.serve_forever()                                  # se queda esperando peticiones para siempre