"""
Módulo de memoria de SentinelOS: particiones dinámicas.

La RAM simulada es una lista de BLOQUES contiguos, de 0 KB hasta 1024 KB.
Cada bloque es una ficha así:
    {"inicio": 128, "tamano": 200, "pid": 100}    <- ocupado por el proceso 100
    {"inicio": 328, "tamano": 100, "pid": None}   <- libre (un "hueco")

Algoritmos para elegir hueco cuando un proceso pide memoria:
  - Primer Ajuste (first fit): el PRIMER hueco donde cabe.
  - Mejor Ajuste  (best fit):  el hueco MÁS PEQUEÑO donde cabe.
"""

ALGORITMOS = {"primer": "Primer Ajuste", "mejor": "Mejor Ajuste"}


class Memoria:
    def __init__(self, total_kb=1024, so_kb=128):
        self.total = total_kb
        self.algoritmo = "primer"                 # algoritmo por defecto
        self.bloques = [
            {"inicio": 0, "tamano": so_kb, "pid": "SO"},                 # reservado para el SO
            {"inicio": so_kb, "tamano": total_kb - so_kb, "pid": None},  # todo lo demás, libre
        ]

    def elegir_hueco(self, tamano, algoritmo=None):
        """Devuelve la POSICIÓN del hueco elegido, o None si el proceso no cabe en ninguno."""
        algoritmo = algoritmo or self.algoritmo
        # PASO 1: buscar todos los huecos libres donde el proceso CABE
        candidatos = [i for i, b in enumerate(self.bloques)
                      if b["pid"] is None and b["tamano"] >= tamano]
        if not candidatos:
            return None
        # PASO 2: escoger uno según el algoritmo
        if algoritmo == "primer":
            return candidatos[0]                                          # el primero de la lista
        return min(candidatos, key=lambda i: self.bloques[i]["tamano"])   # el más pequeño

    def asignar(self, pid, tamano, algoritmo=None):
        """Le da `tamano` KB al proceso. Devuelve el bloque asignado o None si no hay espacio."""
        i = self.elegir_hueco(tamano, algoritmo)
        if i is None:
            return None
        hueco = self.bloques[i]
        nuevo = {"inicio": hueco["inicio"], "tamano": tamano, "pid": pid}
        sobrante = hueco["tamano"] - tamano
        # PASO 3: el hueco se PARTE en dos: lo que usa el proceso y lo que sobra (sigue libre)
        if sobrante > 0:
            resto = {"inicio": hueco["inicio"] + tamano, "tamano": sobrante, "pid": None}
            self.bloques[i:i + 1] = [nuevo, resto]
        else:
            self.bloques[i] = nuevo
        return nuevo

    def liberar(self, pid):
        """Marca como libres los bloques del proceso y une los huecos vecinos. Devuelve KB liberados."""
        liberado = 0
        for b in self.bloques:
            if b["pid"] == pid:
                b["pid"] = None
                liberado += b["tamano"]
        self.fusionar_huecos()
        return liberado

    def fusionar_huecos(self):
        """Si dos huecos quedan juntos, se unen en uno solo más grande."""
        resultado = []
        for b in self.bloques:
            if resultado and resultado[-1]["pid"] is None and b["pid"] is None:
                resultado[-1]["tamano"] += b["tamano"]          # se suma al hueco anterior
            else:
                resultado.append(b)
        self.bloques = resultado

    def estadisticas(self):
        """Cuánta memoria hay libre y qué tan fragmentada está."""
        huecos = [b["tamano"] for b in self.bloques if b["pid"] is None]
        libre = sum(huecos)
        mayor = max(huecos, default=0)
        # Fragmentación externa: qué parte de la memoria libre NO está en el hueco más grande.
        fragmentacion = round((1 - mayor / libre) * 100, 1) if libre else 0.0
        return {
            "total_kb": self.total,
            "usado_kb": self.total - libre,
            "libre_kb": libre,
            "porcentaje_libre": round(libre / self.total * 100, 1),
            "huecos": len(huecos),
            "mayor_hueco_kb": mayor,
            "fragmentacion_externa": fragmentacion,
        }

    def comparar(self, tamano):
        """¿Dónde pondría un proceso de `tamano` KB cada algoritmo? (no cambia nada)"""
        comparacion = {"tamano_kb": tamano}
        for algoritmo in ALGORITMOS:
            i = self.elegir_hueco(tamano, algoritmo)
            if i is None:
                comparacion[algoritmo] = "no cabe"
            else:
                hueco = self.bloques[i]
                comparacion[algoritmo] = {"inicio": hueco["inicio"], "tamano_hueco": hueco["tamano"],
                                          "sobrante": hueco["tamano"] - tamano}
        return comparacion