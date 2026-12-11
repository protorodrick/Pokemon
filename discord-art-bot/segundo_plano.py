"""
Mantiene el bot "Solo Arte" funcionando solo, en segundo plano (sin ventana que se pueda cerrar sin querer):

  * Arranca solo cada vez que inicias sesión en Windows (iniciar.bat lo deja configurado).
  * Si el bot se cierra o falla, lo vuelve a abrir.
  * Se actualiza solo: el bot, yt-dlp (para YouTube) y este mismo archivo.
  * Si cambias el archivo .env (p. ej. el token), reinicia el bot para usar los cambios.
  * Evita que la PC se duerma (por inactividad, al cerrar la tapa o con el botón de encendido: solo se apaga
    la pantalla) y devuelve los ajustes de Windows como estaban al apagar el bot (EVITAR_SUSPENSION en .env).
  * Si el bot se quedó sin internet un rato, lo reconecta en cuanto el internet vuelve.
  * Todo lo que hace el bot queda en bot.log (iniciar.bat lo muestra en vivo).

iniciar.bat lo instala y lo enciende; detener.bat lo apaga. Uso directo:
  python segundo_plano.py             → vigila el bot (así lo arranca Windows, con pythonw.exe: sin ventana)
  python segundo_plano.py --instalar  → inicio automático + encenderlo ahora
  python segundo_plano.py --detener   → apagarlo y quitar el inicio automático
  python segundo_plano.py --ver       → mostrar en vivo lo que hace el bot
  python segundo_plano.py --servicio  → igual que sin nada, pero en un servidor (systemd lo abre y lo reabre)
  python segundo_plano.py --preparar-servidor → el script para crear el servidor (preparar_servidor.bat)
"""

import ast
import base64
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
from pathlib import Path

ESTE = Path(__file__).resolve()
CARPETA = ESTE.parent
BOT = CARPETA / "bot.py"
LOG = CARPETA / "bot.log"
LOG_VIEJO = CARPETA / "bot.log.1"
ESTADO = CARPETA / "segundo_plano.json"
DETENER = CARPETA / "detener.flag"  # detener.bat: apagar todo
REINICIAR = CARPETA / "reiniciar.flag"  # iniciar.bat: reiniciar el bot ya
EN_SERVIDOR = CARPETA / "servidor.flag"  # el bot ahora funciona en el servidor (no encenderlo también aquí)
CERRAR_BOT = CARPETA / "cerrar_bot.flag"  # el bot se cierra solo en cuanto no esté publicando nada
URL_BASE = os.getenv("SOLO_ARTE_URL_BASE") or ("https://raw.githubusercontent.com/protorodrick/Pokemon/"
                                              "claude/discord-art-channel-images-perluq/discord-art-bot")
ACTUALIZABLES = ("bot.py", "requirements.txt", ".env.example", "segundo_plano.py")
VIGILADOS = ("bot.py", ".env", "requirements.txt")  # si cambian, se reinicia el bot
PUERTO_VIGILANTE = 47614  # para no tener dos vigilantes
PUERTO_BOT = 47613  # el mismo que usa bot.py
NOMBRE_INICIO = "BotSoloArte"
HORAS_ACTUALIZAR = 6
HORAS_YTDLP = 24
SEGUNDOS_PARA_CERRAR = 120  # si el bot no se cierra solo en este tiempo, se cierra a la fuerza
SALIDA_RECONECTAR = 75  # el bot se cerró para reconectarse ya (volvió el internet)
MINUTOS_ENERGIA = 10  # cada cuánto se revisa que los ajustes de energía sigan puestos
# Ajustes de energía de Windows (en el plan activo) para que la PC no se duerma y el bot siga funcionando.
# Se guarda cómo estaban y se devuelven tal cual con detener.bat o EVITAR_SUSPENSION=no.
AJUSTES_ENERGIA = (
    ("SUB_SLEEP", "STANDBYIDLE", 0),  # suspender por inactividad → nunca
    ("SUB_BUTTONS", "LIDACTION", 0),  # al cerrar la tapa → no hacer nada (la pantalla se apaga igual)
    ("SUB_BUTTONS", "PBUTTONACTION", 4),  # botón de encendido → solo apagar la pantalla
    ("SUB_BUTTONS", "SBUTTONACTION", 4),  # tecla de suspender → solo apagar la pantalla
)
MAX_LOG = 5 * 1024 * 1024
EN_WINDOWS = os.name == "nt"
SIN_VENTANA = 0x08000000 if EN_WINDOWS else 0  # CREATE_NO_WINDOW
SEPARADO = 0x00000008 | 0x00000200 if EN_WINDOWS else 0  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
FUERA_DEL_GRUPO = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB


# ---------------------------------------------------------------- Registro (bot.log)
class Registro:
    def __init__(self):
        self.candado = threading.Lock()
        self.archivo = None

    def escribir(self, texto: str):
        with self.candado:
            try:
                if self.archivo is None:
                    self.archivo = open(LOG, "a", encoding="utf-8", errors="replace")
                self.archivo.write(texto.rstrip("\r\n") + "\n")
                self.archivo.flush()
                if self.archivo.tell() > MAX_LOG:  # se guarda solo lo último
                    self.archivo.close()
                    self.archivo = None
                    os.replace(LOG, LOG_VIEJO)
            except OSError:
                if self.archivo:
                    self.archivo.close()
                self.archivo = None

    def info(self, mensaje: str):
        self.escribir(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  INFO  [segundo plano] {mensaje}")


registro = Registro()


# ---------------------------------------------------------------- Utilidades
def candado(puerto: int) -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind(("127.0.0.1", puerto))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def en_uso(puerto: int) -> bool:
    s = candado(puerto)
    if s:
        s.close()
    return s is None


def python_consola() -> str:
    """python.exe (el bot necesita una salida de texto para el registro), aunque esto corra con pythonw.exe."""
    p = Path(sys.executable)
    return str(p.with_name("python.exe")) if p.name.lower() == "pythonw.exe" and p.with_name("python.exe").exists() else str(p)


def python_sin_ventana() -> str:
    p = Path(sys.executable)
    return str(p.with_name("pythonw.exe")) if EN_WINDOWS and p.with_name("pythonw.exe").exists() else str(p)


def huella(ruta: Path) -> str | None:
    """Cambia solo si cambia el contenido del archivo."""
    try:
        return hashlib.sha256(ruta.read_bytes()).hexdigest()
    except OSError:
        return None


def huellas() -> tuple:
    return tuple(huella(CARPETA / n) for n in VIGILADOS)


def es_python_valido(datos: bytes) -> bool:
    try:
        ast.parse(datos.decode("utf-8"))
        return True
    except Exception:
        return False


def valor_env(nombre: str) -> str:
    try:
        for linea in (CARPETA / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            clave, _, valor = linea.partition("=")
            if clave.strip().lstrip("\ufeff") == nombre:
                return valor.split("#")[0].strip().strip("\"'").lower()
    except OSError:
        pass
    return ""


def modo_suspension() -> str:
    """EVITAR_SUSPENSION en .env: "si" (siempre, también con batería), "enchufada" (solo enchufada) o "no"."""
    valor = valor_env("EVITAR_SUSPENSION")
    if valor in ("no", "n", "false", "0", "off"):
        return "no"
    return "enchufada" if valor.startswith("enchuf") else "si"


def cargar_estado() -> dict:
    try:
        datos = json.loads(ESTADO.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_estado(estado: dict):
    try:
        temporal = ESTADO.with_suffix(".tmp")
        temporal.write_text(json.dumps(estado), encoding="utf-8")
        os.replace(temporal, ESTADO)
    except OSError:
        pass


def lanzar_segundo_plano(*args: str):
    """Abre otra copia de este archivo, separada de cualquier ventana (cerrar la ventana no la apaga)."""
    comando = [python_sin_ventana(), str(ESTE), *args]
    silencio = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=CARPETA)
    if EN_WINDOWS:
        try:
            subprocess.Popen(comando, creationflags=SEPARADO | FUERA_DEL_GRUPO, close_fds=True, **silencio)
        except OSError:
            subprocess.Popen(comando, creationflags=SEPARADO, close_fds=True, **silencio)
    else:
        subprocess.Popen(comando, start_new_session=True, **silencio)


# ---------------------------------------------------------------- Windows: inicio automático y suspensión
def inicio_automatico(activar: bool) -> bool:
    """Lo registra (o lo quita) para que Windows lo abra al iniciar sesión, sin ventana."""
    if not EN_WINDOWS:
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                        0, winreg.KEY_SET_VALUE) as clave:
        if activar:
            winreg.SetValueEx(clave, NOMBRE_INICIO, 0, winreg.REG_SZ, f'"{python_sin_ventana()}" "{ESTE}"')
        else:
            try:
                winreg.DeleteValue(clave, NOMBRE_INICIO)
            except FileNotFoundError:
                pass
    return True


def enchufada() -> bool:
    if not EN_WINDOWS:
        return True
    import ctypes

    class EstadoEnergia(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]

    energia = EstadoEnergia()
    return not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(energia)) or energia.ACLineStatus != 0


_despierta = None


def mantener_despierta(modo: str):
    """Le pide a Windows que no se duerma mientras el bot funciona (la pantalla sí se puede apagar)."""
    global _despierta
    if not EN_WINDOWS:
        return
    import ctypes
    querer = modo == "si" or (modo == "enchufada" and enchufada())
    if querer != _despierta:
        kernel = ctypes.windll.kernel32
        kernel.SetThreadExecutionState.argtypes = [ctypes.c_uint]
        kernel.SetThreadExecutionState.restype = ctypes.c_uint
        kernel.SetThreadExecutionState(0x80000000 | (0x00000001 if querer else 0))  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        _despierta = querer


def powercfg(*args: str) -> str | None:
    """Ejecuta powercfg (el programa de Windows para los ajustes de energía). None si falla."""
    try:
        r = subprocess.run(["powercfg", *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                           creationflags=SIN_VENTANA)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except Exception:
        return None


def plan_activo() -> str | None:
    m = re.search(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", powercfg("/getactivescheme") or "", re.I)
    return m.group(0).lower() if m else None


def ajustar_energia(modo: str, estado: dict):
    """Pone los AJUSTES_ENERGIA en el plan de energía activo (con batería también, si el modo es "si") y guarda
    cómo estaban antes. Con el modo "no", los devuelve como estaban."""
    if not EN_WINDOWS:
        return
    if modo == "no":
        devolver_energia(estado)
        return
    plan = plan_activo()
    if not plan:
        return
    guardados = estado.setdefault("energia", {}).setdefault(plan, {})
    cambiados = False
    for sub, ajuste, valor in AJUSTES_ENERGIA:
        texto = powercfg("/query", plan, sub, ajuste) or ""
        actuales = [int(x, 16) for x in re.findall(r"0x([0-9a-f]{8})", texto, re.I)[-2:]]  # enchufada, batería
        if len(actuales) != 2 or (valor and not re.search(rf"\b{valor:03d}\b", texto)):
            continue  # esta PC no tiene ese ajuste (o esa opción)
        original = guardados.setdefault(f"{sub} {ajuste}", actuales)
        quiero = (valor, valor if modo == "si" else original[1])
        for comando, actual, nuevo in zip(("/setacvalueindex", "/setdcvalueindex"), actuales, quiero):
            if actual != nuevo and powercfg(comando, plan, sub, ajuste, str(nuevo)) is not None:
                cambiados = True
    guardar_estado(estado)
    if cambiados:
        powercfg("/setactive", plan)
        registro.info("Ajustes de energía puestos: la PC no se dormirá " + ("(ni con batería)" if modo == "si" else
                      "mientras esté enchufada") + ": ni por inactividad, ni al cerrar la tapa, ni con el botón "
                      "de encendido (solo se apaga la pantalla).")


def devolver_energia(estado: dict):
    """Deja los ajustes de energía de Windows exactamente como estaban antes del bot."""
    originales = estado.pop("energia", None) or {}
    for plan, ajustes in originales.items():
        for clave, (ac, dc) in ajustes.items():
            sub, ajuste = clave.split()
            powercfg("/setacvalueindex", plan, sub, ajuste, str(ac))
            powercfg("/setdcvalueindex", plan, sub, ajuste, str(dc))
    if originales:
        powercfg("/setactive", "SCHEME_CURRENT")
        registro.info("Los ajustes de energía de Windows volvieron a como estaban antes del bot.")
    guardar_estado(estado)


# ---------------------------------------------------------------- Actualizaciones
def pip(*args: str) -> bool:
    try:
        r = subprocess.run([python_consola(), "-m", "pip", "install", "-q", "--disable-pip-version-check",
                            "--retries", "1", "--timeout", "20", *args], cwd=CARPETA, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=1200, creationflags=SIN_VENTANA)
        if r.returncode:
            error = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()
            registro.info("No se pudo instalar/actualizar (" + " ".join(args) + "): " + (error[-1] if error else "?"))
        return r.returncode == 0
    except Exception as e:
        registro.info(f"No se pudo ejecutar pip: {e}")
        return False


def preparar_dependencias(estado: dict):
    requisitos = huella(CARPETA / "requirements.txt")
    if requisitos and estado.get("requisitos") != requisitos:
        registro.info("Instalando lo necesario para el bot (la primera vez tarda unos minutos)...")
        if pip("-r", "requirements.txt"):
            estado["requisitos"] = requisitos
    if time.time() - estado.get("ytdlp", 0) > HORAS_YTDLP * 3600:  # YouTube y otras páginas cambian seguido
        estado["ytdlp"] = time.time()
        pip("-U", "yt-dlp[default,deno]") or pip("-U", "yt-dlp[default]")
    guardar_estado(estado)


def descargar(nombre: str) -> bytes | None:
    try:
        pedido = urllib.request.Request(f"{URL_BASE}/{nombre}", headers={"User-Agent": "solo-arte-bot", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(pedido, timeout=60) as r:
            return r.read()
    except Exception:
        return None


def buscar_actualizacion() -> list[str]:
    """Baja la última versión. Solo cambia los archivos si llegaron todos completos y sin errores."""
    nuevos = {}
    for nombre in ACTUALIZABLES:
        datos = descargar(nombre)
        if not datos or (nombre.endswith(".py") and not es_python_valido(datos)):
            return []  # sin internet o descarga incompleta: se intenta más tarde
        nuevos[nombre] = datos
    cambiados = []
    for nombre, datos in nuevos.items():
        ruta = CARPETA / nombre
        try:
            if ruta.exists() and ruta.read_bytes() == datos:
                continue
            temporal = ruta.with_name(ruta.name + ".nuevo")
            temporal.write_bytes(datos)
            os.replace(temporal, ruta)
            cambiados.append(nombre)
        except OSError as e:
            registro.info(f"No pude actualizar {nombre}: {e}")
    if cambiados:
        registro.info("Versión nueva descargada: " + ", ".join(cambiados))
    return cambiados


# ---------------------------------------------------------------- El bot
def arrancar_bot() -> subprocess.Popen:
    CERRAR_BOT.unlink(missing_ok=True)
    entorno = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8", SOLO_ARTE_SEGUNDO_PLANO="1")
    proceso = subprocess.Popen([python_consola(), str(BOT)], cwd=CARPETA, env=entorno, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=SIN_VENTANA)

    def copiar_salida():
        for linea in iter(proceso.stdout.readline, b""):
            registro.escribir(linea.decode("utf-8", "replace"))

    threading.Thread(target=copiar_salida, daemon=True).start()
    return proceso


def parar_bot(proceso: subprocess.Popen | None, motivo: str):
    """Le pide al bot que se cierre en cuanto termine lo que está publicando (así nada queda a medias)."""
    if proceso is None or proceso.poll() is not None:
        return
    registro.info(motivo)
    try:
        CERRAR_BOT.touch()
        proceso.wait(timeout=SEGUNDOS_PARA_CERRAR)
    except subprocess.TimeoutExpired:
        proceso.kill()
        proceso.wait()
    finally:
        CERRAR_BOT.unlink(missing_ok=True)


def vigilar(reemplazo: bool = False, servicio: bool = False):
    """El vigilante: mantiene el bot abierto, actualizado y con la configuración al día. Como servicio (en un
    servidor), systemd lo abre al prender y lo vuelve a abrir; al apagar el servidor lo cierra en orden."""
    apagar = threading.Event()
    if not EN_WINDOWS:
        signal.signal(signal.SIGTERM, lambda *_: apagar.set())  # systemctl stop / apagar el servidor
    yo = candado(PUERTO_VIGILANTE)
    for _ in range(60 if reemplazo else 5):  # (si se está reemplazando, la versión anterior todavía se cierra)
        if yo:
            break
        time.sleep(1)
        yo = candado(PUERTO_VIGILANTE)
    if yo is None:
        return  # ya hay otro funcionando
    if servicio:  # en el servidor lo enciende y apaga systemd (servidor.bat), nunca detener.bat
        DETENER.unlink(missing_ok=True)
    registro.info(f"Funcionando en segundo plano (carpeta {CARPETA}).")
    estado = cargar_estado()
    propia = huella(ESTE)
    proceso, inicio, espera_hasta, fallos_seguidos, vigilados, otro_avisado = None, 0.0, 0.0, 0, None, False
    modo_puesto, energia_revisada = None, 0.0
    while True:
        try:
            modo = modo_suspension()
            mantener_despierta(modo)
            if modo != modo_puesto or time.time() - energia_revisada > MINUTOS_ENERGIA * 60:
                modo_puesto, energia_revisada = modo, time.time()
                ajustar_energia(modo, estado)
            if DETENER.exists() or apagar.is_set():
                parar_bot(proceso, "Apagando el bot...")
                devolver_energia(estado)
                registro.info("Bot apagado. Para encenderlo otra vez, abre iniciar.bat.")
                break
            if huella(ESTE) != propia:  # este archivo se actualizó: se abre la versión nueva
                propia = huella(ESTE)
                if es_python_valido(ESTE.read_bytes()):
                    parar_bot(proceso, "Actualizando el programa que mantiene el bot encendido...")
                    yo.close()
                    if not servicio:  # (como servicio, systemd lo vuelve a abrir solo, ya con la versión nueva)
                        lanzar_segundo_plano("--reemplazo")
                    return
            if time.time() - estado.get("busqueda", 0) > HORAS_ACTUALIZAR * 3600:
                estado["busqueda"] = time.time()
                guardar_estado(estado)
                buscar_actualizacion()

            if proceso is not None and proceso.poll() is None:  # el bot está funcionando
                if REINICIAR.exists():
                    parar_bot(proceso, "Reiniciando el bot...")
                elif huellas() != vigilados:
                    parar_bot(proceso, "Cambió la configuración (.env) o hay una versión nueva: reiniciando el bot...")
                elif time.time() - estado.get("ytdlp", 0) > HORAS_YTDLP * 3600:
                    parar_bot(proceso, "Reiniciando el bot para actualizar yt-dlp (YouTube y otras páginas)...")
                else:
                    time.sleep(5)
                    continue
                proceso, espera_hasta = None, 0.0
            elif proceso is not None:  # el bot se cerró solo
                duro = time.time() - inicio
                fallos_seguidos = 0 if duro > 600 else fallos_seguidos + 1  # (así nunca se reinicia sin parar)
                pausa = 10 if not fallos_seguidos else min(600, 30 * 2 ** (fallos_seguidos - 1))
                if proceso.returncode == SALIDA_RECONECTAR and not fallos_seguidos:
                    pausa = 2
                    registro.info("Reconectando el bot...")
                else:
                    registro.info(f"El bot se cerró (código {proceso.returncode}). Lo vuelvo a abrir en {pausa} segundos...")
                proceso, espera_hasta = None, time.time() + pausa

            # El bot no está funcionando: abrirlo (ya mismo si se pidió o si cambió la configuración)
            if REINICIAR.exists():  # iniciar.bat: abrirlo ya, con yt-dlp al día
                REINICIAR.unlink(missing_ok=True)
                estado["ytdlp"], espera_hasta, fallos_seguidos = 0, 0.0, 0
            elif vigilados is not None and huellas() != vigilados:  # p. ej. se arregló el token en .env
                espera_hasta, fallos_seguidos = 0.0, 0
            if time.time() >= espera_hasta:
                if en_uso(PUERTO_BOT):  # el bot está abierto en otra ventana (p. ej. la ventana negra de antes)
                    if not otro_avisado:
                        registro.info("El bot ya está abierto en otra ventana: ciérrala y en segundo plano se abrirá solo.")
                        otro_avisado = True
                    espera_hasta = time.time() + 30
                else:
                    otro_avisado = False
                    preparar_dependencias(estado)
                    vigilados = huellas()
                    registro.info("Abriendo el bot...")
                    proceso, inicio = arrancar_bot(), time.time()
        except Exception:
            registro.info("Error en el vigilante:\n" + traceback.format_exc())
        time.sleep(5)
    mantener_despierta("no")
    yo.close()


# ---------------------------------------------------------------- Comandos de iniciar.bat / detener.bat
def instalar() -> int:
    if EN_SERVIDOR.exists():
        print("\n  *** El bot ahora funciona en tu SERVIDOR. Si también lo enciendes en esta laptop, publicará todo\n"
              "  *** dos veces. Para volver a usar la laptop, primero apaga el del servidor (servidor.bat, opción 4).\n")
        if input("  ¿Encenderlo de todas formas en esta laptop? Escribe S y presiona Enter (o solo Enter para no): ").strip().lower() not in ("s", "si", "sí"):
            return 3
        EN_SERVIDOR.unlink(missing_ok=True)
    DETENER.unlink(missing_ok=True)
    try:
        if inicio_automatico(True):
            print("  ✓ El bot arrancará solo cada vez que inicies sesión en Windows.")
    except OSError as e:
        print(f"  (No pude activar el inicio automático: {e})")
    modo = modo_suspension()
    if modo != "no":
        print("  ✓ La PC no se dormirá" + (" (tampoco con batería)" if modo == "si" else " mientras esté enchufada")
              + ": al cerrar la tapa o con el botón de\n    encendido solo se apaga la pantalla (EVITAR_SUSPENSION en .env).")
    if en_uso(PUERTO_VIGILANTE):
        REINICIAR.touch()
        print("  ✓ El bot ya estaba funcionando en segundo plano: se reinicia con lo último.")
    else:
        lanzar_segundo_plano()
        print("  ✓ El bot se está encendiendo en segundo plano.")
    return 0


def detener():
    try:
        inicio_automatico(False)
    except OSError:
        pass
    if not en_uso(PUERTO_VIGILANTE):
        devolver_energia(cargar_estado())
        print("\n  El bot en segundo plano no estaba encendido. Ya no arrancará solo con Windows.\n")
        return
    DETENER.touch()
    print("\n  Apagando el bot (si está publicando algo, espera a que termine; puede tardar hasta 2 minutos)...")
    for _ in range(SEGUNDOS_PARA_CERRAR + 30):
        if not en_uso(PUERTO_VIGILANTE):
            print("  ✓ Listo: el bot está apagado y ya no arrancará solo. Los ajustes de energía de Windows\n"
                  "    volvieron a como estaban. Para encenderlo de nuevo, abre iniciar.bat.\n")
            return
        time.sleep(1)
    print("  El bot todavía no se apagó. Espera un poco o reinicia la PC.\n")


def ver():
    """Muestra en vivo lo que hace el bot. Cerrar esta ventana no apaga el bot."""
    print("\n  ==================================================================")
    print("    El bot funciona en SEGUNDO PLANO: puedes cerrar esta ventana")
    print("    cuando quieras y el bot sigue funcionando (también se abre solo")
    print("    al prender la PC). Para apagarlo de verdad, abre detener.bat")
    print("  ==================================================================\n")
    print("  Lo último que hizo el bot (se actualiza en vivo):\n")
    posicion, cortada = None, False
    comprobado, avisado = time.time(), False  # (la primera comprobación, cuando ya tuvo tiempo de arrancar)
    try:
        while True:
            try:
                tamano = LOG.stat().st_size
            except OSError:
                tamano = 0
            if posicion is None:  # al abrir: solo lo último
                posicion = max(0, tamano - 6000)
                cortada = posicion > 0
            elif tamano < posicion:  # el registro empezó de nuevo (el viejo se guardó como bot.log.1)
                posicion, cortada = 0, False
            if tamano > posicion:
                with open(LOG, "rb") as f:
                    f.seek(posicion)
                    datos = f.read()
                posicion += len(datos)
                if cortada:  # no empezar a mitad de una línea
                    datos, cortada = datos.split(b"\n", 1)[-1], False
                sys.stdout.write(datos.decode("utf-8", "replace"))
                sys.stdout.flush()
            if time.time() - comprobado > 20:
                comprobado = time.time()
                encendido = en_uso(PUERTO_VIGILANTE)
                if not encendido and not avisado:
                    print("\n  *** El bot NO está encendido. Cierra esta ventana y abre iniciar.bat\n")
                avisado = not encendido
            time.sleep(1)
    except KeyboardInterrupt:
        pass


def llave_ssh() -> Path | None:
    """La llave SSH con la que servidor.bat entra al servidor (se crea una sola vez, solo para este bot)."""
    llave = CARPETA / "servidor.key"
    if not llave.exists():
        try:
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "solo-arte", "-f", str(llave)],
                           check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=60, creationflags=SIN_VENTANA)
        except Exception:
            return None
    if EN_WINDOWS:  # (ssh exige que solo tú puedas leerla)
        subprocess.run(["icacls", str(llave), "/inheritance:r", "/grant:r", f"{os.environ.get('USERNAME', '')}:R"],
                       capture_output=True, creationflags=SIN_VENTANA)
    else:
        llave.chmod(0o600)
    publica = llave.with_name("servidor.key.pub")
    return publica if publica.exists() else None


def preparar_servidor() -> int:
    """Apaga el bot de esta laptop y copia al portapapeles UN comando para Cloud Shell (la terminal de la
    página de Oracle) que crea el servidor gratis e instala ahí el bot con tus mismos ajustes (.env) y
    sabiendo hasta dónde ya revisó cada canal (estado.json). Ver crear_servidor_oracle.sh."""
    env = CARPETA / ".env"
    if not env.exists() or "pega_aqui_el_token" in env.read_text(encoding="utf-8", errors="replace"):
        print("\n  *** Todavía no tienes el token en .env: abre iniciar.bat primero.\n")
        return 1
    if en_uso(PUERTO_VIGILANTE):
        print("\n  Apagando el bot de esta laptop (el servidor lo reemplaza; así no publica todo dos veces)...")
        detener()
    if en_uso(PUERTO_BOT):
        print("\n  *** El bot sigue abierto en una ventana: ciérrala y vuelve a abrir preparar_servidor.bat\n")
        return 1
    try:
        inicio_automatico(False)
    except OSError:
        pass
    # El script que instala el bot en el servidor al prenderse por primera vez
    archivos = [(".env", env)] + [(n, CARPETA / n) for n in ("estado.json",) if (CARPETA / n).exists()]
    lineas = ["#!/bin/bash",
              "# Bot Solo Arte: instala el bot en este servidor. CONTIENE TU TOKEN: no lo compartas con nadie.",
              "mkdir -p /opt/solo-arte && cd /opt/solo-arte || exit 1"]
    for nombre, ruta in archivos:  # tu .env siempre gana; estado.json solo si el servidor aún no tiene uno
        lineas.append(("(umask 077; " if nombre == ".env" else f"[ -s {nombre} ] || (")
                      + f"echo '{base64.b64encode(ruta.read_bytes()).decode()}' | base64 -d > {nombre})")
    lineas += ["chmod 600 .env",
               f"curl -fsSL --retry 30 --retry-delay 10 -o /root/instalar_servidor.sh '{URL_BASE}/instalar_servidor.sh'",
               "bash /root/instalar_servidor.sh >> /var/log/solo-arte-instalacion.log 2>&1", ""]
    inicio = base64.b64encode("\n".join(lineas).encode()).decode()
    publica = llave_ssh()
    llave = base64.b64encode(publica.read_bytes()).decode() if publica else ""
    # UNA línea para Cloud Shell (empieza con espacio y borra el historial: así tu token no queda guardado ahí)
    comando = f" bash <(curl -fsSL {URL_BASE}/crear_servidor_oracle.sh) '{inicio}' '{llave}'; history -c"
    if EN_WINDOWS:
        subprocess.run(["clip"], input=comando.encode("ascii"), creationflags=SIN_VENTANA, check=True)
        os.startfile("https://cloud.oracle.com/")
    else:
        print(comando)
    EN_SERVIDOR.touch()
    print("\n  ==================================================================\n"
          "   ✓ El comando para crear tu servidor está COPIADO. Ahora, en la página de\n"
          "     Oracle que se acaba de abrir (https://cloud.oracle.com):\n\n"
          "     1. Inicia sesión con tu cuenta de Oracle.\n"
          "     2. Arriba a la derecha, haz clic en el ícono de herramientas para\n"
          "        desarrolladores (un cuadrito con  >_  o  </> ) y elige \"Cloud Shell\".\n"
          "        Abajo se abre una terminal negra (la primera vez tarda un minuto).\n"
          "     3. Haz clic dentro de la terminal y pega con Ctrl+V (si no pega: Ctrl+Shift+V\n"
          "        o clic derecho → Pegar; si el navegador pide permiso, acepta).\n"
          "        Luego presiona Enter.\n"
          "     4. Espera a que diga LISTO (unos 10 minutos). No hace falta hacer nada más.\n\n"
          "   Si dice que Oracle no tiene servidores gratis libres, más tarde abre otra vez\n"
          "   preparar_servidor.bat y pega de nuevo: sigue desde donde quedó.\n\n"
          "   El comando lleva tu token: pégalo SOLO ahí.\n"
          "   El bot de esta laptop quedó apagado. Si al final no creas el servidor, abre\n"
          "   iniciar.bat para volver a encenderlo aquí.\n"
          "  ==================================================================\n")
    return 0


if __name__ == "__main__":
    accion = sys.argv[1] if len(sys.argv) > 1 else ""
    if accion == "--instalar":
        sys.exit(instalar())
    elif accion == "--preparar-servidor":
        sys.exit(preparar_servidor())
    elif accion == "--detener":
        detener()
    elif accion == "--ver":
        ver()
    else:
        vigilar(reemplazo=accion == "--reemplazo", servicio=accion == "--servicio")
