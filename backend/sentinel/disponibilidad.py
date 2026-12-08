"""
Módulo de disponibilidad de Balam: revisa con ping si los equipos de la red responden.

Lee la lista de equipos de equipos.json y, cada INTERVALO segundos, hace ping a todos
en paralelo. Si un equipo falla FALLOS_PARA_CAIDO veces seguidas, se considera caído.
"""
import json
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

INTERVALO = 20           # segundos entre cada ronda de pings
FALLOS_PARA_CAIDO = 2    # pings fallidos seguidos para declarar un equipo caído
LATENCIA_ALTA_MS = 150   # milisegundos para avisar que un equipo responde lento
TIPOS_CRITICOS = ("firewall", "switch", "servidor")   # su caída es severidad alta

TIEMPO = re.compile(r"time[=<]([\d.]+)")


def hacer_ping(ip):
    """Hace un ping a la IP. Devuelve la latencia en ms, o None si no respondió."""
    try:
        r = subprocess.run(["ping", "-c", "1", "-W", "1", ip],
                           capture_output=True, text=True, timeout=3)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    if r.returncode != 0:
        return None
    m = TIEMPO.search(r.stdout)
    return float(m.group(1)) if m else 0.0


def alerta(id_, severidad, titulo, mensaje):
    return {"id": id_, "categoria": "disponibilidad", "severidad": severidad,
            "titulo": titulo, "mensaje": mensaje}


def hace(segundos):
    """Convierte segundos en un texto corto: '45 s', '3 min', '2 h'."""
    if segundos < 60:
        return f"{int(segundos)} s"
    if segundos < 3600:
        return f"{int(segundos // 60)} min"
    return f"{segundos / 3600:.1f} h"


class Disponibilidad:
    def __init__(self, ruta="equipos.json"):
        with open(ruta, encoding="utf-8") as f:
            self.equipos = json.load(f)
        for e in self.equipos:
            e.update({"estado": "pendiente", "latencia_ms": None, "fallos": 0,
                      "cambio": time.time(), "ultima_revision": None})
        self.rondas = 0
        self.candado = threading.Lock()

    def revisar(self, equipo):
        latencia = hacer_ping(equipo["ip"])
        with self.candado:
            equipo["ultima_revision"] = time.time()
            if latencia is None:
                equipo["fallos"] += 1
                nuevo = "caido" if equipo["fallos"] >= FALLOS_PARA_CAIDO else equipo["estado"]
            else:
                equipo["fallos"] = 0
                equipo["latencia_ms"] = round(latencia, 1)
                nuevo = "arriba"
            if nuevo != equipo["estado"]:
                equipo["estado"] = nuevo
                equipo["cambio"] = time.time()

    def ronda(self):
        """Hace ping a todos los equipos a la vez (en paralelo)."""
        with ThreadPoolExecutor(max_workers=32) as grupo:
            list(grupo.map(self.revisar, self.equipos))
        self.rondas += 1

    def bucle(self):
        while True:
            try:
                self.ronda()
            except Exception as error:
                print(f"Error en disponibilidad: {error}", flush=True)
            time.sleep(INTERVALO)

    def iniciar(self):
        threading.Thread(target=self.bucle, daemon=True).start()

    def detectar(self):
        """Alertas: equipos críticos caídos (una por equipo) y APs caídos (una por edificio)."""
        alertas = []
        ahora = time.time()
        aps_caidos = {}
        with self.candado:
            for e in self.equipos:
                if e["estado"] == "caido":
                    if e["tipo"] in TIPOS_CRITICOS:
                        alertas.append(alerta(f"caido-{e['ip']}", "alta", f"{e['nombre']} no responde",
                                              f"{e['modelo']} ({e['ip']}) en {e['edificio']} sin respuesta "
                                              f"desde hace {hace(ahora - e['cambio'])}."))
                    else:
                        aps_caidos.setdefault(e["edificio"], []).append(e)
                elif e["estado"] == "arriba" and (e["latencia_ms"] or 0) > LATENCIA_ALTA_MS:
                    alertas.append(alerta(f"lento-{e['ip']}", "media", f"{e['nombre']} responde lento",
                                          f"{e['ip']} tarda {e['latencia_ms']} ms en responder."))
        for edificio, lista in aps_caidos.items():
            nombres = ", ".join(f"{e['nombre'][3:]} ({e['ip']})" for e in lista[:4])
            extra = len(lista) - 4
            alertas.append(alerta(f"aps-{edificio}", "media" if len(lista) < 3 else "alta",
                                  f"{len(lista)} AP(s) sin respuesta · {edificio}",
                                  nombres + (f" y {extra} más." if extra > 0 else ".")))
        return alertas

    def resumen(self):
        """Estado de todos los equipos para el panel."""
        with self.candado:
            lista = [{k: e[k] for k in ("nombre", "ip", "tipo", "modelo", "edificio",
                                         "estado", "latencia_ms", "cambio")} for e in self.equipos]
        conteo = {"arriba": 0, "caido": 0, "pendiente": 0}
        for e in lista:
            conteo[e["estado"]] += 1
        return {"total": len(lista), "conteo": conteo, "rondas": self.rondas,
                "intervalo_seg": INTERVALO, "equipos": lista}
