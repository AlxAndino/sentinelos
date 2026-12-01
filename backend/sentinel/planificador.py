"""
Algoritmos de planificación de CPU de SentinelOS.

Fórmulas:
  tiempo de retorno = tiempo en que termina - tiempo de llegada
  tiempo de espera  = tiempo de retorno - ráfaga
"""


def fcfs(procesos):
    """
    FCFS (First Come, First Served): como la fila del banco.
    El primero en llegar es el primero en usar la CPU, y la usa hasta terminar.
    """
    # PASO 1: ordenar la fila por tiempo de llegada (si empatan, por PID)
    fila = sorted(procesos, key=lambda p: (p["llegada"], p["pid"]))

    reloj = 0          # el "reloj" de la CPU: empieza en 0
    gantt = []         # aquí guardamos los tramos del diagrama de Gantt
    resultados = []    # aquí guardamos los tiempos de cada proceso

    # PASO 2: atender a cada proceso, uno por uno, en el orden de la fila
    for p in fila:
        # Si el proceso todavía no ha llegado, la CPU se queda sin hacer nada (ociosa)
        if reloj < p["llegada"]:
            gantt.append({"pid": None, "inicio": reloj, "fin": p["llegada"]})
            reloj = p["llegada"]

        # PASO 3: el proceso usa la CPU toda su ráfaga (un tramo del Gantt)
        inicio = reloj
        fin = reloj + p["rafaga"]
        gantt.append({"pid": p["pid"], "inicio": inicio, "fin": fin})
        reloj = fin                      # el reloj avanza hasta que el proceso termina

        # PASO 4: calcular sus tiempos con las fórmulas
        retorno = fin - p["llegada"]
        espera = retorno - p["rafaga"]
        resultados.append({
            "pid": p["pid"],
            "nombre": p["nombre"],
            "llegada": p["llegada"],
            "rafaga": p["rafaga"],
            "termina": fin,
            "retorno": retorno,
            "espera": espera,
        })

    return resumen("FCFS", gantt, resultados)


def resumen(algoritmo, gantt, resultados, quantum=None):
    """PASO 5: arma el resultado final y calcula los promedios."""
    n = len(resultados)
    return {
        "algoritmo": algoritmo,
        "quantum": quantum,
        "orden": [tramo["pid"] for tramo in gantt if tramo["pid"] is not None],
        "gantt": gantt,
        "resultados": sorted(resultados, key=lambda r: r["pid"]),
        "promedio_espera": round(sum(r["espera"] for r in resultados) / n, 2),
        "promedio_retorno": round(sum(r["retorno"] for r in resultados) / n, 2),
    }

def round_robin(procesos, quantum):
    """
    Round Robin: los procesos usan la CPU por turnos de máximo `quantum` unidades.
    Si no terminan en su turno, vuelven al final de la cola (es expropiativo).
    """
    # Los procesos que todavía no llegan, ordenados por tiempo de llegada
    por_llegar = sorted(procesos, key=lambda p: (p["llegada"], p["pid"]))
    restante = {p["pid"]: p["rafaga"] for p in procesos}   # cuánto le falta a cada uno
    cola = []          # la cola de listos
    reloj = 0
    gantt = []
    termina = {}       # PID -> momento en que terminó

    def llegan_hasta(t):
        """Pasa a la cola todos los procesos que ya llegaron en el tiempo t."""
        while por_llegar and por_llegar[0]["llegada"] <= t:
            cola.append(por_llegar.pop(0))

    llegan_hasta(reloj)
    while cola or por_llegar:              # mientras quede alguien por atender
        if not cola:                       # nadie en la cola: CPU ociosa hasta la próxima llegada
            siguiente = por_llegar[0]["llegada"]
            gantt.append({"pid": None, "inicio": reloj, "fin": siguiente})
            reloj = siguiente
            llegan_hasta(reloj)

        # PASO 1: sacar al primero de la cola
        p = cola.pop(0)

        # PASO 2: usa la CPU un quantum (o menos, si le falta poco)
        uso = min(quantum, restante[p["pid"]])
        gantt.append({"pid": p["pid"], "inicio": reloj, "fin": reloj + uso})
        reloj += uso
        restante[p["pid"]] -= uso

        # PASO 3: los que llegaron durante este turno entran a la cola
        llegan_hasta(reloj)

        # PASO 4: si no terminó, vuelve al FINAL de la cola; si terminó, anotamos cuándo
        if restante[p["pid"]] > 0:
            cola.append(p)
        else:
            termina[p["pid"]] = reloj

    # PASO 5: calcular los tiempos con las mismas fórmulas que en FCFS
    resultados = []
    for p in procesos:
        retorno = termina[p["pid"]] - p["llegada"]
        resultados.append({
            "pid": p["pid"],
            "nombre": p["nombre"],
            "llegada": p["llegada"],
            "rafaga": p["rafaga"],
            "termina": termina[p["pid"]],
            "retorno": retorno,
            "espera": retorno - p["rafaga"],
        })

    return resumen("RR", gantt, resultados, quantum)