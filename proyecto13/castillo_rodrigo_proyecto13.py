# ============================================================
# Nombre completo: Rodrigo Castillo
# Proyecto: 13 - Escape room de acertijos
# Curso: Programación en Python · TDA101 · Prof. Natalia Polanco
# Fecha: 26 de noviembre de 2026
# ============================================================

import random

# Cantidad de salas que se juegan en cada partida
SALAS_POR_PARTIDA = 3
# Intentos permitidos en cada sala
MAX_INTENTOS = 3


# ------------------------------------------------------------
# Datos de prueba
# ------------------------------------------------------------
def cargar_datos_prueba():
    """Crea y devuelve los datos iniciales del juego.

    Devuelve una tupla con:
    - salas: lista de diccionarios {nombre, acertijo, respuesta, pista, puntos}
    - jugadores: diccionario jugador -> {puntos, salas_superadas, intentos}
    - estadisticas: diccionario sala -> {jugadas, superadas, fallos}
    - historial: lista de partidas jugadas {jugador, superadas, completada}
    """
    salas = [
        {"nombre": "La Biblioteca Olvidada",
         "acertijo": "Tengo hojas pero no soy árbol, tengo lomo pero no soy animal. ¿Qué soy?",
         "respuesta": "libro",
         "pista": "Lo encuentras en los estantes de esta sala.",
         "puntos": 10},
        {"nombre": "El Reloj Detenido",
         "acertijo": "Cuanto más le quitas, más grande se hace. ¿Qué es?",
         "respuesta": "agujero",
         "pista": "Se hace cavando en la tierra.",
         "puntos": 15},
        {"nombre": "El Laboratorio Secreto",
         "acertijo": "Si me nombras, desaparezco. ¿Qué soy?",
         "respuesta": "silencio",
         "pista": "Es lo contrario del ruido.",
         "puntos": 20},
        {"nombre": "La Cripta Numérica",
         "acertijo": "¿Qué número sigue? 2, 4, 8, 16, ...",
         "respuesta": "32",
         "pista": "Cada número es el doble del anterior.",
         "puntos": 10},
        {"nombre": "El Observatorio",
         "acertijo": "Vuelo sin alas y lloro sin ojos. ¿Qué soy?",
         "respuesta": "nube",
         "pista": "Mira al cielo antes de que llueva.",
         "puntos": 15},
        {"nombre": "La Cámara del Espejo",
         "acertijo": "Tengo dientes pero no muerdo. ¿Qué soy?",
         "respuesta": "peine",
         "pista": "Lo usas para arreglarte el cabello.",
         "puntos": 10},
    ]

    jugadores = {
        "Ana": {"puntos": 45, "salas_superadas": 3, "intentos": 5},
        "Luis": {"puntos": 25, "salas_superadas": 2, "intentos": 7},
    }

    estadisticas = {
        "La Biblioteca Olvidada": {"jugadas": 1, "superadas": 1, "fallos": 0},
        "El Reloj Detenido": {"jugadas": 1, "superadas": 1, "fallos": 1},
        "El Laboratorio Secreto": {"jugadas": 1, "superadas": 1, "fallos": 1},
        "La Cripta Numérica": {"jugadas": 1, "superadas": 1, "fallos": 1},
        "El Observatorio": {"jugadas": 1, "superadas": 1, "fallos": 1},
        "La Cámara del Espejo": {"jugadas": 1, "superadas": 0, "fallos": 3},
    }

    historial = [
        {"jugador": "Ana", "superadas": 3, "completada": True},
        {"jugador": "Luis", "superadas": 2, "completada": False},
    ]

    return salas, jugadores, estadisticas, historial


# ------------------------------------------------------------
# Funciones de validación de entradas
# ------------------------------------------------------------
def pedir_texto(mensaje):
    """Pide un texto al usuario hasta que no esté vacío y lo devuelve."""
    texto = input(mensaje).strip()
    while texto == "":
        print("  [!] El dato no puede estar vacío. Intenta de nuevo.")
        texto = input(mensaje).strip()
    return texto


def pedir_entero(mensaje, minimo, maximo):
    """Pide un número entero entre minimo y maximo (incluidos) y lo devuelve.

    Si el usuario escribe letras o un número fuera del rango,
    se muestra un aviso y se vuelve a preguntar.
    """
    while True:
        dato = input(mensaje).strip()
        try:
            numero = int(dato)
        except ValueError:
            print("  [!] Debes escribir un número entero.")
            continue
        if minimo <= numero <= maximo:
            return numero
        print(f"  [!] El número debe estar entre {minimo} y {maximo}.")


# ------------------------------------------------------------
# Funciones del juego
# ------------------------------------------------------------
def normalizar(texto):
    """Devuelve el texto en minúsculas y sin espacios extra.

    Ejemplo: '  Gran   LIBRO ' -> 'gran libro'
    """
    return " ".join(texto.lower().split())


def comparar_respuesta(intento, respuesta):
    """Devuelve True si el intento es igual a la respuesta (ya normalizados)."""
    return normalizar(intento) == normalizar(respuesta)


def jugar_sala(sala, estadisticas):
    """Juega una sala con 3 intentos y muestra la pista al segundo fallo.

    Actualiza las estadísticas de la sala y devuelve una tupla
    (puntos_ganados, intentos_usados, superada).
    Si se acierta en el tercer intento (con pista) se gana la mitad de los puntos.
    """
    datos_sala = estadisticas[sala["nombre"]]
    datos_sala["jugadas"] += 1

    print(f"\nSala: {sala['nombre']}  ({sala['puntos']} puntos)")
    print(f"   Acertijo: {sala['acertijo']}")

    fallos = 0
    for intento in range(1, MAX_INTENTOS + 1):
        respuesta_usuario = pedir_texto(f"   Intento {intento}/{MAX_INTENTOS} > ")
        if comparar_respuesta(respuesta_usuario, sala["respuesta"]):
            datos_sala["superadas"] += 1
            puntos = sala["puntos"]
            if intento == MAX_INTENTOS:
                puntos = sala["puntos"] // 2
            print(f"   [OK] ¡Correcto! Ganas {puntos} puntos.")
            return puntos, intento, True

        fallos += 1
        datos_sala["fallos"] += 1
        print("   [X] Respuesta incorrecta.")
        if fallos == 2:
            print(f"   [PISTA]: {sala['pista']}")

    print(f"   [BLOQUEADA] Sala bloqueada. La respuesta era: {sala['respuesta']}")
    return 0, MAX_INTENTOS, False


def registrar_puntos(jugadores, nombre, puntos, superadas, intentos):
    """Suma los resultados de una partida al diccionario del jugador.

    Si el jugador no existe, lo crea. Devuelve el diccionario actualizado del jugador.
    """
    if nombre not in jugadores:
        jugadores[nombre] = {"puntos": 0, "salas_superadas": 0, "intentos": 0}
    jugadores[nombre]["puntos"] += puntos
    jugadores[nombre]["salas_superadas"] += superadas
    jugadores[nombre]["intentos"] += intentos
    return jugadores[nombre]


def jugar_partida(salas, jugadores, estadisticas, historial):
    """Juega una partida completa con salas elegidas al azar.

    Pide el nombre del jugador, juega cada sala, registra los puntos
    y guarda la partida en el historial. Devuelve True si la partida
    se completó (todas las salas superadas).
    """
    nombre = pedir_texto("\nNombre del jugador: ").title()

    cantidad = min(SALAS_POR_PARTIDA, len(salas))
    salas_partida = random.sample(salas, cantidad)

    print(f"\n¡Bienvenido/a, {nombre}! Debes escapar de {cantidad} salas.")

    puntos_total = 0
    superadas = 0
    intentos_total = 0
    for sala in salas_partida:
        puntos, intentos, superada = jugar_sala(sala, estadisticas)
        puntos_total += puntos
        intentos_total += intentos
        if superada:
            superadas += 1

    completada = superadas == cantidad
    registrar_puntos(jugadores, nombre, puntos_total, superadas, intentos_total)
    historial.append({"jugador": nombre, "superadas": superadas,
                      "completada": completada})

    print("\n========== FIN DE LA PARTIDA ==========")
    print(f"Salas superadas: {superadas}/{cantidad}")
    print(f"Puntos ganados:  {puntos_total}")
    if completada:
        print("¡Escapaste de todas las salas!")
    else:
        print("No lograste escapar esta vez.")
    return completada


def agregar_sala(salas, estadisticas):
    """Pide los datos de una nueva sala y la agrega a la lista.

    Devuelve True si la sala se agregó, o False si el nombre ya existía.
    """
    print("\n--- Agregar nueva sala ---")
    nombre = pedir_texto("Nombre de la sala: ")

    for sala in salas:
        if normalizar(sala["nombre"]) == normalizar(nombre):
            print("  [!] Ya existe una sala con ese nombre.")
            return False

    acertijo = pedir_texto("Acertijo: ")
    respuesta = normalizar(pedir_texto("Respuesta: "))
    pista = pedir_texto("Pista: ")
    puntos = pedir_entero("Puntos (1 a 100): ", 1, 100)

    salas.append({"nombre": nombre, "acertijo": acertijo, "respuesta": respuesta,
                  "pista": pista, "puntos": puntos})
    estadisticas[nombre] = {"jugadas": 0, "superadas": 0, "fallos": 0}
    print(f"  [OK] Sala '{nombre}' agregada. Ahora hay {len(salas)} salas.")
    return True


def mostrar_tabla_puntajes(jugadores):
    """Muestra los jugadores ordenados de mayor a menor puntaje.

    Devuelve la cantidad de jugadores mostrados.
    """
    print("\n============ TABLA DE PUNTAJES ============")
    if len(jugadores) == 0:
        print("Todavía no hay jugadores registrados.")
        return 0

    nombres = list(jugadores.keys())
    nombres.sort(key=lambda n: jugadores[n]["puntos"], reverse=True)

    print(f"{'#':<3}{'Jugador':<15}{'Puntos':>8}{'Salas':>8}{'Intentos':>10}")
    posicion = 1
    for nombre in nombres:
        datos = jugadores[nombre]
        print(f"{posicion:<3}{nombre:<15}{datos['puntos']:>8}"
              f"{datos['salas_superadas']:>8}{datos['intentos']:>10}")
        posicion += 1
    return len(nombres)


def sala_mas_dificil(estadisticas):
    """Busca la sala con más fallos (máximo).

    Devuelve una tupla (nombre_sala, fallos). Si nadie ha fallado,
    devuelve ("Ninguna", 0).
    """
    nombre_max = "Ninguna"
    fallos_max = 0
    for nombre, datos in estadisticas.items():
        if datos["fallos"] > fallos_max:
            fallos_max = datos["fallos"]
            nombre_max = nombre
    return nombre_max, fallos_max


def mejor_jugador(jugadores):
    """Busca el jugador con más puntos (máximo).

    Devuelve una tupla (nombre, puntos). Si no hay jugadores, devuelve ("Ninguno", 0).
    """
    nombre_max = "Ninguno"
    puntos_max = -1
    for nombre, datos in jugadores.items():
        if datos["puntos"] > puntos_max:
            puntos_max = datos["puntos"]
            nombre_max = nombre
    if puntos_max == -1:
        puntos_max = 0
    return nombre_max, puntos_max


def porcentaje_completadas(historial):
    """Calcula el porcentaje de partidas completadas usando un contador.

    Devuelve 0.0 si todavía no se ha jugado ninguna partida.
    """
    if len(historial) == 0:
        return 0.0
    completadas = 0
    for partida in historial:
        if partida["completada"]:
            completadas += 1
    return completadas / len(historial) * 100


def mostrar_estadisticas(salas, jugadores, estadisticas, historial):
    """Muestra las estadísticas por sala y el reporte general del juego.

    Usa contadores (partidas, salas), acumuladores (total de fallos y puntos)
    y máximos (mejor jugador, sala más difícil). Devuelve el total de fallos.
    """
    print("\n========== ESTADÍSTICAS POR SALA ==========")
    print(f"{'Sala':<26}{'Jugadas':>8}{'Superadas':>10}{'Fallos':>8}{'Éxito':>8}")

    total_fallos = 0
    for sala in salas:
        datos = estadisticas[sala["nombre"]]
        total_fallos += datos["fallos"]
        if datos["jugadas"] > 0:
            exito = datos["superadas"] / datos["jugadas"] * 100
        else:
            exito = 0
        print(f"{sala['nombre']:<26}{datos['jugadas']:>8}{datos['superadas']:>10}"
              f"{datos['fallos']:>8}{exito:>7.0f}%")

    total_puntos = 0
    for datos in jugadores.values():
        total_puntos += datos["puntos"]

    nombre_mejor, puntos_mejor = mejor_jugador(jugadores)
    nombre_dificil, fallos_dificil = sala_mas_dificil(estadisticas)
    porcentaje = porcentaje_completadas(historial)

    print("\n============= REPORTE GENERAL =============")
    print(f"Partidas jugadas:            {len(historial)}")
    print(f"Puntos repartidos en total:  {total_puntos}")
    print(f"Fallos en total:             {total_fallos}")
    print(f"Mejor jugador:               {nombre_mejor} ({puntos_mejor} pts)")
    print(f"Sala con más fallos:         {nombre_dificil} ({fallos_dificil} fallos)")
    print(f"Partidas completadas:        {porcentaje:.1f}%")
    return total_fallos


def mostrar_menu():
    """Muestra el menú principal y devuelve la opción elegida (1 a 5)."""
    print("\n+==================================+")
    print("|      ESCAPE ROOM DE ACERTIJOS    |")
    print("+==================================+")
    print("| 1. Jugar                         |")
    print("| 2. Agregar sala                  |")
    print("| 3. Ver tabla de puntajes         |")
    print("| 4. Estadísticas por sala         |")
    print("| 5. Salir                         |")
    print("+==================================+")
    return pedir_entero("Elige una opción: ", 1, 5)


# ------------------------------------------------------------
# Programa principal
# ------------------------------------------------------------
def main():
    """Organiza el programa: carga los datos y repite el menú hasta salir."""
    salas, jugadores, estadisticas, historial = cargar_datos_prueba()

    opcion = 0
    while opcion != 5:
        opcion = mostrar_menu()
        if opcion == 1:
            jugar_partida(salas, jugadores, estadisticas, historial)
        elif opcion == 2:
            agregar_sala(salas, estadisticas)
        elif opcion == 3:
            mostrar_tabla_puntajes(jugadores)
        elif opcion == 4:
            mostrar_estadisticas(salas, jugadores, estadisticas, historial)

    print("\n¡Gracias por jugar!")


main()
