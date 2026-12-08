#!/usr/bin/env python3
# SentinelOS - servidor de la API REST

import json
import os
import platform                                                 # NUEVO (etapa 8): datos del sistema real
import sys
import threading                                                # NUEVO (etapa 7): hilos y candados
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from sentinel.procesos import TablaProcesos, ErrorValidacion
from sentinel.planificador import fcfs, round_robin
from sentinel.memoria import Memoria, ALGORITMOS
from sentinel.archivos import SistemaArchivos
from sentinel.alertas import detectar, UMBRAL_BLOQUEO          # NUEVO (etapa 7)
from sentinel.notificador import notificar                     # alertas a Telegram
from sentinel.seguridad import Seguridad                       # BALAM: logs del FortiGate
from sentinel.disponibilidad import Disponibilidad             # BALAM: ping a los equipos

HOST = "127.0.0.1"
PORT = 5000

tabla = TablaProcesos()        # la tabla de procesos vive en la RAM del servidor
memoria = Memoria()            # la RAM simulada de 1024 KB (128 KB para el SO)
disco = SistemaArchivos()      # el disco simulado de 64 bloques con su FAT
seguridad = Seguridad()        # BALAM: recibe y analiza los logs del FortiGate
red = Disponibilidad(os.path.join(os.path.dirname(os.path.abspath(__file__)), "equipos.json"))
PUERTO_SYSLOG = 514           # puerto UDP donde el FortiGate manda sus logs
planificaciones = []           # aquí guardamos las planificaciones que se ejecuten
alertas_activas = {}           # NUEVO: id -> alerta que sigue presente
historial_alertas = []         # NUEVO: registro de alertas detectadas y resueltas
HORA_RESUMEN = (16, 0)         # BALAM: hora del resumen diario por Telegram (16:00)
dia = {"fecha": None, "alertas": [], "enviado": False}   # BALAM: alertas del día para el resumen

# NUEVO: CANDADO (exclusión mutua). Varias peticiones y el monitor corren en HILOS distintos
# al mismo tiempo; el candado garantiza que solo uno a la vez toque los datos compartidos.
candado = threading.RLock()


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


# ---------------- NUEVO (etapa 7): el centinela ----------------
def revisar_alertas():
    """Busca anomalías y anota en el historial cuáles aparecen y cuáles se resuelven."""
    with candado:
        ahora = time.time()
        actuales = detectar(tabla, memoria, disco) + seguridad.detectar() + red.detectar()
        ids_actuales = set()
        for a in actuales:
            ids_actuales.add(a["id"])
            if a["id"] in alertas_activas:
                a["desde"] = alertas_activas[a["id"]]["desde"]       # ya existía: conserva su hora
            else:
                a["desde"] = ahora                                   # alerta NUEVA
                historial_alertas.append(dict(a, evento="detectada", hora=ahora))
                anotar_en_el_dia(a)
                print(f"ALERTA {a['severidad'].upper()}: {a['titulo']} - {a['mensaje']}", flush=True)
                notificar(f"🚨 Balam - {a['titulo']}\n{a['mensaje']}")
            alertas_activas[a["id"]] = a
        for id_ in list(alertas_activas):                             # las que ya no aparecen: resueltas
            if id_ not in ids_actuales:
                resuelta = alertas_activas.pop(id_)
                historial_alertas.append(dict(resuelta, evento="resuelta", hora=ahora))
                print(f"RESUELTA: {resuelta['titulo']}", flush=True)
                notificar(f"✅ Balam - Resuelta: {resuelta['titulo']}")
        del historial_alertas[:-50]                                  # guardar solo las últimas 50
        return actuales


# ---------------- BALAM: resumen diario por Telegram ----------------
def hoy():
    return time.strftime("%Y-%m-%d")


def anotar_en_el_dia(alerta):
    """Guarda las alertas detectadas hoy (se reinicia al cambiar de día)."""
    if dia["fecha"] != hoy():
        dia.update(fecha=hoy(), alertas=[], enviado=False)
    dia["alertas"].append({"titulo": alerta["titulo"], "severidad": alerta["severidad"],
                           "categoria": alerta.get("categoria", "")})


def armar_resumen():
    """Arma el texto del resumen del día con lo que vio Balam desde la medianoche."""
    medianoche = time.mktime(time.strptime(hoy(), "%Y-%m-%d"))
    t = seguridad.totales_desde(medianoche)
    alertas_hoy = dia["alertas"] if dia["fecha"] == hoy() else []
    criticas = sum(1 for a in alertas_hoy if a["severidad"] == "alta")
    equipos = red.resumen()
    caidos = [e["nombre"] for e in equipos["equipos"] if e["estado"] == "caido"]
    bloqueos = seguridad.bloqueos()
    sitios = ", ".join([x["sitio"] for x in bloqueos["sitios"] if x["clase"] == "web"][:3]) or "ninguno"
    apps = ", ".join(y["app"] for y in bloqueos["apps"][:3]) or "ninguna"

    lineas = [f"🐆 Balam · Resumen del {time.strftime('%d/%m/%Y')}", ""]
    lineas.append(f"Alertas detectadas hoy: {len(alertas_hoy)} ({criticas} críticas)")
    lineas.append(f"Intentos de evasión (VPN/proxy): {t['evasion']}")
    lineas.append(f"Amenazas bloqueadas: {t['amenaza']}")
    lineas.append(f"Accesos fallidos: {t['admin-fallido']} al firewall, {t['vpn-fallido']} a la VPN")
    lineas.append(f"Bloqueos a alumnos: {t['web']} a sitios web y {t['app']} a apps")
    lineas.append("")
    lineas.append(f"Equipos en línea ahora: {equipos['conteo']['arriba']} de {equipos['total']}")
    if caidos:
        lineas.append("Sin respuesta: " + ", ".join(caidos[:5]) + (f" y {len(caidos) - 5} más" if len(caidos) > 5 else ""))
    lineas.append("")
    lineas.append(f"Lo más bloqueado en la última hora: {sitios} · Apps: {apps}")
    return "\n".join(lineas)


def revisar_resumen():
    """Envía el resumen una vez al día, a partir de HORA_RESUMEN."""
    if dia["fecha"] != hoy():
        dia.update(fecha=hoy(), alertas=[], enviado=False)
    ahora = time.localtime()
    if not dia["enviado"] and (ahora.tm_hour, ahora.tm_min) >= HORA_RESUMEN:
        dia["enviado"] = True
        texto = armar_resumen()
        print("RESUMEN DIARIO enviado", flush=True)
        notificar(texto)


def monitor():
    """Hilo 'demonio' que revisa el sistema cada 2 segundos, aunque nadie consulte la API."""
    while True:
        try:
            revisar_alertas()
            revisar_resumen()
        except Exception as e:                                       # el centinela nunca debe morir
            print(f"Error en el monitor: {e}", flush=True)
        time.sleep(2)


# ---------------- NUEVO (etapa 7): reiniciar y escenario de demostración ----------------
def reiniciar():
    """Deja todo como recién encendido."""
    tabla.__init__()
    memoria.__init__()
    disco.__init__()
    planificaciones.clear()
    alertas_activas.clear()
    historial_alertas.clear()


def cargar_demo():
    """Carga datos de ejemplo que provocan una alerta de cada tipo."""
    reiniciar()
    for datos in [
        {"nombre": "navegador", "rafaga": 6, "llegada": 0, "memoria_kb": 200},
        {"nombre": "editor", "rafaga": 3, "llegada": 1, "memoria_kb": 90},
        {"nombre": "compilador", "rafaga": 8, "llegada": 2, "memoria_kb": 150},
        {"nombre": "musica", "rafaga": 4, "llegada": 3, "memoria_kb": 60},
        {"nombre": "backup", "rafaga": 5, "llegada": 4, "memoria_kb": 120},
        {"nombre": "impresora", "rafaga": 2, "llegada": 0, "memoria_kb": 40},
        {"nombre": "servicio_viejo", "rafaga": 1, "llegada": 0, "memoria_kb": 100},
    ]:
        admitir(tabla.crear(datos))
    # 'impresora' se bloquea esperando E/S y nunca vuelve -> en unos 5 s pasa a Sospechoso
    impresora = tabla.procesos[105]
    tabla.cambiar_estado(105, "Bloqueado", "esperando a la impresora")
    impresora["bloqueado_desde"] = time.time() - (UMBRAL_BLOQUEO - 5)
    # 'servicio_viejo' termina pero NO libera su memoria -> fuga de memoria
    tabla.cambiar_estado(106, "Terminado", "terminó sin liberar memoria")
    # Archivos: dos sanos, uno en bucle y uno con la cadena rota (deja bloques huérfanos)
    disco.crear("tarea.docx", 5)
    disco.crear("foto.png", 4)
    disco.crear("notas.txt", 6)
    disco.crear("video.mp4", 7)
    disco.corromper("notas.txt", "bucle")
    disco.corromper("video.mp4", "rota")


# BALAM: logs de ejemplo con el mismo formato del FortiGate (para demos sin conexión a la red real)
_DEMO = 'srcip=11.5.4.250 srcname="DEMO-BALAM" srcintf="VLAN5"'
SIMULACIONES = {
    "evasion": [f'<188>type="utm" subtype="app-ctrl" action="block" {_DEMO} app="Psiphon" appcat="Proxy"'] * 4,
    "amenaza": [f'<188>type="utm" subtype="dns" action="redirect" {_DEMO} catdesc="Malicious Websites" '
                f'qname="malware-demo.example"'] * 3,
    "admin": [f'<185>type="event" subtype="system" logdesc="Admin login failed" srcip=203.0.113.{i} '
              f'action="login" status="failed"' for i in range(1, 7)],
}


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

    def log_message(self, formato, *args):
        """NUEVO: solo registra en el log las acciones (POST), no cada consulta GET."""
        if self.command != "GET":
            sys.stderr.write("%s - %s\n" % (self.address_string(), formato % args))

    # ---------------- peticiones GET (consultar) ----------------
    def do_GET(self):
        r = self.ruta()
        with candado:                                                       # NUEVO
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
                elif r == "/archivos":
                    self.responder(200, disco.estado())
                elif r == "/sistema":                                       # NUEVO (etapa 8): datos REALES de la VM
                    u = platform.uname()
                    self.responder(200, {
                        "host": u.node,
                        "kernel": u.release,
                        "distribucion": platform.freedesktop_os_release().get("PRETTY_NAME", u.system),
                        "python": platform.python_version(),
                    })
                elif r == "/seguridad":                                     # BALAM
                    self.responder(200, seguridad.estadisticas())
                elif r == "/seguridad/dispositivos":                        # BALAM: equipos vistos en los logs
                    self.responder(200, seguridad.dispositivos())
                elif r == "/seguridad/bloqueos":                            # BALAM: sitios y apps bloqueados
                    self.responder(200, seguridad.bloqueos())
                elif r == "/seguridad/eventos":                             # BALAM: registro completo
                    limite = int(self.parametro("limite") or 300)
                    self.responder(200, seguridad.lista_eventos(self.parametro("clase"), min(limite, 2000)))
                elif r == "/seguridad/muestras":                            # BALAM: último log de cada tipo
                    self.responder(200, seguridad.muestras)
                elif r == "/equipos":                                       # BALAM
                    self.responder(200, red.resumen())
                elif r == "/alertas":                                       # NUEVO (etapa 7)
                    activas = revisar_alertas()
                    orden = {"alta": 0, "media": 1}
                    self.responder(200, {
                        "total": len(activas),
                        "activas": sorted(activas, key=lambda a: (orden[a["severidad"]], a["desde"])),
                        "historial": list(reversed(historial_alertas[-20:])),
                        "umbral_bloqueo_seg": UMBRAL_BLOQUEO,
                    })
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
        with candado:                                                       # NUEVO
            try:
                datos = self.leer_json()
                if r == "/procesos":
                    proceso = tabla.crear(datos)
                    admitir(proceso)                                     # ¿hay memoria para él?
                    self.responder(201, proceso)

                elif len(partes) == 4 and partes[1] == "procesos":       # /procesos/<pid>/<acción>
                    self.accion_proceso(partes[2], partes[3])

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

                elif r == "/archivos":
                    try:
                        bloques = int(datos.get("bloques"))
                    except (TypeError, ValueError):
                        raise ErrorValidacion("bloques debe ser un número entero")
                    self.responder(201, disco.crear(datos.get("nombre"), bloques))

                elif r == "/archivos/eliminar":
                    self.responder(200, disco.eliminar(datos.get("nombre")))

                elif r == "/archivos/corromper":
                    self.responder(200, disco.corromper(datos.get("nombre"), datos.get("tipo", "bucle")))

                elif r == "/archivos/reparar":
                    self.responder(200, disco.reparar(datos.get("nombre")))

                elif r == "/archivos/fsck":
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

                elif r == "/resumen":                                       # BALAM: enviar el resumen ahora
                    texto = armar_resumen()
                    notificar(texto)
                    self.responder(200, {"mensaje": "Resumen enviado a Telegram", "texto": texto})
                elif r == "/seguridad/simular":                             # BALAM: plan B para demos sin red
                    tipo = datos.get("tipo", "evasion")
                    if tipo not in SIMULACIONES:
                        raise ErrorValidacion(f"tipo debe ser uno de: {', '.join(SIMULACIONES)}")
                    for linea in SIMULACIONES[tipo]:
                        seguridad.registrar(linea)
                    revisar_alertas()
                    self.responder(200, {"mensaje": f"Simulación '{tipo}' enviada al módulo de seguridad"})
                elif r == "/demo":                                         # NUEVO (etapa 7)
                    cargar_demo()
                    self.responder(200, {"mensaje": "Escenario de demostración cargado"})

                elif r == "/reiniciar":                                    # NUEVO (etapa 7)
                    reiniciar()
                    self.responder(200, {"mensaje": "Sistema reiniciado"})

                else:
                    self.responder(404, {"error": f"No existe la ruta {r}"})
            except ErrorValidacion as e:
                self.responder(400, {"error": str(e)})

    def accion_proceso(self, pid_texto, accion):
        """NUEVO: bloquear (espera E/S), desbloquear (E/S terminó) o terminar (kill) un proceso."""
        if not pid_texto.isdigit():
            raise ErrorValidacion("El PID debe ser un número")
        proceso = tabla.obtener(int(pid_texto))
        estado = proceso["estado"]
        if accion == "bloquear":
            if estado != "Listo":
                raise ErrorValidacion(f"Solo se puede bloquear un proceso Listo (está {estado})")
            tabla.cambiar_estado(proceso["pid"], "Bloqueado", "esperando E/S")
            proceso["bloqueado_desde"] = time.time()
        elif accion == "desbloquear":
            if estado not in ("Bloqueado", "Sospechoso"):
                raise ErrorValidacion(f"El proceso no está bloqueado (está {estado})")
            tabla.cambiar_estado(proceso["pid"], "Listo", "E/S completada")
            proceso.pop("bloqueado_desde", None)
        elif accion == "terminar":
            if estado == "Terminado":
                raise ErrorValidacion("El proceso ya está terminado")
            terminar(proceso, "terminado por el usuario (kill)")
        else:
            raise ErrorValidacion("Acción inválida. Use bloquear, desbloquear o terminar")
        self.responder(200, proceso)


try:
    seguridad.iniciar(PUERTO_SYSLOG)                                      # BALAM: escuchar al FortiGate
except OSError as e:
    print(f"No se pudo abrir el puerto syslog {PUERTO_SYSLOG}: {e}", flush=True)
red.iniciar()                                                             # BALAM: ping a los equipos
threading.Thread(target=monitor, daemon=True).start()                   # NUEVO: arranca el centinela
print(f"Servidor escuchando en http://{HOST}:{PORT}  (Ctrl+C para detener)", flush=True)
servidor = ThreadingHTTPServer((HOST, PORT), Manejador)
servidor.serve_forever()
