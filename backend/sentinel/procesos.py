"""
Módulo de procesos de SentinelOS.

Cada proceso simulado es un diccionario parecido al PCB
(Process Control Block) que usa un sistema operativo real.
La clase TablaProcesos hace el papel de la "tabla de procesos" del SO.
"""
import time

ESTADOS = ["Nuevo", "Listo", "Ejecución", "Bloqueado", "Terminado", "Sospechoso"]


class ErrorValidacion(Exception):
    """Se lanza cuando los datos que envía el usuario no son válidos."""


class TablaProcesos:
    def __init__(self):
        self.procesos = {}          # diccionario: PID -> proceso
        self.siguiente_pid = 100    # PID que se asigna si el usuario no manda uno

    def crear(self, datos):
        """Crea un proceso nuevo a partir de los datos recibidos en el POST. Queda en estado Nuevo."""
        try:
            pid = int(datos.get("pid") or self.siguiente_pid)
            rafaga = int(datos.get("rafaga"))
            prioridad = int(datos.get("prioridad", 1))
            llegada = int(datos.get("llegada", 0))
            memoria_kb = int(datos.get("memoria_kb", 0))
        except (TypeError, ValueError):
            raise ErrorValidacion("pid, rafaga, prioridad, llegada y memoria_kb deben ser números enteros")

        if rafaga < 1:
            raise ErrorValidacion("La ráfaga debe ser al menos 1")
        if llegada < 0:
            raise ErrorValidacion("La llegada no puede ser negativa")
        if memoria_kb < 0 or memoria_kb > 1024:
            raise ErrorValidacion("La memoria debe estar entre 0 y 1024 KB")
        if pid in self.procesos:
            raise ErrorValidacion(f"Ya existe un proceso con PID {pid}")

        proceso = {                                  # <- la "ficha" (PCB) del proceso
            "pid": pid,
            "nombre": (datos.get("nombre") or f"proc{pid}").strip(),
            "prioridad": prioridad,
            "rafaga": rafaga,          # tiempo total de CPU que necesita
            "restante": rafaga,        # cuánto le falta (bajará al planificar)
            "llegada": llegada,        # en qué momento llega a la cola de listos
            "memoria_kb": memoria_kb,  # cuánta RAM necesita
            "estado": "Nuevo",
            "historial": [],           # registro de sus cambios de estado
        }
        self.procesos[pid] = proceso
        self.siguiente_pid = max(self.siguiente_pid, pid + 1)
        self.cambiar_estado(pid, "Nuevo", "creado")
        # Ya NO pasa directo a Listo: app.py lo admite solo si hay memoria para él.
        return proceso

    def obtener(self, pid):
        """Devuelve un proceso por su PID o da error si no existe."""
        if pid not in self.procesos:
            raise ErrorValidacion(f"No existe el proceso con PID {pid}")
        return self.procesos[pid]

    def cambiar_estado(self, pid, nuevo_estado, motivo=""):
        """Cambia el estado de un proceso y lo anota en su historial."""
        if nuevo_estado not in ESTADOS:
            raise ErrorValidacion(f"Estado inválido: {nuevo_estado}")
        proceso = self.procesos[pid]
        proceso["estado"] = nuevo_estado
        proceso["cambio_estado"] = time.time()       # hora del cambio (segundos)
        proceso["historial"].append({"estado": nuevo_estado, "motivo": motivo})

    def listar(self):
        """Devuelve los procesos ordenados por PID y un conteo por estado."""
        lista = sorted(self.procesos.values(), key=lambda p: p["pid"])
        conteo = {estado: 0 for estado in ESTADOS}
        for p in lista:
            conteo[p["estado"]] += 1
        return {"procesos": lista, "conteo": conteo}

    def listos(self):
        """Devuelve los procesos que están en estado Listo (los que pueden usar la CPU)."""
        return [p for p in self.procesos.values() if p["estado"] == "Listo"]

    def nuevos(self):
        """Devuelve los procesos en estado Nuevo (esperando memoria), del más viejo al más nuevo."""
        return sorted([p for p in self.procesos.values() if p["estado"] == "Nuevo"],
                      key=lambda p: p["pid"])