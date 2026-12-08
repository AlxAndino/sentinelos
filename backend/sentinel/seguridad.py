"""
Módulo de seguridad de Balam: recibe los logs del FortiGate por syslog
y los convierte en pocas alertas entendibles.

Flujo:  FortiGate --(UDP 514)--> escuchar() --> registrar() --> detectar()
"""
import re
import socket
import threading
import time
from collections import Counter, deque

VENTANA = 600              # segundos (10 min) que se miran hacia atrás
MIN_EVASION = 3            # intentos de VPN/proxy de un mismo equipo
MIN_WEB = 50               # bloqueos web de un mismo equipo (sin contar publicidad)
MIN_VPN_FALLIDO = 5        # logins fallidos a la VPN desde una misma IP
MIN_ADMIN_FALLIDO = 3      # logins fallidos de administrador al FortiGate
MAX_EQUIPOS_EN_ALERTA = 3  # cuántos equipos se nombran en una alerta agrupada

# Interfaz del FortiGate -> (nombre legible, perfil)
#   alumnos:         se vigila todo (evasión, sitios bloqueados, amenazas)
#   personal:        solo seguridad (amenazas); no se vigila su navegación
#   infraestructura: solo seguridad (amenazas a servidores y equipos de IT)
ZONAS = {
    "VLAN4": ("Student Media 1", "alumnos"),
    "VLAN5": ("Student Media 2", "alumnos"),
    "VLAN9": ("Student Primaria", "alumnos"),
    "Labotorios": ("LABS", "alumnos"),
    "VLAN132": ("Wireless Teacher", "personal"),
    "VLAN131": ("Desktop Teacher", "personal"),
    "VLAN3": ("Administración", "personal"),
    "SRV-LAB": ("Servidores y Monitoreo", "infraestructura"),
    "lan": ("LAN IT", "infraestructura"),
}
PERFIL_POR_DEFECTO = "personal"          # VLANs no listadas: solo seguridad
SOLO_ALUMNOS = ("evasion", "web", "app")  # eventos de navegación que solo aplican a alumnos

PALABRAS_EVASION = re.compile(r"\b(vpn|proxy|tor|psiphon|ultrasurf|hotspot|wireguard|openvpn|"
                              r"softether|lantern|proxy avoidance)\b", re.IGNORECASE)

# Categorías que se bloquean solas (las apps las piden en segundo plano): no son "insistencia"
IGNORAR_WEB = ("advertising", "web analytics", "content servers", "information technology")
# Dominios de programas que se reportan solos (no es un alumno insistiendo)
IGNORAR_DOMINIOS = ("360totalsecurity.com", "360safe.com", "msftconnecttest.com")

# Amenazas de severidad media (sospechosas, no confirmadas)
AMENAZAS_MEDIAS = ("newly observed domain", "newly registered domain", "dynamic dns", "tcp.")

# Categorías del filtro web/DNS que sí son amenazas
CATEGORIAS_PELIGROSAS = ("malicious websites", "phishing", "spam urls", "dynamic dns",
                         "newly observed domain", "newly registered domain", "botnet",
                         "malware", "command and control", "crypto")

PATRON = re.compile(r'(\w+)=("([^"]*)"|\S+)')


def parsear(linea):
    """Convierte un log 'clave=valor clave="valor"' en un diccionario."""
    datos = {}
    for m in PATRON.finditer(linea):
        datos[m.group(1)] = m.group(3) if m.group(3) is not None else m.group(2)
    return datos


def es_peligrosa(categoria):
    c = categoria.lower()
    return any(p in c for p in CATEGORIAS_PELIGROSAS + AMENAZAS_MEDIAS)


def clasificar(d):
    """Decide qué tipo de evento es un log. Devuelve None si no nos interesa."""
    tipo, sub = d.get("type"), d.get("subtype")
    accion = d.get("action", "")
    desc = d.get("logdesc", "").lower()
    categoria = d.get("catdesc", "")
    if tipo == "utm" and sub == "app-ctrl" and accion == "block":
        if PALABRAS_EVASION.search(f"{d.get('app', '')} {d.get('appcat', '')}"):
            return "evasion"
        return "app"
    if tipo == "utm" and sub in ("webfilter", "dns") and accion in ("blocked", "block", "redirect"):
        if es_peligrosa(categoria):
            return "amenaza"
        if PALABRAS_EVASION.search(categoria):
            return "evasion"
        sitio = (d.get("hostname") or d.get("qname") or "").lower()
        if categoria.lower() in IGNORAR_WEB or sitio.endswith(IGNORAR_DOMINIOS):
            return None
        return "web"
    if tipo == "utm" and sub in ("ips", "virus", "anomaly"):
        if accion in ("blocked", "block", "dropped", "detected", "reset", "clear_session"):
            return "amenaza"
    if tipo == "event" and sub == "vpn" and "fail" in desc:
        return "vpn-fallido"
    if tipo == "event" and sub == "system" and "login" in desc and "fail" in desc:
        return "admin-fallido"
    return None


def detalle_de(d):
    """El dato más útil para mostrar de un log."""
    if d.get("subtype") in ("webfilter", "dns"):
        return d.get("catdesc") or d.get("qname") or d.get("hostname", "")
    return (d.get("app") or d.get("attack") or d.get("virus") or d.get("catdesc")
            or d.get("qname") or d.get("hostname") or d.get("logdesc", ""))


def alerta(id_, severidad, titulo, mensaje):
    return {"id": id_, "categoria": "seguridad", "severidad": severidad,
            "titulo": titulo, "mensaje": mensaje}


class Seguridad:
    def __init__(self):
        self.eventos = deque(maxlen=30000)  # eventos interesantes recientes (sin "app")
        self.por_minuto = Counter()         # (minuto, clase) -> cuántos, para estadísticas
        self.nombres = {}                   # IP -> nombre del equipo (aprendido de los logs)
        self.muestras = {}                  # último log crudo de cada clase (para revisar)
        self.vistos = {}                    # IP -> dispositivo interno visto en los logs
        self.apps_min = {}                  # minuto -> Counter de (app, zona) bloqueadas
        self.recibidos = 0
        self.ultimo = None
        self.candado = threading.Lock()

    def registrar(self, linea):
        """Procesa una línea de log: la cuenta y, si es interesante, la guarda."""
        d = parsear(linea)
        ahora = time.time()
        with self.candado:
            self.recibidos += 1
            self.ultimo = ahora
            ip = d.get("srcip") or d.get("remip") or "?"
            if d.get("srcname"):
                self.nombres[ip] = d["srcname"]
            clase = clasificar(d)
            interfaz = d.get("srcintf", "")
            zona, perfil = ZONAS.get(interfaz, (interfaz or "Internet", PERFIL_POR_DEFECTO))
            if clase in SOLO_ALUMNOS and perfil != "alumnos":
                clase = None
            interno = interfaz in ZONAS or d.get("srcintfrole") == "lan"
            if interno and d.get("srcip"):
                self._ver_dispositivo(d["srcip"], zona, perfil, clase, ahora)
            if not clase:
                return
            minuto = int(ahora // 60)
            self.por_minuto[(minuto, clase)] += 1
            self.muestras[clase] = linea.strip()[:600]
            if clase == "app":                  # demasiados para guardarlos uno por uno: solo se cuentan
                self.apps_min.setdefault(minuto, Counter())[(d.get("app", "?"), zona)] += 1
                for viejo in [m for m in self.apps_min if m < minuto - 60]:
                    del self.apps_min[viejo]
                return
            self.eventos.append({
                "hora": ahora, "clase": clase, "srcip": ip, "zona": zona, "perfil": perfil,
                "detalle": detalle_de(d), "pais": d.get("srccountry", ""),
                "usuario": d.get("user", ""),
                "sitio": d.get("hostname") or d.get("qname") or "",
                "categoria": d.get("catdesc") or d.get("appcat") or "",
            })

    def _ver_dispositivo(self, ip, zona, perfil, clase, ahora):
        """Anota que un equipo interno apareció en los logs (para la lista de dispositivos)."""
        v = self.vistos.get(ip)
        if v is None:
            if len(self.vistos) > 20000:    # límite de seguridad: olvida a los que no se ven hace 24 h
                for vieja in [k for k, x in self.vistos.items() if x["ultimo"] < ahora - 86400]:
                    del self.vistos[vieja]
            v = self.vistos[ip] = {"ip": ip, "zona": zona, "perfil": perfil, "primero": ahora,
                                   "ultimo": ahora, "logs": 0, "bloqueos": 0, "evasion": 0, "amenazas": 0}
        v["ultimo"] = ahora
        v["zona"], v["perfil"] = zona, perfil
        v["logs"] += 1
        if clase in ("web", "app"):
            v["bloqueos"] += 1
        elif clase == "evasion":
            v["evasion"] += 1
        elif clase == "amenaza":
            v["amenazas"] += 1

    def nombre(self, ip):
        n = self.nombres.get(ip)
        return f"{n} ({ip})" if n else ip

    def recientes(self, segundos=VENTANA):
        limite = time.time() - segundos
        with self.candado:
            return [e for e in self.eventos if e["hora"] >= limite]

    def detectar(self):
        """Aplica las reglas sobre los últimos 10 minutos y devuelve alertas agrupadas."""
        alertas = []
        grupos = {}
        for e in self.recientes():
            grupos.setdefault(e["clase"], []).append(e)

        def por_ip(eventos):
            r = {}
            for e in eventos:
                r.setdefault(e["srcip"], []).append(e)
            return r

        # 1) Evasión: agrupada por zona, nombrando a los equipos
        evasores = {}
        for ip, lista in por_ip(grupos.get("evasion", [])).items():
            if len(lista) >= MIN_EVASION:
                evasores.setdefault(lista[-1]["zona"], []).append((len(lista), ip, lista))
        for zona, equipos in evasores.items():
            equipos.sort(reverse=True)
            partes = []
            for n, ip, lista in equipos[:MAX_EQUIPOS_EN_ALERTA]:
                apps = ", ".join(sorted({e["detalle"] for e in lista if e["detalle"]}))
                partes.append(f"{self.nombre(ip)}: {n} ({apps})")
            extra = len(equipos) - MAX_EQUIPOS_EN_ALERTA
            texto = "; ".join(partes) + (f"; y {extra} más" if extra > 0 else "")
            alertas.append(alerta(f"evasion-{zona}", "alta", f"Intento de evadir el filtro (VPN/proxy) · {zona}",
                                  f"{len(equipos)} equipo(s) en 10 min. {texto}."))

        # 2) Insistencia en sitios bloqueados: una alerta por zona con los equipos principales
        insistentes = {}
        for ip, lista in por_ip(grupos.get("web", [])).items():
            if len(lista) >= MIN_WEB:
                insistentes.setdefault(lista[-1]["zona"], []).append((len(lista), ip, lista))
        for zona, equipos in insistentes.items():
            equipos.sort(reverse=True)
            partes = []
            for n, ip, lista in equipos[:MAX_EQUIPOS_EN_ALERTA]:
                cat = Counter(e["detalle"] for e in lista).most_common(1)[0][0]
                partes.append(f"{self.nombre(ip)}: {n} ({cat})")
            extra = len(equipos) - MAX_EQUIPOS_EN_ALERTA
            texto = "; ".join(partes) + (f"; y {extra} más" if extra > 0 else "")
            alertas.append(alerta(f"web-{zona}", "media", f"Insistencia en sitios bloqueados · {zona}",
                                  f"{len(equipos)} equipo(s) con más de {MIN_WEB} bloqueos en 10 min. {texto}."))

        # 3) Amenazas: agrupadas por zona y tipo de amenaza
        amenazas = {}
        for e in grupos.get("amenaza", []):
            amenazas.setdefault((e["zona"], e["detalle"] or "Sin detalle"), []).append(e)
        for (zona, detalle), lista in amenazas.items():
            ips = Counter(e["srcip"] for e in lista)
            nombres = ", ".join(self.nombre(ip) for ip, _ in ips.most_common(MAX_EQUIPOS_EN_ALERTA))
            extra = len(ips) - MAX_EQUIPOS_EN_ALERTA
            sev = "media" if detalle.lower().startswith(AMENAZAS_MEDIAS) else "alta"
            alertas.append(alerta(f"amenaza-{zona}-{detalle}", sev, f"Amenaza detectada · {zona}",
                                  f"{detalle}: {len(lista)} evento(s) de {len(ips)} equipo(s) en 10 min. "
                                  f"{nombres}" + (f" y {extra} más." if extra > 0 else ".")))

        # 4) Accesos fallidos (VPN y administración): por IP y en total
        for clase, minimo, ident, titulo, que in (
                ("vpn-fallido", MIN_VPN_FALLIDO, "vpnbf", "Posible fuerza bruta a la VPN", "a la VPN"),
                ("admin-fallido", MIN_ADMIN_FALLIDO, "adminbf", "Intentos fallidos de entrar al FortiGate",
                 "de administrador")):
            lista = grupos.get(clase, [])
            ips = Counter(e["srcip"] for e in lista)
            if lista and (len(lista) >= minimo * 2 or ips.most_common(1)[0][1] >= minimo):
                origen = ", ".join(f"{ip} ({n})" for ip, n in ips.most_common(MAX_EQUIPOS_EN_ALERTA))
                alertas.append(alerta(ident, "alta", titulo,
                                      f"{len(lista)} logins fallidos {que} en 10 min desde {len(ips)} "
                                      f"IP(s). Principales: {origen}."))
        return alertas

    def estadisticas(self):
        """Resumen para el panel: totales de la última hora y equipos con más bloqueos."""
        minuto = int(time.time() // 60)
        clases = ("evasion", "web", "app", "amenaza", "vpn-fallido", "admin-fallido")
        with self.candado:
            ultima_hora = {c: sum(self.por_minuto.get((m, c), 0) for m in range(minuto - 59, minuto + 1))
                           for c in clases}
        eventos = self.recientes(3600)
        bloqueos = Counter((e["srcip"], e["zona"]) for e in eventos if e["clase"] in ("web", "evasion"))
        return {
            "logs_recibidos": self.recibidos,
            "ultimo_log_hace": None if self.ultimo is None else round(time.time() - self.ultimo, 1),
            "ultima_hora": ultima_hora,
            "top_equipos": [{"ip": ip, "equipo": self.nombres.get(ip, ""), "zona": z, "bloqueos": n}
                            for (ip, z), n in bloqueos.most_common(5)],
            "ultimos": [dict(e, equipo=self.nombres.get(e["srcip"], ""))
                        for e in reversed([e for e in eventos if e["clase"] != "web"][-15:])],
        }

    def totales_desde(self, desde):
        """Cuántos eventos de cada tipo hubo desde un momento dado (para el resumen diario)."""
        minuto = int(desde // 60)
        totales = Counter()
        with self.candado:
            for (m, clase), n in self.por_minuto.items():
                if m >= minuto:
                    totales[clase] += n
        return totales

    # ---------- vistas de detalle para la sección "Explorar" del panel ----------
    def dispositivos(self, segundos=3600):
        """Equipos internos que aparecieron en los logs en la última hora."""
        limite = time.time() - segundos
        with self.candado:
            lista = [dict(v, nombre=self.nombres.get(v["ip"], "")) for v in self.vistos.values()
                     if v["ultimo"] >= limite]
        lista.sort(key=lambda v: v["ultimo"], reverse=True)
        return {"total": len(lista), "dispositivos": lista}

    def bloqueos(self, segundos=3600, limite=300):
        """Sitios y aplicaciones bloqueados en la última hora, de más a menos veces."""
        sitios = {}
        for e in self.recientes(segundos):
            if e["clase"] not in ("web", "evasion", "amenaza") or e["perfil"] != "alumnos" and e["clase"] != "amenaza":
                continue
            clave = e.get("sitio") or e["detalle"] or "sin detalle"
            x = sitios.setdefault(clave, {"sitio": clave, "categoria": e.get("categoria") or e["detalle"],
                                          "clase": e["clase"], "veces": 0, "equipos": set(),
                                          "zonas": set(), "ultimo": 0})
            x["veces"] += 1
            x["equipos"].add(e["srcip"])
            x["zonas"].add(e["zona"])
            x["ultimo"] = max(x["ultimo"], e["hora"])
        lista_sitios = sorted(sitios.values(), key=lambda x: x["veces"], reverse=True)[:limite]
        for x in lista_sitios:
            x["equipos"] = len(x["equipos"])
            x["zonas"] = sorted(x["zonas"])

        desde = int((time.time() - segundos) // 60)
        apps = {}
        with self.candado:
            for minuto, contador in self.apps_min.items():
                if minuto < desde:
                    continue
                for (app, zona), n in contador.items():
                    y = apps.setdefault(app, {"app": app, "veces": 0, "zonas": set()})
                    y["veces"] += n
                    y["zonas"].add(zona)
        lista_apps = sorted(apps.values(), key=lambda y: y["veces"], reverse=True)[:limite]
        for y in lista_apps:
            y["zonas"] = sorted(y["zonas"])
        return {"sitios": lista_sitios, "apps": lista_apps}

    def lista_eventos(self, clase=None, limite=300):
        """Registro de eventos relevantes, del más reciente al más antiguo."""
        eventos = self.recientes(3600)
        if clase:
            eventos = [e for e in eventos if e["clase"] == clase]
        return {"eventos": [dict(e, equipo=self.nombres.get(e["srcip"], ""))
                            for e in reversed(eventos[-limite:])]}

    def escuchar(self, puerto=514):
        """Hilo que recibe los logs del FortiGate por UDP."""
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", puerto))
        print(f"Escuchando syslog en UDP {puerto}", flush=True)
        while True:
            datos, _ = sock.recvfrom(65535)
            self.registrar(datos.decode("utf-8", errors="replace"))

    def iniciar(self, puerto=514):
        threading.Thread(target=self.escuchar, args=(puerto,), daemon=True).start()
