"""
Detector de anomalías de SentinelOS: "el centinela".

Revisa procesos, memoria y archivos y devuelve una lista de alertas.
Cada alerta es una ficha así:
    {"id": "zombie-105", "categoria": "procesos", "severidad": "alta",
     "titulo": "Proceso colgado (posible zombie)", "mensaje": "PID 105 lleva 25 s bloqueado..."}

Reglas (umbrales configurables abajo):
  PROCESOS  - bloqueado más de UMBRAL_BLOQUEO segundos -> pasa a "Sospechoso"
            - en Nuevo esperando memoria (no cabe en ningún hueco)
  MEMORIA   - menos de UMBRAL_LIBRE % libre            -> memoria casi llena
            - 3+ huecos y fragmentación > UMBRAL_FRAG %  -> memoria fragmentada
            - bloques de un proceso que ya terminó     -> posible fuga de memoria
  ARCHIVOS  - cadena en bucle o rota                   -> posible corrupción
            - bloques huérfanos
"""
import time

UMBRAL_BLOQUEO = 20     # segundos bloqueado para considerar un proceso sospechoso
UMBRAL_LIBRE = 10       # % mínimo de memoria libre
UMBRAL_FRAG = 50        # % máximo de fragmentación externa


def alerta(id_, categoria, severidad, titulo, mensaje):
    return {"id": id_, "categoria": categoria, "severidad": severidad,
            "titulo": titulo, "mensaje": mensaje}


def detectar(tabla, memoria, disco):
    """Revisa todo el sistema y devuelve la lista de alertas actuales."""
    alertas = []
    ahora = time.time()

    # ---------- 1) PROCESOS ----------
    for p in tabla.procesos.values():
        segundos = ahora - p.get("bloqueado_desde", ahora)
        if p["estado"] == "Bloqueado" and segundos > UMBRAL_BLOQUEO:
            tabla.cambiar_estado(p["pid"], "Sospechoso", f"bloqueado más de {UMBRAL_BLOQUEO} s")
        if p["estado"] == "Sospechoso":
            alertas.append(alerta(f"zombie-{p['pid']}", "procesos", "alta",
                                  "Proceso colgado (posible zombie)",
                                  f"PID {p['pid']} ({p['nombre']}) lleva {int(segundos)} s bloqueado sin avanzar."))
        if p["estado"] == "Nuevo" and p["memoria_kb"] > 0:
            alertas.append(alerta(f"sinmem-{p['pid']}", "memoria", "media",
                                  "Proceso esperando memoria",
                                  f"PID {p['pid']} ({p['nombre']}) pide {p['memoria_kb']} KB y no cabe en ningún hueco."))

    # ---------- 2) MEMORIA ----------
    st = memoria.estadisticas()
    if st["porcentaje_libre"] < UMBRAL_LIBRE:
        alertas.append(alerta("mem-llena", "memoria", "alta", "Memoria casi llena",
                              f"Solo queda {st['libre_kb']} KB libre ({st['porcentaje_libre']} %)."))
    if st["huecos"] >= 3 and st["fragmentacion_externa"] > UMBRAL_FRAG:
        alertas.append(alerta("mem-frag", "memoria", "media", "Memoria muy fragmentada",
                              f"{st['libre_kb']} KB libres en {st['huecos']} huecos; el mayor es de "
                              f"{st['mayor_hueco_kb']} KB (fragmentación {st['fragmentacion_externa']} %)."))
    for b in memoria.bloques:
        if isinstance(b["pid"], int):                      # bloque de un proceso (no del SO, no libre)
            p = tabla.procesos.get(b["pid"])
            if p is None or p["estado"] == "Terminado":
                razon = "no existe" if p is None else "ya terminó"
                alertas.append(alerta(f"fuga-{b['pid']}", "memoria", "alta", "Posible fuga de memoria",
                                      f"Hay {b['tamano']} KB asignados al PID {b['pid']}, que {razon} "
                                      f"y nunca liberó su memoria."))

    # ---------- 3) ARCHIVOS ----------
    for nombre in sorted(disco.directorio):
        r = disco.recorrer(nombre)
        if r["estado"] == "BUCLE":
            alertas.append(alerta(f"fat-bucle-{nombre}", "archivos", "alta", "Cadena de bloques en bucle",
                                  f"'{nombre}': {r['detalle']}. Posible corrupción."))
        elif r["estado"] == "ROTA":
            alertas.append(alerta(f"fat-rota-{nombre}", "archivos", "alta", "Cadena de bloques rota",
                                  f"'{nombre}': {r['detalle']}. Posible corrupción."))
    huerfanos = disco.huerfanos()
    if huerfanos:
        alertas.append(alerta("fat-huerfanos", "archivos", "media", "Bloques huérfanos",
                              f"{len(huerfanos)} bloque(s) ocupados que ningún archivo usa: {huerfanos}."))

    return alertas