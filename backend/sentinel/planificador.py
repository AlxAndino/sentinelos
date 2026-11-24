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