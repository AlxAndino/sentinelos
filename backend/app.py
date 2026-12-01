#!/usr/bin/env python3
# SentinelOS - servidor de la API REST

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from sentinel.procesos import TablaProcesos, ErrorValidacion
from sentinel.planificador import fcfs, round_robin
from sentinel.memoria import Memoria, ALGORITMOS
from sentinel.archivos import SistemaArchivos                   # NUEVO (etapa 6)

HOST = "127.0.0.1"
PORT = 5000

tabla = TablaProcesos()        # la tabla de procesos vive en la RAM del servidor
memoria = Memoria()            # la RAM simulada de 1024 KB (128 KB para el SO)
disco = SistemaArchivos()      # NUEVO: el disco simulado de 64 bloques con su FAT
planificaciones = []           # aquí guardamos las planificaciones que se ejecuten


# ---------------- reglas que unen procesos y memoria ----------------
def admitir(proceso):
    """Nuevo -> Listo SOLO si hay memoria para el proceso. Si no hay, se queda en Nuevo esperando."""
    if proceso["estado"] != "Nuevo":
        return
    if proceso["memoria_kb"] == 0:
        tabla.cambiar_estado(proceso["pid"], "Listo", "admitido (no pide memoria)")
        return
    bloque = memoria.asignar(proceso["pid"], proceso["memoria_kb"])
    if bloque:
        tabla.cambiar_estado(proceso["pid"], "Listo", f"memoria asignada en {bloque['inicio']} KB")


def admitir_pendientes():
    """Cada vez que se libera memoria, se intenta admitir a los que estaban esperando."""
    for p in tabla.nuevos():
        admitir(p)


def terminar(proceso, motivo):
    """Un proceso termina: cambia de estado y DEVUELVE su memoria al sistema."""
    proceso["restante"] = 0
    tabla.cambiar_estado(proceso["pid"], "Terminado", motivo)
    memoria.liberar(proceso["pid"])
    admitir_pendientes()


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
        r = urlparse(self.path).path
        if r.startswith("/api/"):
            r = r[4:]
        return r.rstrip("/") or "/"

    def parametro(self, nombre):
        """Lee un parámetro de la URL, por ejemplo ?tamano=140 -> "140"."""
        valores = parse_qs(urlparse(self.path).query).get(nombre)
        return valores[0] if valores else None

    # ---------------- peticiones GET (consultar) ----------------
    def do_GET(self):
        r = self.ruta()
        try:
            if r in ("/", "/hola"):
                self.responder(200, {"mensaje": "Hola desde SentinelOS", "estado": "funcionando"})
            elif r == "/procesos":
                self.responder(200, tabla.listar())
            elif r == "/planificar":
                ultima = planificaciones[-1] if planificaciones else None
                self.responder(200, {"ultima": ultima})
            elif r == "/memoria":
                self.responder(200, self.estado_memoria())
            elif r == "/archivos":                                          # NUEVO (etapa 6)
                self.responder(200, disco.estado())
            else:
                self.responder(404, {"error": f"No existe la ruta {r}"})
        except ErrorValidacion as e:
            self.responder(400, {"error": str(e)})

    def estado_memoria(self):
        """Arma la respuesta de GET /memoria: bloques, estadísticas y (opcional) comparación."""
        bloques = []
        for b in memoria.bloques:
            fila = dict(b, libre=b["pid"] is None)         # copia del bloque + campo "libre"
            if isinstance(b["pid"], int):                  # si es de un proceso, agregamos su nombre
                p = tabla.procesos.get(b["pid"])
                fila["nombre"] = p["nombre"] if p else "¿desconocido?"
                fila["estado_proceso"] = p["estado"] if p else None
            bloques.append(fila)
        respuesta = {
            "algoritmo": memoria.algoritmo,
            "algoritmo_nombre": ALGORITMOS[memoria.algoritmo],
            "bloques": bloques,
            "estadisticas": memoria.estadisticas(),
        }
        tamano = self.parametro("tamano")                  # ¿pidieron comparar? /memoria?tamano=140
        if tamano:
            try:
                respuesta["comparacion"] = memoria.comparar(int(tamano))
            except ValueError:
                raise ErrorValidacion("tamano debe ser un número entero")
        return respuesta

    # ---------------- peticiones POST (crear / ejecutar acciones) ----------------
    def do_POST(self):
        r = self.ruta()
        partes = r.split("/")          # "/procesos/100/terminar" -> ["", "procesos", "100", "terminar"]
        try:
            datos = self.leer_json()
            if r == "/procesos":
                proceso = tabla.crear(datos)
                admitir(proceso)                                     # ¿hay memoria para él?
                self.responder(201, proceso)

            elif len(partes) == 4 and partes[1] == "procesos" and partes[3] == "terminar":
                if not partes[2].isdigit():
                    raise ErrorValidacion("El PID debe ser un número")
                proceso = tabla.obtener(int(partes[2]))
                if proceso["estado"] == "Terminado":
                    raise ErrorValidacion("El proceso ya está terminado")
                terminar(proceso, "terminado por el usuario (kill)")
                self.responder(200, proceso)

            elif r == "/planificar":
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
                    terminar(p, f"terminó con {algoritmo}")        #    y devuelven su memoria

                planificaciones.append(plan)                       # 4) guardar y responder
                self.responder(200, plan)

            elif r == "/archivos":                                           # NUEVO (etapa 6)
                try:
                    bloques = int(datos.get("bloques"))
                except (TypeError, ValueError):
                    raise ErrorValidacion("bloques debe ser un número entero")
                self.responder(201, disco.crear(datos.get("nombre"), bloques))

            elif r == "/archivos/eliminar":                                  # NUEVO
                self.responder(200, disco.eliminar(datos.get("nombre")))

            elif r == "/archivos/corromper":                                 # NUEVO (para la demo)
                self.responder(200, disco.corromper(datos.get("nombre"), datos.get("tipo", "bucle")))

            elif r == "/archivos/reparar":                                   # NUEVO
                self.responder(200, disco.reparar(datos.get("nombre")))

            elif r == "/archivos/fsck":                                      # NUEVO
                self.responder(200, disco.fsck())

            elif r == "/memoria/algoritmo":
                algoritmo = datos.get("algoritmo")
                if algoritmo not in ALGORITMOS:
                    raise ErrorValidacion("Algoritmo inválido. Use 'primer' o 'mejor'")
                memoria.algoritmo = algoritmo
                self.responder(200, {"algoritmo": algoritmo, "nombre": ALGORITMOS[algoritmo]})

            elif r == "/memoria/liberar":
                try:
                    pid = int(datos.get("pid"))
                except (TypeError, ValueError):
                    raise ErrorValidacion("pid debe ser un número entero")
                kb = memoria.liberar(pid)
                if kb == 0:
                    raise ErrorValidacion(f"El PID {pid} no tiene memoria asignada")
                admitir_pendientes()
                self.responder(200, {"pid": pid, "liberado_kb": kb})

            else:
                self.responder(404, {"error": f"No existe la ruta {r}"})
        except ErrorValidacion as e:
            self.responder(400, {"error": str(e)})


print(f"Servidor escuchando en http://{HOST}:{PORT}  (Ctrl+C para detener)")
servidor = ThreadingHTTPServer((HOST, PORT), Manejador)
servidor.serve_forever()