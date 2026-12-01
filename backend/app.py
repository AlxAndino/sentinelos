#!/usr/bin/env python3
# SentinelOS - servidor de la API REST

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from sentinel.procesos import TablaProcesos, ErrorValidacion
from sentinel.planificador import fcfs, round_robin

HOST = "127.0.0.1"
PORT = 5000

tabla = TablaProcesos()        # la tabla de procesos vive en la RAM del servidor
planificaciones = []           # NUEVO: aquí guardamos las planificaciones que se ejecuten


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
        if r.startswith("/api/"):
            r = r[4:]
        return r.rstrip("/") or "/"

    # ---------------- peticiones GET (consultar) ----------------
    def do_GET(self):
        r = self.ruta()
        if r in ("/", "/hola"):
            self.responder(200, {"mensaje": "Hola desde SentinelOS", "estado": "funcionando"})
        elif r == "/procesos":
            self.responder(200, tabla.listar())
        elif r == "/planificar":                                   # NUEVO: ver la última planificación
            ultima = planificaciones[-1] if planificaciones else None
            self.responder(200, {"ultima": ultima})
        else:
            self.responder(404, {"error": f"No existe la ruta {r}"})

    # ---------------- peticiones POST (crear / ejecutar acciones) ----------------
    def do_POST(self):
        r = self.ruta()
        try:
            datos = self.leer_json()
            if r == "/procesos":
                proceso = tabla.crear(datos)
                self.responder(201, proceso)

            elif r == "/planificar":                               # NUEVO: ejecutar el planificador
                algoritmo = str(datos.get("algoritmo", "FCFS")).upper()
                listos = tabla.listos()                            # 1) tomar los procesos en Listo
                if not listos:
                    raise ErrorValidacion("No hay procesos en estado Listo para planificar")

                if algoritmo == "FCFS":                            # 2) aplicar el algoritmo
                    plan = fcfs(listos)
                elif algoritmo == "RR":
                    try:
                        quantum = int(datos.get("quantum", 2))     # si no mandan quantum, usa 2
                    except (TypeError, ValueError):
                        raise ErrorValidacion("El quantum debe ser un número entero")
                    if quantum < 1:
                        raise ErrorValidacion("El quantum debe ser al menos 1")
                    plan = round_robin(listos, quantum)
                else:
                    raise ErrorValidacion("Algoritmo no válido. Use FCFS o RR")
                for p in listos:                                   # 3) los procesos ya "corrieron"
                    p["restante"] = 0
                    tabla.cambiar_estado(p["pid"], "Terminado", f"terminó con {algoritmo}")

                planificaciones.append(plan)                       # 4) guardar y responder
                self.responder(200, plan)

            else:
                self.responder(404, {"error": f"No existe la ruta {r}"})
        except ErrorValidacion as e:
            self.responder(400, {"error": str(e)})


print(f"Servidor escuchando en http://{HOST}:{PORT}  (Ctrl+C para detener)")
servidor = ThreadingHTTPServer((HOST, PORT), Manejador)
servidor.serve_forever()