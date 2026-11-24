#!/usr/bin/env python3
# SentinelOS - servidor de la API REST

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sentinel.procesos import TablaProcesos, ErrorValidacion   # nuestro propio módulo

HOST = "127.0.0.1"
PORT = 5000

tabla = TablaProcesos()   # la tabla de procesos vive en la memoria (RAM) del servidor


class Manejador(BaseHTTPRequestHandler):

    # ---------------- utilidades ----------------
    def responder(self, codigo, datos):
        """Envía una respuesta HTTP con un cuerpo JSON."""
        cuerpo = json.dumps(datos, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def leer_json(self):
        """Lee el cuerpo de la petición (lo que manda el cliente) y lo convierte a dict."""
        largo = int(self.headers.get("Content-Length", 0))
        if largo == 0:
            return {}
        texto = self.rfile.read(largo).decode("utf-8")
        try:
            return json.loads(texto)
        except json.JSONDecodeError:
            raise ErrorValidacion("El cuerpo debe ser JSON válido")

    def ruta(self):
        """Limpia la ruta: quita parámetros (?x=1), el prefijo /api y la barra final."""
        r = self.path.split("?")[0]
        if r.startswith("/api/"):          # más adelante nginx enviará /api/procesos
            r = r[4:]
        return r.rstrip("/") or "/"

    # ---------------- peticiones GET (consultar) ----------------
    def do_GET(self):
        r = self.ruta()
        if r == "/hola":
            self.responder(200, {"mensaje": "Hola desde SentinelOS", "estado": "funcionando"})
        elif r == "/procesos":
            self.responder(200, tabla.listar())
        else:
            self.responder(404, {"error": f"No existe la ruta {r}"})

    # ---------------- peticiones POST (crear / ejecutar acciones) ----------------
    def do_POST(self):
        r = self.ruta()
        try:
            datos = self.leer_json()
            if r == "/procesos":
                proceso = tabla.crear(datos)
                self.responder(201, proceso)          # 201 = "Creado"
            else:
                self.responder(404, {"error": f"No existe la ruta {r}"})
        except ErrorValidacion as e:
            self.responder(400, {"error": str(e)})    # 400 = "petición incorrecta"


print(f"Servidor escuchando en http://{HOST}:{PORT}  (Ctrl+C para detener)")
servidor = ThreadingHTTPServer((HOST, PORT), Manejador)
servidor.serve_forever()