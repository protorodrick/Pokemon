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
  * Si preparaste el servidor gratis de Oracle (preparar_servidor.bat), sigue intentando crearlo hasta que
    Oracle tenga lugar, instala ahí el bot, apaga el de la laptop y te avisa por mensaje privado de Discord.

iniciar.bat lo instala y lo enciende; detener.bat lo apaga. Uso directo:
  python segundo_plano.py             → vigila el bot (así lo arranca Windows, con pythonw.exe: sin ventana)
  python segundo_plano.py --instalar  → inicio automático + encenderlo ahora
  python segundo_plano.py --detener   → apagarlo y quitar el inicio automático
  python segundo_plano.py --ver       → mostrar en vivo lo que hace el bot
  python segundo_plano.py --servicio  → igual que sin nada, pero en un servidor (systemd lo abre y lo reabre)
  python segundo_plano.py --preparar-servidor → el comando que prepara tu cuenta de Oracle (preparar_servidor.bat)
"""

import ast
import base64
import email.utils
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
import urllib.error
import urllib.parse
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


def valor_env(nombre: str, minusculas: bool = True) -> str:
    try:
        for linea in (CARPETA / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            clave, _, valor = linea.partition("=")
            if clave.strip().lstrip("\ufeff") == nombre:
                valor = valor.split("#")[0].strip().strip("\"'")
                return valor.lower() if minusculas else valor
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


# ---------------------------------------------------------------- Servidor gratis de Oracle: la laptop lo consigue sola
# Oracle casi nunca tiene libres sus servidores gratis justo cuando uno los pide. Por eso preparar_servidor.bat y
# Cloud Shell solo dejan lista tu cuenta (la red y una llave para esta laptop), y desde ahí este programa sigue
# intentando crear el servidor cada pocos minutos (días, si hace falta) mientras el bot funciona en la laptop. Cuando
# lo consigue: instala el bot ahí, apaga el de la laptop (para no publicar todo dos veces) y te avisa por mensaje
# privado de Discord. Después revisa de vez en cuando que el servidor siga encendido (y si no, lo vuelve a encender).
ORACLE = CARPETA / "oracle.json"  # datos de tu cuenta de Oracle (no son secretos) y en qué va el servidor
LLAVE_API = CARPETA / "oracle_api.pem"  # la llave con la que esta laptop le pide cosas a Oracle (no la compartas)
ESPERANDO_ORACLE = CARPETA / "esperando_oracle.flag"  # preparar_servidor.bat: esperar los datos de Cloud Shell
IP_SERVIDOR = CARPETA / "servidor_ip.txt"  # (servidor.bat también la usa)
LLAVE_SSH = CARPETA / "servidor.key"
NOMBRE_SERVIDOR = "solo-arte"
MARCA_DATOS = "SOLO-ARTE-ORACLE"  # así empiezan los datos que Cloud Shell le manda a la laptop
URL_DISCORD = os.getenv("SOLO_ARTE_DISCORD_API") or "https://discord.com/api/v10"
URL_ORACLE = os.getenv("SOLO_ARTE_OCI_URL")  # (solo para pruebas)
FORMAS = (("VM.Standard.A1.Flex", "Ampere", {"ocpus": 1, "memoryInGBs": 1}),  # el mejor (y con 1 GB Oracle nunca
          ("VM.Standard.E2.1.Micro", "AMD", None))                         # lo ve "sin usar"); si no hay, el AMD
MINUTOS_BUSQUEDA = 3  # cada cuánto se intenta crear el servidor
SEGUNDOS_ENTRE_ZONAS = 10  # (Oracle limita los pedidos seguidos)
MINUTOS_INSTALACION = 30  # si el bot no se conecta en el servidor en este tiempo, sigue en la laptop
MINUTOS_REVISION_SERVIDOR = 30
_apagar_cazador = threading.Event()


def huella_api(publica) -> str:
    """La "huella" de la llave, como la muestra Oracle (aa:bb:cc...)."""
    return ":".join(f"{b:02x}" for b in hashlib.md5(publica.export_key(format="DER")).digest())


def llave_api(crear: bool = True):
    """La llave para la API de Oracle (se crea una sola vez, solo para este bot). None si no se pudo."""
    try:
        from Cryptodome.PublicKey import RSA
    except ImportError:
        if not crear or not pip("pycryptodomex"):
            return None
        from Cryptodome.PublicKey import RSA
    try:
        if not LLAVE_API.exists():
            if not crear:
                return None
            LLAVE_API.write_bytes(RSA.generate(2048).export_key())
            if EN_WINDOWS:  # (solo tú puedes leerla)
                subprocess.run(["icacls", str(LLAVE_API), "/inheritance:r", "/grant:r", f"{os.environ.get('USERNAME', '')}:F"],
                               capture_output=True, creationflags=SIN_VENTANA)
            else:
                LLAVE_API.chmod(0o600)
        return RSA.import_key(LLAVE_API.read_bytes())
    except (OSError, ValueError):
        return None


class Oracle:
    """Lo poco que esta laptop le pide a la API de Oracle, firmado con su llave (igual que la CLI oficial)."""

    def __init__(self, cuenta: dict):
        self.cuenta = cuenta
        self.llave = llave_api(crear=False)
        if self.llave is None:
            raise OSError("falta la llave de Oracle (oracle_api.pem)")
        self.id_llave = f"{cuenta['tenancy']}/{cuenta['user']}/{huella_api(self.llave.publickey())}"

    def pedir(self, metodo: str, servicio: str, ruta: str, cuerpo=None, **consulta) -> tuple[int, object]:
        """(código HTTP, respuesta). Código 0: sin internet."""
        from Cryptodome.Hash import SHA256
        from Cryptodome.Signature import pkcs1_15
        base = URL_ORACLE or f"https://{servicio}.{self.cuenta['region']}.oraclecloud.com"
        objetivo = "/20160918" + ruta + ("?" + urllib.parse.urlencode(consulta, quote_via=urllib.parse.quote) if consulta else "")
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else b""
        cabeceras = {"date": email.utils.formatdate(usegmt=True), "host": urllib.parse.urlsplit(base).netloc}
        firmadas = ["date", "(request-target)", "host"]
        if metodo in ("POST", "PUT"):
            cabeceras.update({"content-length": str(len(datos)), "content-type": "application/json",
                              "x-content-sha256": base64.b64encode(hashlib.sha256(datos).digest()).decode()})
            firmadas += ["content-length", "content-type", "x-content-sha256"]
        texto = "\n".join(f"(request-target): {metodo.lower()} {objetivo}" if h == "(request-target)" else f"{h}: {cabeceras[h]}"
                          for h in firmadas)
        firma = base64.b64encode(pkcs1_15.new(self.llave).sign(SHA256.new(texto.encode()))).decode()
        cabeceras["authorization"] = (f'Signature version="1",keyId="{self.id_llave}",algorithm="rsa-sha256",'
                                      f'headers="{" ".join(firmadas)}",signature="{firma}"')
        pedido = urllib.request.Request(base + objetivo, data=datos if metodo in ("POST", "PUT") else None, method=metodo,
                                        headers={**cabeceras, "accept": "application/json", "user-agent": "solo-arte-bot"})
        try:
            with urllib.request.urlopen(pedido, timeout=60) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"null")
            except ValueError:
                return e.code, None
        except Exception:
            return 0, None


def discord_api(metodo: str, ruta: str, datos=None):
    """Un pedido a Discord con el token del bot (el mismo de .env). None si falló."""
    token = valor_env("DISCORD_TOKEN", minusculas=False)
    if not token:
        return None
    pedido = urllib.request.Request(URL_DISCORD + ruta, method=metodo,
                                    data=json.dumps(datos).encode() if datos is not None else None,
                                    headers={"Authorization": f"Bot {token}", "Content-Type": "application/json",
                                             "User-Agent": "DiscordBot (https://github.com/protorodrick/Pokemon, 1)"})
    try:
        with urllib.request.urlopen(pedido, timeout=30) as r:
            cuerpo = r.read()
            return json.loads(cuerpo) if cuerpo else {}
    except Exception:
        return None


def canal_del_dueno(datos: dict) -> str | None:
    """El chat privado entre el bot y tú (el dueño del bot)."""
    if datos.get("dm"):
        return datos["dm"]
    app = discord_api("GET", "/oauth2/applications/@me") or {}
    dueno = (app.get("team") or {}).get("owner_user_id") or (app.get("owner") or {}).get("id")
    canal = (discord_api("POST", "/users/@me/channels", {"recipient_id": dueno}) or {}).get("id") if dueno else None
    if canal:
        datos["dm"] = canal
    return canal


def avisar_dueno(datos: dict, texto: str):
    registro.info(re.sub(r"[*`]", "", texto))
    canal = canal_del_dueno(datos)
    if canal:
        discord_api("POST", f"/channels/{canal}/messages", {"content": texto})


def leer_oracle() -> dict:
    try:
        datos = json.loads(ORACLE.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_oracle(datos: dict):
    try:
        temporal = ORACLE.with_suffix(".tmp")
        temporal.write_text(json.dumps(datos, indent=1), encoding="utf-8")
        os.replace(temporal, ORACLE)
    except OSError:
        pass


def servidor_confirmado() -> bool:
    """¿De verdad hay un servidor con el bot (o se está instalando)? (servidor.flag solo no alcanza)"""
    return leer_oracle().get("estado") in ("instalando", "listo") or IP_SERVIDOR.exists()


def datos_de_cloud_shell(datos: dict) -> dict | None:
    """Los datos de tu cuenta de Oracle que Cloud Shell le mandó a esta laptop por mensaje privado (el bot se
    los manda a sí mismo en el chat contigo). Se borran al leerlos."""
    canal = canal_del_dueno(datos)
    yo = (discord_api("GET", "/users/@me") or {}).get("id")
    if not canal or not yo:
        return None
    mia = huella_api(llave_api(crear=False).publickey()) if llave_api(crear=False) else None
    encontrados = []
    for m in discord_api("GET", f"/channels/{canal}/messages?limit=50") or []:
        hallado = re.search(MARCA_DATOS + r" ([A-Za-z0-9+/=]{20,})", m.get("content") or "")
        if not hallado or (m.get("author") or {}).get("id") != yo:
            continue
        try:
            cuenta = json.loads(base64.b64decode(hallado.group(1)))
        except ValueError:
            continue
        if not all(cuenta.get(k) for k in ("tenancy", "user", "region", "subred")) or cuenta.get("fingerprint") != mia:
            continue  # (de otra laptop o de una llave vieja)
        encontrados.append(cuenta)
        discord_api("DELETE", f"/channels/{canal}/messages/{m['id']}")
    return encontrados[0] if encontrados else None  # (los mensajes llegan del más nuevo al más viejo)


def script_inicio() -> str:
    """El script que instala el bot en el servidor al prenderse por primera vez, con tu .env y sabiendo hasta
    dónde ya revisó cada canal (estado.json)."""
    archivos = [(".env", CARPETA / ".env")] + [(n, CARPETA / n) for n in ("estado.json",) if (CARPETA / n).exists()]
    lineas = ["#!/bin/bash",
              "# Bot Solo Arte: instala el bot en este servidor. CONTIENE TU TOKEN: no lo compartas con nadie.",
              "mkdir -p /opt/solo-arte && cd /opt/solo-arte || exit 1"]
    for nombre, ruta in archivos:  # tu .env siempre gana; estado.json solo si el servidor aún no tiene uno
        lineas.append(("(umask 077; " if nombre == ".env" else f"[ -s {nombre} ] || (")
                      + f"echo '{base64.b64encode(ruta.read_bytes()).decode()}' | base64 -d > {nombre})")
    lineas += ["chmod 600 .env",
               "command -v curl >/dev/null || { apt-get -q -o DPkg::Lock::Timeout=900 update; "
               "apt-get -q -o DPkg::Lock::Timeout=900 install -y curl; }",
               f"curl -fsSL --retry 30 --retry-delay 10 -o /root/instalar_servidor.sh '{URL_BASE}/instalar_servidor.sh'",
               "bash /root/instalar_servidor.sh >> /var/log/solo-arte-instalacion.log 2>&1", ""]
    return "\n".join(lineas)


def ssh_servidor(ip: str, comando: str, segundos: int = 90) -> tuple[int, str] | None:
    """Ejecuta algo en el servidor (con servidor.key). None si esta PC no tiene ssh."""
    try:
        r = subprocess.run(["ssh", "-i", str(LLAVE_SSH), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=no",
                            "-o", f"UserKnownHostsFile={os.devnull}", "-o", "ConnectTimeout=15", "-o", "LogLevel=ERROR",
                            f"ubuntu@{ip}", comando], capture_output=True, stdin=subprocess.DEVNULL, timeout=segundos,
                           creationflags=SIN_VENTANA)
        return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")
    except FileNotFoundError:
        return None
    except Exception:
        return 255, ""


def revisar_instalacion(ip: str) -> tuple[str, str]:
    """En qué va el bot en el servidor: conectado, error, aviso (le falta algo), sinacceso, sinssh o "" (aún no)."""
    res = ssh_servidor(ip, "cat /var/log/solo-arte-instalacion.log 2>/dev/null; echo ===; "
                           "tail -n 60 /opt/solo-arte/bot.log 2>/dev/null; echo ===; systemctl is-active solo-arte 2>/dev/null")
    if res is None:
        return "sinssh", ""
    salida = res[1]
    instalacion, _, resto = salida.partition("===")
    log_bot, _, activo = resto.partition("===")
    if "Conectado como" in log_bot and activo.strip().startswith("active"):
        return "conectado", [x for x in log_bot.splitlines() if "Conectado como" in x][-1].strip()
    errores = re.findall(r"^[0-9-]{10} [0-9:]{8}  ERROR.*$", instalacion, re.M)
    if errores:
        return "error", "\n".join(errores[-3:])
    avisos = re.findall(r"^\*\*\* .*$", log_bot, re.M)
    if avisos:
        return "aviso", "\n".join(avisos[-6:])
    if "Permission denied" in salida:
        return "sinacceso", ""
    return "", ""


def ip_publica(o: Oracle, instancia: str) -> str | None:
    _, conexiones = o.pedir("GET", "iaas", "/vnicAttachments", compartmentId=o.cuenta["tenancy"], instanceId=instancia)
    for c in conexiones if isinstance(conexiones, list) else []:
        if c.get("vnicId") and c.get("lifecycleState") == "ATTACHED":
            _, vnic = o.pedir("GET", "iaas", f"/vnics/{c['vnicId']}")
            if isinstance(vnic, dict) and vnic.get("publicIp"):
                return vnic["publicIp"]
    return None


def imagen_ubuntu(o: Oracle, datos: dict, forma: str) -> str | None:
    """Ubuntu 24.04 para esa clase de servidor (la normal, no la "Minimal"). Se busca una vez al día."""
    guardadas = datos.setdefault("imagenes", {})
    if guardadas.get(forma) and time.time() - datos.get("imagenes_fecha", 0) < 86400:
        return guardadas[forma]
    codigo, lista = o.pedir("GET", "iaas", "/images", compartmentId=o.cuenta["tenancy"], operatingSystem="Canonical Ubuntu",
                            operatingSystemVersion="24.04", shape=forma, sortBy="TIMECREATED", sortOrder="DESC")
    if codigo != 200 or not isinstance(lista, list):
        return guardadas.get(forma)
    normales = [i["id"] for i in lista if i.get("id") and "minimal" not in (i.get("displayName") or "").lower()]
    if normales:
        guardadas[forma], datos["imagenes_fecha"] = normales[0], time.time()
    return guardadas.get(forma)


def llaves_ssh_servidor(datos: dict) -> str:
    llaves = []
    publica = LLAVE_SSH.with_name("servidor.key.pub")
    if publica.exists() or llave_ssh():
        llaves.append(publica.read_text(encoding="utf-8", errors="replace").strip())
    if datos["cuenta"].get("llave_cs"):
        llaves.append(datos["cuenta"]["llave_cs"].strip())
    return "\n".join(x for x in llaves if x.startswith("ssh-")) + "\n"


def problema_de_oracle(datos: dict, clave: str, texto: str, horas: float = 24):
    """Un aviso por mensaje privado, pero no más de uno cada tantas horas por el mismo problema."""
    avisos = datos.setdefault("avisos", {})
    if time.time() - avisos.get(clave, 0) > horas * 3600:
        avisos[clave] = time.time()
        avisar_dueno(datos, texto)


def llave_rechazada(datos: dict):
    datos.setdefault("sin_llave_desde", time.time())
    datos["proximo"] = time.time() + 600
    if time.time() - datos["sin_llave_desde"] > 3600:  # (una llave nueva puede tardar unos minutos en funcionar)
        problema_de_oracle(datos, "llave", "⚠️ Oracle no acepta la llave de tu laptop. Abre **preparar_servidor.bat** y pega el "
                                           "comando en Cloud Shell otra vez (sigue desde donde quedó).")


def buscar_servidor(datos: dict):
    """Una vuelta: ¿ya existe el servidor? Si no, se intenta crear (Ampere y, si no hay, AMD) en cada zona."""
    o, c = Oracle(datos["cuenta"]), datos["cuenta"]
    codigo, lista = o.pedir("GET", "iaas", "/instances", compartmentId=c["tenancy"], displayName=NOMBRE_SERVIDOR)
    if codigo == 401:
        return llave_rechazada(datos)
    if codigo != 200:
        datos["proximo"] = time.time() + (900 if codigo == 429 else 120)
        return
    datos.pop("sin_llave_desde", None)
    vivos = [i for i in lista if i.get("lifecycleState") not in ("TERMINATED", "TERMINATING")] if isinstance(lista, list) else []
    if vivos:  # (p. ej. lo creó Cloud Shell, o se creó justo cuando esta laptop se apagó)
        return empezar_instalacion(datos, vivos[0]["id"], None)
    if not datos.get("zonas"):
        _, zonas = o.pedir("GET", "identity", "/availabilityDomains", compartmentId=c["tenancy"])
        datos["zonas"] = [z["name"] for z in zonas if z.get("name")] if isinstance(zonas, list) else []
        if not datos["zonas"]:
            datos["proximo"] = time.time() + 300
            return
    if not datos.get("buscando_desde"):
        datos["buscando_desde"] = time.time()
        registro.info(f"Buscando un servidor gratis libre en Oracle (se intenta cada {MINUTOS_BUSQUEDA} minutos; "
                      "puede tardar horas o días). Mientras tanto el bot sigue funcionando en esta laptop.")
    bloqueadas, ultimo_error, primero = datos.setdefault("bloqueadas", {}), None, True
    inicio = script_inicio()
    for forma, nombre, configuracion in FORMAS:
        imagen = imagen_ubuntu(o, datos, forma)
        for zona in datos["zonas"]:
            if not imagen or bloqueadas.get(f"{forma} {zona}", 0) > time.time():
                continue
            if not primero and _apagar_cazador.wait(SEGUNDOS_ENTRE_ZONAS):
                return
            primero = False
            datos["intentos"] = datos.get("intentos", 0) + 1
            codigo, r = o.pedir("POST", "iaas", "/instances", {
                "availabilityDomain": zona, "compartmentId": c["tenancy"], "displayName": NOMBRE_SERVIDOR, "shape": forma,
                **({"shapeConfig": configuracion} if configuracion else {}),
                "sourceDetails": {"sourceType": "image", "imageId": imagen, "bootVolumeSizeInGBs": 50},
                "createVnicDetails": {"subnetId": c["subred"], "assignPublicIp": True},
                "metadata": {"ssh_authorized_keys": llaves_ssh_servidor(datos),
                             "user_data": base64.b64encode(inicio.encode()).decode()}})
            if codigo == 200 and isinstance(r, dict) and r.get("id"):
                return empezar_instalacion(datos, r["id"], nombre)
            mensaje = (r or {}).get("message", "") if isinstance(r, dict) else ""
            if codigo == 401:
                return llave_rechazada(datos)
            if codigo == 429:  # Oracle pide ir más despacio
                datos["espera"] = min(1800, max(300, datos.get("espera", 0) * 2))
                datos["proximo"] = time.time() + datos["espera"]
                return
            if codigo == 0:  # sin internet
                datos["proximo"] = time.time() + 120
                return
            if "capacity" not in mensaje.lower():  # (no es "no hay lugar": otra cosa que no se arregla sola enseguida)
                bloqueadas[f"{forma} {zona}"] = time.time() + 3600
                ultimo_error = f"{codigo} {mensaje}".strip()
                if codigo == 404:
                    datos.pop("imagenes", None)
                registro.info(f"Oracle no dejó crear el servidor {nombre} en la zona {zona.split(':')[-1]}: {ultimo_error}")
    datos["espera"], datos["proximo"] = 0, time.time() + MINUTOS_BUSQUEDA * 60
    if ultimo_error and all(bloqueadas.get(f"{f} {z}", 0) > time.time() for f, _, _ in FORMAS for z in datos["zonas"]):
        problema_de_oracle(datos, "bloqueado", f"⚠️ Oracle no deja crear el servidor: `{ultimo_error[:300]}`\nSigo intentando "
                           "cada hora. Si acabas de crear la cuenta, es normal las primeras horas; si sigue así mañana, "
                           "mándale una captura de este mensaje a Claude.")
    if time.time() - datos.get("resumen", 0) > 6 * 3600:
        datos["resumen"] = time.time()
        registro.info(f"Oracle todavía no tiene servidores gratis libres ({datos['intentos']} intentos). Sigo intentando...")


def empezar_instalacion(datos: dict, instancia: str, nombre: str | None):
    datos.update(estado="instalando", id=instancia, ip=None, desde=time.time(), proximo=time.time() + 30)
    for clave in ("bloqueadas", "buscando_desde", "espera", "sin_llave_desde"):
        datos.pop(clave, None)
    EN_SERVIDOR.touch()  # el bot de esta laptop se apaga: si no, publicaría todo dos veces
    if nombre:
        avisar_dueno(datos, f"🎉 ¡Conseguí tu servidor gratis en Oracle ({nombre})! Estoy instalando el bot ahí "
                            "(unos 10 minutos). Mientras tanto el bot de tu laptop se apaga, para no publicar todo dos veces.")
    else:
        registro.info("Tu servidor de Oracle ya existe: reviso que el bot funcione ahí (el de esta laptop se apaga "
                      "mientras tanto, para no publicar todo dos veces).")


def instalacion_fallida(datos: dict, texto: str):
    """El bot vuelve a la laptop (y se apaga el del servidor, si llegó a encenderse)."""
    if datos.get("ip"):
        ssh_servidor(datos["ip"], "sudo systemctl disable --now solo-arte")
    datos.update(estado="fallo", proximo=0)
    EN_SERVIDOR.unlink(missing_ok=True)
    avisar_dueno(datos, texto + "\nEl bot sigue funcionando en tu laptop. Mándale una captura de este mensaje a Claude.")


def revisar_nuevo_servidor(datos: dict):
    """El servidor ya existe: esperar a que encienda y a que el bot se conecte ahí."""
    o = Oracle(datos["cuenta"])
    codigo, servidor = o.pedir("GET", "iaas", f"/instances/{datos['id']}")
    datos["proximo"] = time.time() + 20
    if codigo == 404 or (isinstance(servidor, dict) and servidor.get("lifecycleState") in ("TERMINATED", "TERMINATING")):
        EN_SERVIDOR.unlink(missing_ok=True)
        datos.update(estado="buscando", id=None, proximo=0)
        return
    if codigo != 200 or not isinstance(servidor, dict):
        return llave_rechazada(datos) if codigo == 401 else None
    if servidor.get("lifecycleState") == "STOPPED":
        o.pedir("POST", "iaas", f"/instances/{datos['id']}", action="START")
    if servidor.get("lifecycleState") != "RUNNING":
        return
    datos["ip"] = datos.get("ip") or ip_publica(o, datos["id"])
    if not datos["ip"]:
        return
    IP_SERVIDOR.write_text(datos["ip"] + "\n", encoding="utf-8")
    estado, detalle = revisar_instalacion(datos["ip"])
    minutos = (time.time() - datos.get("desde", time.time())) / 60
    if estado == "conectado":
        datos.update(estado="listo", proximo=time.time() + MINUTOS_REVISION_SERVIDOR * 60)
        avisar_dueno(datos, "✅ **El bot ya funciona en tu servidor de Oracle, las 24 horas.** Tu laptop ya no tiene que "
                            f"estar prendida: puede dormirse o apagarse cuando quieras.\n`{detalle}`\n"
                            f"(IP del servidor: {datos['ip']}; servidor.bat ya la tiene puesta.)")
    elif estado == "error":
        instalacion_fallida(datos, f"⚠️ El servidor de Oracle se creó, pero la instalación del bot falló:\n```{detalle[:1500]}```")
    elif estado == "aviso":
        instalacion_fallida(datos, f"⚠️ El bot del servidor no pudo conectarse:\n```{detalle[:1500]}```")
    elif estado in ("sinacceso", "sinssh") and minutos > 15:  # no se puede revisar desde aquí: se da por hecho
        datos.update(estado="listo", proximo=time.time() + MINUTOS_REVISION_SERVIDOR * 60)
        avisar_dueno(datos, "✅ Tu servidor de Oracle está creado y el bot debería estar funcionando ahí (no pude revisarlo "
                            "desde la laptop). Si el bot no aparece en línea en Discord, abre iniciar.bat.")
    elif minutos > MINUTOS_INSTALACION:
        instalacion_fallida(datos, f"⚠️ El bot no terminó de instalarse en tu servidor de Oracle en {MINUTOS_INSTALACION} minutos.")


def vigilar_servidor(datos: dict):
    """Ya funciona: de vez en cuando se revisa que el servidor siga encendido (Oracle puede apagar los gratis)."""
    datos["proximo"] = time.time() + MINUTOS_REVISION_SERVIDOR * 60
    o = Oracle(datos["cuenta"])
    codigo, servidor = o.pedir("GET", "iaas", f"/instances/{datos['id']}")
    if codigo == 401:
        return llave_rechazada(datos)
    datos.pop("sin_llave_desde", None)
    estado = servidor.get("lifecycleState") if isinstance(servidor, dict) else None
    if codigo == 404 or estado in ("TERMINATED", "TERMINATING"):
        datos.update(estado="buscando", id=None, ip=None, proximo=0)
        IP_SERVIDOR.unlink(missing_ok=True)
        EN_SERVIDOR.unlink(missing_ok=True)
        avisar_dueno(datos, "⚠️ Tu servidor de Oracle ya no existe. El bot vuelve a funcionar en tu laptop y busco otro "
                            "servidor gratis.")
    elif estado == "STOPPED":
        o.pedir("POST", "iaas", f"/instances/{datos['id']}", action="START")
        avisar_dueno(datos, "🔌 Tu servidor de Oracle estaba apagado (Oracle a veces apaga los gratis): lo volví a encender. "
                            "El bot vuelve a funcionar ahí en un par de minutos.")


def paso_cazador():
    """Lo que toque ahora: leer los datos de Cloud Shell, buscar el servidor, revisar la instalación o vigilarlo."""
    datos = leer_oracle()
    if ESPERANDO_ORACLE.exists():
        try:
            edad = time.time() - ESPERANDO_ORACLE.stat().st_mtime
        except OSError:
            edad = 0
        if edad > 14 * 86400:
            ESPERANDO_ORACLE.unlink(missing_ok=True)
        elif time.time() >= datos.get("leer_dm", 0):
            datos["leer_dm"] = time.time() + (15 if edad < 7200 else 300)
            cuenta = datos_de_cloud_shell(datos)
            if cuenta:
                ESPERANDO_ORACLE.unlink(missing_ok=True)
                seguir = datos.get("estado") in ("instalando", "listo") and (datos.get("cuenta") or {}).get("tenancy") == cuenta["tenancy"]
                datos.update(cuenta=cuenta, proximo=0)
                for clave in ("zonas", "imagenes", "bloqueadas", "avisos", "sin_llave_desde", "espera"):
                    datos.pop(clave, None)
                if not seguir:
                    datos.update(estado="buscando", id=None, ip=None, intentos=0)
                    avisar_dueno(datos, "🔎 **Listo: tu laptop ya está buscando un servidor gratis libre en Oracle.** Puede "
                                        "tardar horas o días (Oracle libera lugares de vez en cuando). No tienes que hacer nada: "
                                        "el bot sigue funcionando en tu laptop mientras tanto, y te aviso aquí cuando el servidor "
                                        "esté listo.")
            guardar_oracle(datos)
    if not datos.get("cuenta") or time.time() < datos.get("proximo", 0):
        return
    estado = datos.get("estado")
    if estado == "buscando":
        buscar_servidor(datos)
    elif estado == "instalando":
        revisar_nuevo_servidor(datos)
    elif estado == "listo":
        vigilar_servidor(datos)
    else:
        return
    guardar_oracle(datos)


def cazador():
    while not _apagar_cazador.wait(15):
        try:
            paso_cazador()
        except Exception:
            registro.info("Error con el servidor de Oracle:\n" + traceback.format_exc())
            _apagar_cazador.wait(300)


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
    else:  # en la laptop: conseguir el servidor de Oracle (si lo preparaste) y vigilarlo
        threading.Thread(target=cazador, daemon=True).start()
    registro.info(f"Funcionando en segundo plano (carpeta {CARPETA}).")
    estado = cargar_estado()
    propia = huella(ESTE)
    proceso, inicio, espera_hasta, fallos_seguidos, vigilados, otro_avisado = None, 0.0, 0.0, 0, None, False
    modo_puesto, energia_revisada = None, 0.0
    while True:
        try:
            en_servidor = not servicio and EN_SERVIDOR.exists()  # el bot funciona en el servidor de Oracle
            modo = "no" if en_servidor else modo_suspension()  # (entonces la laptop puede dormirse como siempre)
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
                    _apagar_cazador.set()
                    yo.close()
                    if not servicio:  # (como servicio, systemd lo vuelve a abrir solo, ya con la versión nueva)
                        lanzar_segundo_plano("--reemplazo")
                    return
            if time.time() - estado.get("busqueda", 0) > HORAS_ACTUALIZAR * 3600:
                estado["busqueda"] = time.time()
                guardar_estado(estado)
                buscar_actualizacion()
            if en_servidor:  # aquí no se abre (publicaría todo dos veces); si se quita servidor.flag, vuelve solo
                if proceso is not None:
                    parar_bot(proceso, "El bot ahora funciona en tu servidor de Oracle: lo apago en esta laptop.")
                    proceso, espera_hasta, fallos_seguidos = None, 0.0, 0
                time.sleep(5)
                continue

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
    _apagar_cazador.set()
    mantener_despierta("no")
    yo.close()


# ---------------------------------------------------------------- Comandos de iniciar.bat / detener.bat
def instalar() -> int:
    if EN_SERVIDOR.exists() and servidor_confirmado():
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
    """Copia al portapapeles UN comando para Cloud Shell (la terminal de la página de Oracle). Ese comando deja
    lista tu cuenta: la red del servidor y una llave para que esta laptop pueda pedirle a Oracle que lo cree.
    Desde ahí, esta laptop sigue intentando sola hasta conseguirlo (ver "Servidor gratis de Oracle" arriba).
    El bot de la laptop sigue funcionando mientras tanto. Ver crear_servidor_oracle.sh."""
    env = CARPETA / ".env"
    if not env.exists() or "pega_aqui_el_token" in env.read_text(encoding="utf-8", errors="replace"):
        print("\n  *** Todavía no tienes el token en .env: abre iniciar.bat primero.\n")
        return 1
    llave = llave_api()
    if llave is None:
        print("\n  *** No pude crear la llave para Oracle (falta un componente de Python). Revisa tu internet,\n"
              "  *** abre iniciar.bat una vez y luego otra vez preparar_servidor.bat\n")
        return 1
    inicio = base64.b64encode(script_inicio().encode()).decode()
    publica = llave_ssh()
    ssh = base64.b64encode(publica.read_bytes()).decode() if publica else ""
    api = base64.b64encode(llave.publickey().export_key()).decode()
    # UNA línea para Cloud Shell (empieza con espacio y borra el historial: así tu token no queda guardado ahí)
    comando = f" bash <(curl -fsSL {URL_BASE}/crear_servidor_oracle.sh) '{inicio}' '{ssh}' '{api}'; history -c"
    if EN_WINDOWS:
        subprocess.run(["clip"], input=comando.encode("ascii"), creationflags=SIN_VENTANA, check=True)
        os.startfile("https://cloud.oracle.com/")
    else:
        print(comando)
    ESPERANDO_ORACLE.touch()  # el bot de la laptop espera los datos que le mande Cloud Shell
    if EN_SERVIDOR.exists() and not servidor_confirmado():
        EN_SERVIDOR.unlink(missing_ok=True)  # (de una versión anterior: todavía no hay servidor)
    if not en_uso(PUERTO_VIGILANTE) and not en_uso(PUERTO_BOT):  # el bot de la laptop sigue (o vuelve a) funcionar
        DETENER.unlink(missing_ok=True)
        try:
            inicio_automatico(True)
        except OSError:
            pass
        lanzar_segundo_plano()
    print("\n  ==================================================================\n"
          "   ✓ El comando está COPIADO. En la página de Oracle que se acaba de abrir\n"
          "     (https://cloud.oracle.com):\n\n"
          "     1. Inicia sesión con tu cuenta de Oracle.\n"
          "     2. Arriba a la derecha, haz clic en el ícono de herramientas para\n"
          "        desarrolladores (un cuadrito con  >_  o  </> ) y elige \"Cloud Shell\".\n"
          "     3. Haz clic dentro de la terminal negra y pega con Ctrl+V (si no pega:\n"
          "        Ctrl+Shift+V o clic derecho → Pegar). Luego presiona Enter.\n"
          "     4. Cuando diga LISTO (1 o 2 minutos), cierra la página. Eso es todo.\n\n"
          "   Desde ahí, tu laptop sigue intentando sola crear el servidor (aunque Oracle\n"
          "   tarde horas o días en tener lugar) y te avisa por mensaje privado de Discord\n"
          "   cuando el bot ya funcione ahí. Mientras tanto, el bot sigue en tu laptop.\n\n"
          "   El comando lleva tu token: pégalo SOLO ahí.\n"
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
