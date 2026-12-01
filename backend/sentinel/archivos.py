"""
Módulo de archivos de SentinelOS: un sistema de archivos estilo FAT.

El disco simulado tiene 64 bloques (del 0 al 63). La FAT (File Allocation Table)
es una lista donde la posición i dice qué pasa con el bloque i:
    LIBRE      (None) -> el bloque está libre
    EOF        (-1)   -> es el ÚLTIMO bloque de un archivo
    RESERVADO  (-2)   -> bloque del sistema (arranque y directorio)
    un número  (k)    -> el SIGUIENTE bloque del archivo es k

El DIRECTORIO guarda, para cada archivo, en qué bloque empieza.
Para leer un archivo se sigue la cadena: inicio -> fat[inicio] -> ... -> EOF

Problemas que se detectan al recorrer la cadena:
    BUCLE: se vuelve a un bloque que ya se visitó (la lectura nunca terminaría)
    ROTA:  la cadena apunta a un bloque libre, reservado o fuera del disco
Y además: bloques HUÉRFANOS, ocupados en la FAT pero que ningún archivo usa.
"""
import random

from .procesos import ErrorValidacion

LIBRE = None
EOF = -1
RESERVADO = -2


class SistemaArchivos:
    def __init__(self, total_bloques=64, tam_bloque=512):
        self.n = total_bloques
        self.tam_bloque = tam_bloque               # bytes por bloque
        self.fat = [LIBRE] * total_bloques         # al inicio, todo libre...
        self.fat[0] = RESERVADO                    # ...menos el bloque de arranque
        self.fat[1] = RESERVADO                    # ...y el del directorio
        self.directorio = {}                       # nombre -> {"inicio": bloque, "bloques": cantidad}
        self.azar = random.Random(42)              # semilla fija: el ejemplo sale igual siempre

    def bloques_libres(self):
        return [i for i, valor in enumerate(self.fat) if valor is LIBRE]

    # ---------------- operaciones normales ----------------
    def crear(self, nombre, bloques):
        """Crea un archivo que ocupa `bloques` bloques, enlazados en la FAT."""
        nombre = (nombre or "").strip()
        if not nombre:
            raise ErrorValidacion("El archivo necesita un nombre")
        if nombre in self.directorio:
            raise ErrorValidacion(f"Ya existe un archivo llamado '{nombre}'")
        if bloques < 1:
            raise ErrorValidacion("El archivo debe ocupar al menos 1 bloque")
        libres = self.bloques_libres()
        if len(libres) < bloques:
            raise ErrorValidacion(f"Disco lleno: pide {bloques} bloques y hay {len(libres)} libres")

        # PASO 1: escoger bloques libres al azar (en un disco real quedan dispersos, no juntos)
        elegidos = self.azar.sample(libres, bloques)
        # PASO 2: enlazarlos: cada bloque apunta al siguiente...
        for actual, siguiente in zip(elegidos, elegidos[1:]):
            self.fat[actual] = siguiente
        # ...y el último se marca como fin de archivo
        self.fat[elegidos[-1]] = EOF
        # PASO 3: anotar en el directorio dónde empieza
        self.directorio[nombre] = {"inicio": elegidos[0], "bloques": bloques}
        return self.recorrer(nombre)

    def recorrer(self, nombre):
        """Sigue la cadena de bloques del archivo y detecta si está en bucle o rota."""
        info = self.archivo(nombre)
        actual = info["inicio"]
        visitados = set()            # bloques por los que ya pasamos
        cadena = []                  # el camino recorrido
        estado, detalle, ultimo_valido = "OK", "", None

        while True:
            if not (0 <= actual < self.n):                                  # ¿se salió del disco?
                estado = "ROTA"
                detalle = f"el bloque {ultimo_valido} apunta a {actual}, fuera del disco"
                break
            if actual in visitados:                                         # ¿ya pasamos por aquí?
                cadena.append(actual)
                estado = "BUCLE"
                detalle = f"el bloque {ultimo_valido} vuelve a apuntar al bloque {actual}"
                break
            valor = self.fat[actual]
            if valor is LIBRE or valor == RESERVADO:                        # ¿apunta a un bloque inválido?
                tipo = "libre" if valor is LIBRE else "reservado"
                estado = "ROTA"
                detalle = f"el bloque {ultimo_valido} apunta al bloque {actual}, que está {tipo}"
                break
            visitados.add(actual)
            cadena.append(actual)
            ultimo_valido = actual
            if valor == EOF:                                                # llegamos al final: todo bien
                break
            actual = valor                                                  # pasar al siguiente bloque

        return {
            "nombre": nombre,
            "inicio": info["inicio"],
            "bloques": info["bloques"],
            "tamano_bytes": info["bloques"] * self.tam_bloque,
            "cadena": cadena,
            "estado": estado,
            "detalle": detalle,
            "ultimo_valido": ultimo_valido,
        }

    def eliminar(self, nombre):
        """Borra el archivo: sus bloques vuelven a quedar libres."""
        r = self.recorrer(nombre)
        for b in set(r["cadena"]):
            self.fat[b] = LIBRE
        del self.directorio[nombre]
        return {"eliminado": nombre, "bloques_liberados": len(set(r["cadena"]))}

    def huerfanos(self):
        """Bloques marcados como ocupados en la FAT que NINGÚN archivo alcanza."""
        ocupados = {i for i, v in enumerate(self.fat) if v is not LIBRE and v != RESERVADO}
        alcanzados = set()
        for nombre in self.directorio:
            alcanzados.update(self.recorrer(nombre)["cadena"])
        return sorted(ocupados - alcanzados)

    # ---------------- para la demo: dañar y reparar ----------------
    def corromper(self, nombre, tipo):
        """Daña la cadena a propósito: 'bucle' o 'rota'."""
        r = self.recorrer(nombre)
        if r["estado"] != "OK":
            raise ErrorValidacion(f"'{nombre}' ya está dañado ({r['estado']})")
        cadena = r["cadena"]
        if tipo == "bucle":
            # el último bloque, en vez de EOF, apunta a un bloque anterior de la misma cadena
            self.fat[cadena[-1]] = cadena[len(cadena) // 2]
        elif tipo == "rota":
            # un bloque del medio apunta a un bloque libre: el resto de la cadena queda huérfano
            origen = cadena[(len(cadena) - 1) // 2]
            self.fat[origen] = self.azar.choice(self.bloques_libres())
        else:
            raise ErrorValidacion("Tipo inválido. Use 'bucle' o 'rota'")
        return self.recorrer(nombre)

    def reparar(self, nombre):
        """Como fsck: corta la cadena en el último bloque válido y lo marca como EOF."""
        r = self.recorrer(nombre)
        if r["estado"] == "OK":
            return r
        self.fat[r["ultimo_valido"]] = EOF
        self.directorio[nombre]["bloques"] = len(self.recorrer(nombre)["cadena"])
        return self.recorrer(nombre)

    def fsck(self):
        """Repara todos los archivos dañados y libera los bloques huérfanos."""
        reparados = [n for n in list(self.directorio) if self.recorrer(n)["estado"] != "OK"]
        for n in reparados:
            self.reparar(n)
        huerfanos = self.huerfanos()
        for b in huerfanos:
            self.fat[b] = LIBRE
        return {"archivos_reparados": reparados, "huerfanos_liberados": huerfanos}

    # ---------------- consultas ----------------
    def archivo(self, nombre):
        if nombre not in self.directorio:
            raise ErrorValidacion(f"No existe el archivo '{nombre}'")
        return self.directorio[nombre]

    def estado(self):
        """Todo lo que muestra GET /archivos: la FAT, los archivos con su cadena y los huérfanos."""
        archivos = [self.recorrer(n) for n in sorted(self.directorio)]
        dueno = {}
        for a in archivos:
            for b in a["cadena"]:
                dueno.setdefault(b, a["nombre"])
        tabla = []
        for i, v in enumerate(self.fat):
            texto = {None: "libre", EOF: "EOF", RESERVADO: "SO"}.get(v, str(v))
            tabla.append({"bloque": i, "valor": v, "texto": texto, "archivo": dueno.get(i)})
        return {
            "total_bloques": self.n,
            "tam_bloque": self.tam_bloque,
            "bloques_libres": len(self.bloques_libres()),
            "archivos": archivos,
            "huerfanos": self.huerfanos(),
            "fat": tabla,
        }