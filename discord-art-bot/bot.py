"""
Bot "Solo Arte" para Discord: mantiene los canales de arte con SOLO arte.

QUÉ HACE en los canales de arte (#arte y #arte-nsfw, y los que pongas en CANALES_ARTE del archivo .env):
  * Mensaje con solo imágenes subidas desde la PC o el celular → se queda tal cual.
  * Link de una publicación (X, Bluesky, TikTok, Instagram, pixiv, YouTube, Reddit... o cualquier página)
    → se borra y en su lugar aparecen las imágenes, GIFs o videos de la publicación, sin el link ni el
    texto, con el nombre y la foto de quien lo compartió. Debajo va el autor original (OP), con su foto y
    su nombre; al hacer clic, Discord pregunta si quieres abrir la publicación.
  * Imagen + texto → la imagen se vuelve a publicar sin el texto.
  * Todo lo demás (texto, stickers, encuestas, GIFs o videos subidos como archivo...) → se borra y se le
    avisa a la persona (en el canal, con un aviso que se borra solo, y por mensaje privado).
  * Cada cosa se sube en su formato real: imágenes .jpg/.png, GIFs .gif (nunca como video) y videos .mp4.
  * Al encender, y cada pocos minutos, repasa los mensajes anteriores. Los mensajes fijados nunca se tocan.
  * No tiene comandos: nadie en Discord puede activarlo en otros canales ni cambiar cómo funciona.

CÓMO ESTÁ ORGANIZADO este archivo (de arriba hacia abajo):
  1. Configuración (lo que se puede cambiar en el archivo .env)
  2. Utilidades (links, páginas web, tipos de archivo, el recuadro del autor)
  3. ffmpeg (GIFs, videos e imágenes) y yt-dlp (videos de otras páginas)
  4. El bot: arranque y repaso de canales → reglas de cada mensaje → publicar y avisar
     → bajar y convertir cada cosa → sacar el contenido de cada link según la página
"""

import asyncio
import base64
import io
import json
import logging
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlparse

import aiohttp
import discord
from discord import app_commands  # solo para quitar el comando /solo-arte de una versión vieja
from dotenv import load_dotenv

load_dotenv()

# Herramientas opcionales (iniciar.bat las instala solas)
try:  # ffmpeg: pasa videos a .gif de verdad, comprime videos y convierte imágenes raras a PNG/JPG
    import imageio_ffmpeg

    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = shutil.which("ffmpeg")

try:  # yt-dlp: saca los videos de casi cualquier página (YouTube, Vimeo, Reddit, Twitch...)
    import yt_dlp
    from yt_dlp.extractor import gen_extractor_classes
except Exception:
    yt_dlp = None

try:  # Deno: YouTube lo necesita para entregar sus videos
    import deno as _deno

    DENO = _deno.find_deno_bin()
except Exception:
    DENO = shutil.which("deno")

VERSION = "2026.12.11-9"
URL_VERSION = ("https://raw.githubusercontent.com/protorodrick/Pokemon/"
               "claude/discord-art-channel-images-perluq/discord-art-bot/bot.py")


# ================================================================ 1. Configuración
def _texto(nombre: str) -> str:
    return os.getenv(nombre, "").strip().strip("\"'").strip()


def _si(nombre: str, defecto: bool) -> bool:
    valor = _texto(nombre).lower()
    return defecto if not valor else valor in ("si", "sí", "yes", "y", "true", "1", "on")


def _numero(nombre: str, defecto: float) -> float:
    m = re.search(r"\d+(?:[.,]\d+)?", _texto(nombre))
    return float(m.group().replace(",", ".")) if m else defecto


TOKEN = _texto("DISCORD_TOKEN")
# Canales de arte. Solo el dueño del bot los cambia: aquí o en CANALES_ARTE del archivo .env.
CANALES_FIJOS = {
    1580745260013846668,  # #arte
    1580747585595904040,  # #arte-nsfw
}
CANALES_ARTE = CANALES_FIJOS | {int(x) for x in re.findall(r"\d{15,}", os.getenv("CANALES_ARTE", ""))}
PERMITIR_GIFS_SUBIDOS = _si("PERMITIR_GIFS", False)  # archivos .gif subidos desde la PC o el celular
VISTA_PREVIA_GENERICA = _si("VISTA_PREVIA_OTRAS_PAGINAS", True)  # YouTube, Reddit, blogs... (no X, Bluesky, etc.)
MOSTRAR_AUTOR_ORIGINAL = _si("MOSTRAR_AUTOR_ORIGINAL", True)
AVISO_EN_CANAL = _si("AVISO_EN_CANAL", True)
SEGUNDOS_AVISO = _numero("SEGUNDOS_AVISO", 8)
AVISAR_POR_MD = _si("AVISAR_POR_MENSAJE_DIRECTO", True)
LIMPIAR_HISTORIAL = _si("LIMPIAR_HISTORIAL", True)
# Opcional: la cookie "auth_token" de una cuenta de X. X solo muestra los tweets +18 a cuentas con sesión iniciada.
X_AUTH_TOKEN = _texto("X_AUTH_TOKEN")

NOMBRE_WEBHOOK = "Solo Arte"
MAX_LINKS_POR_MENSAJE = 5
MAX_ARCHIVOS_POR_ENVIO = 10  # límite de Discord
MAX_IMAGEN = 40 * 1024 * 1024  # imágenes más pesadas no se bajan
MAX_DESCARGA = 300 * 1024 * 1024  # videos más pesados no se bajan
MAX_SEGUNDOS_VIDEO = 15 * 60  # videos más largos no se intentan (no cabrían en Discord)
MAX_INTENTOS = 3  # si publicar falla, se reintenta en las siguientes revisiones; después se deja el original
MINUTOS_REVISION = 3  # cada cuánto se repasan los canales (por si algo se escapó o se dio acceso a uno nuevo)
HORAS_BUSCAR_VERSION = 6  # cada cuánto se revisa si hay una versión nueva del bot
VERSION_REPARACION = 2  # al subirlo, el bot revisa una vez lo que publicó antes y corrige lo que quedó mal
ARCHIVO_ESTADO = Path(__file__).with_name("estado.json")  # hasta dónde se revisó cada canal
PUERTO_CANDADO = 47613  # para no abrir el bot dos veces a la vez
SEGUNDO_PLANO = os.getenv("SOLO_ARTE_SEGUNDO_PLANO") == "1"  # lo abrió segundo_plano.py (sin ventana)
ARCHIVO_CERRAR = Path(__file__).with_name("cerrar_bot.flag")  # segundo_plano.py lo crea para cerrar el bot
PUERTO_SEGUNDO_PLANO = 47614  # el candado de segundo_plano.py
SALIDA_RECONECTAR = 75  # código con el que el bot se cierra para que segundo_plano.py lo reconecte ya
URL_DISCORD = "https://discord.com/api/v10/gateway"  # para saber si hay internet (y Discord responde)
TEXTO_REGLA = ("En este canal solo se pueden publicar **imágenes** (desde tu PC o la galería del celular) "
               "o **links** de publicaciones con imágenes, GIFs o videos. "
               "Los GIFs y videos solo se aceptan por link. 🎨")
MOTIVO_GENERICO = ("No pude sacar imágenes, GIFs ni videos de ese link (no tiene, la página no lo permite "
                   "o el video es demasiado largo). ")

UA_NAVEGADOR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
UA_DISCORD = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
UA_FACEBOOK = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"

DOMINIOS_BLOQUEADOS = ("tenor.com", "giphy.com", "gfycat.com", "klipy.com")  # GIFs de reacción: nunca
DOMINIOS_TWITTER = ("twitter.com", "x.com", "fxtwitter.com", "vxtwitter.com", "fixupx.com",
                    "fixvx.com", "twittpr.com", "nitter.net", "xcancel.com")
DOMINIOS_INSTAGRAM = ("instagram.com", "ddinstagram.com", "kkinstagram.com", "instagramez.com",
                      "uuinstagram.com", "vxinstagram.com")
ESPEJOS_INSTAGRAM = ("kkinstagram.com", "instagramez.com", "uuinstagram.com", "ddinstagram.com")  # en orden
DOMINIOS_TIKTOK = ("tiktok.com",)  # incluye vm.tiktok.com y vt.tiktok.com
DOMINIOS_BLUESKY = ("bsky.app",)
DOMINIOS_PIXIV = ("pixiv.net",)
DOMINIOS_YOUTUBE = ("youtube.com", "youtu.be")
DOMINIOS_DISCORD = ("discordapp.com", "discordapp.net", "discord.com", "discord.gg")
# Links para compartir archivos guardados en la nube o en apps: se baja el archivo de verdad (su vista
# previa suele ser solo un ícono de "archivo", que nunca se publica)
SITIOS_ALMACENAMIENTO = {
    "icloud.com": "iCloud", "drive.google.com": "Google Drive", "docs.google.com": "Google Drive",
    "drive.usercontent.google.com": "Google Drive", "dropbox.com": "Dropbox", "dropboxusercontent.com": "Dropbox",
    "db.tt": "Dropbox", "1drv.ms": "OneDrive", "onedrive.live.com": "OneDrive", "sharepoint.com": "OneDrive",
    "mediafire.com": "MediaFire", "pixeldrain.com": "Pixeldrain", "box.com": "Box", "wetransfer.com": "WeTransfer",
    "we.tl": "WeTransfer", "pcloud.com": "pCloud", "pcloud.link": "pCloud", "photos.google.com": "Google Fotos",
    "photos.app.goo.gl": "Google Fotos", "t.me": "Telegram", "telegram.me": "Telegram",
    "mega.nz": "MEGA", "mega.io": "MEGA", "gofile.io": "Gofile", "terabox.com": "TeraBox", "1024terabox.com": "TeraBox",
}
DOMINIOS_ALMACENAMIENTO = tuple(SITIOS_ALMACENAMIENTO)
TIPOS_ARCHIVO = ("application/octet-stream", "binary/octet-stream", "application/binary", "application/force-download",
                 "application/x-download", "application/download")  # (así llegan muchos archivos de nubes y apps)
CK_RESOLVER = "https://ckdatabasews.icloud.com/database/1/{}/production/public/records/resolve"  # iCloud (CloudKit)
CABECERAS_ICLOUD = {"Content-Type": "text/plain", "Origin": "https://www.icloud.com", "Referer": "https://www.icloud.com/"}
BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
DOMINIOS_PROPIOS = (DOMINIOS_BLOQUEADOS + DOMINIOS_TWITTER + DOMINIOS_INSTAGRAM + DOMINIOS_TIKTOK
                    + DOMINIOS_BLUESKY + DOMINIOS_PIXIV + DOMINIOS_DISCORD
                    + DOMINIOS_ALMACENAMIENTO)  # páginas con su propio manejo

EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp")
EXT_VIDEO = (".mp4", ".webm", ".mov", ".m4v")
EXT_IMAGEN_OTRAS = (".heic", ".heif", ".tif", ".tiff", ".jfif", ".jxl")  # fotos de iPhone y otras: se pasan a PNG/JPG
EXT_VIDEO_OTRAS = (".mkv", ".avi", ".3gp", ".mpg", ".mpeg", ".wmv", ".flv", ".ts", ".m2ts", ".mts")  # se pasan a .mp4
EXTENSIONES = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp",
               "image/avif": "avif", "image/bmp": "bmp", "video/mp4": "mp4", "video/webm": "webm",
               "video/quicktime": "mov"}

NOMBRES_SITIO = {
    "x.com": "X", "twitter.com": "X", "twimg.com": "X", "instagram.com": "Instagram", "bsky.app": "Bluesky",
    "pixiv.net": "pixiv", "tumblr.com": "Tumblr", "deviantart.com": "DeviantArt",
    "artstation.com": "ArtStation", "reddit.com": "Reddit", "furaffinity.net": "Fur Affinity",
    "tiktok.com": "TikTok", "threads.net": "Threads", "threads.com": "Threads",
    "youtube.com": "YouTube", "youtu.be": "YouTube", "e621.net": "e621", "imgur.com": "Imgur",
}
COLORES_SITIO = {"X": 0x0F1419, "Instagram": 0xE1306C, "Bluesky": 0x1185FE, "pixiv": 0x0096FA}

PERMISOS_BOT = 536996864  # Ver canal, Enviar, Gestionar mensajes, Insertar enlaces, Adjuntar, Historial, Webhooks

log = logging.getLogger("solo-arte")


# ================================================================ 2. Utilidades
@dataclass
class Medio:
    """Algo que hay que bajar de una publicación."""
    url: str
    tipo: str  # "imagen", "gif", "video" o "archivo" (no se sabe aún); al bajarlo se revisa el formato real
    duracion: float | None = None
    variantes: list[tuple[int, str]] = field(default_factory=list)  # (bitrate, url): otras calidades o links
    hls: bool = False  # video por partes (.m3u8)
    ytdlp: bool = False  # se baja con yt-dlp desde la página
    pagina: str | None = None  # si el link directo falla, yt-dlp lo intenta desde esta página


@dataclass
class Fuente:
    """La publicación original y su autor (OP)."""
    url: str
    sitio: str
    nombre: str | None = None
    usuario: str | None = None
    avatar: str | None = None
    motivo: str = ""  # si no se pudo sacar nada, por qué (se le explica a la persona en el aviso)


@dataclass
class Publicacion:
    archivos: list[tuple[bytes, str]]  # (contenido, nombre_de_archivo)
    fuente: Fuente | None = None
    motivo: str = ""


RE_URL = re.compile(r"https?://[^\s<>|\[\]]+", re.IGNORECASE)
RE_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
RE_ATRIB = re.compile(r'([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')
RE_ATRIB_M3U8 = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


def id_de_aplicacion(token: str) -> str | None:
    """La primera parte del token es el ID del bot en base64. Si no lo es, el token está mal copiado."""
    try:
        parte = token.split(".")[0]
        texto = base64.b64decode(parte + "=" * (-len(parte) % 4), validate=True).decode("ascii")
        return texto if texto.isdigit() else None
    except Exception:
        return None


def link_portal(app_id: str | None) -> str:
    return f"https://discord.com/developers/applications/{app_id}/bot" if app_id else "https://discord.com/developers/applications"


def host_de(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for prefijo in ("www.", "m.", "mobile.", "d.", "g."):
        host = host.removeprefix(prefijo)
    return host


def es_de(host: str, dominios) -> bool:
    return any(host == d or host.endswith("." + d) for d in dominios)


def es_http(url) -> bool:
    return isinstance(url, str) and url.startswith(("http://", "https://")) and len(url) <= 2000


def nombre_sitio(host: str, site_name: str | None = None) -> str:
    for dominio, nombre in NOMBRES_SITIO.items():
        if es_de(host, (dominio,)):
            return nombre
    return (site_name or host).strip()[:40]


def favicon(host: str) -> str:
    return f"https://www.google.com/s2/favicons?domain={quote(host)}&sz=64"


def parece_avatar(url: str) -> bool:
    """Fotos de perfil y logos de la página: nunca se publican como si fueran el arte."""
    return bool(re.search(r"avatar|profile_images|profile[-_]?pic|favicon|/pfp", url, re.IGNORECASE))


def tipo_de_archivo(nombre: str) -> str:
    n = nombre.lower()
    return "gif" if n.endswith(".gif") else "video" if n.endswith(EXT_VIDEO) else "imagen"


def nombre_archivo(n: int, ext: str) -> str:
    return f"{'gif' if ext == 'gif' else 'video' if ext == 'mp4' else 'imagen'}_{n}.{ext}"


def extraer_urls(texto: str) -> list[str]:
    urls = []
    for u in RE_URL.findall(texto or ""):
        u = u.rstrip(").,!?;:'\"*_~")
        if u not in urls:
            urls.append(u)
    return urls[:MAX_LINKS_POR_MENSAJE]


def medio_directo(url: str) -> list[Medio]:
    """Links directos a un archivo (por su extensión)."""
    r = urlparse(url).path.lower()
    if r.endswith(".gifv"):  # Imgur: el "gifv" es un video que se convierte a .gif
        return [Medio(url.split("?")[0][: -len(".gifv")] + ".mp4", "gif")]
    if r.endswith(EXT_VIDEO + EXT_VIDEO_OTRAS):
        return [Medio(url, "video")]
    if r.endswith(".gif"):
        return [Medio(url, "gif")]
    if r.endswith(EXT_IMAGEN + EXT_IMAGEN_OTRAS):
        return [Medio(url, "imagen")]
    if r.endswith(".m3u8"):
        return [Medio(url, "video", hls=True)]
    return []


def tipo_por_nombre(nombre: str | None, tipo: str = "") -> str:
    """ "imagen", "gif" o "video" según el nombre o el tipo de un archivo; "archivo" si no se sabe (se ve al bajarlo)."""
    n, tipo = (nombre or "").lower().split("?")[0], (tipo or "").lower()
    if n.endswith(".gif") or tipo == "image/gif":
        return "gif"
    if n.endswith(EXT_VIDEO + EXT_VIDEO_OTRAS) or tipo.startswith("video/"):
        return "video"
    if n.endswith(EXT_IMAGEN + EXT_IMAGEN_OTRAS) or tipo.startswith("image/"):
        return "imagen"
    return "archivo"


def medio_de_archivo(url: str, nombre: str | None = None, tipo: str = "") -> Medio:
    return Medio(url, tipo_por_nombre(nombre or urlparse(url).path, tipo))


def nombre_de_disposicion(cabecera: str) -> str | None:
    """El nombre del archivo que manda el servidor (Content-Disposition: attachment; filename=...)."""
    if m := re.search(r"filename\*\s*=\s*[^']*'[^']*'([^;]+)", cabecera or "", re.IGNORECASE):
        return unquote(m.group(1).strip().strip('"'))
    if m := re.search(r'filename\s*=\s*"?([^";]+)', cabecera or "", re.IGNORECASE):
        return m.group(1).strip()
    return None


def texto_base64(valor) -> str | None:
    """Algunos nombres de iCloud vienen en base64."""
    if isinstance(valor, dict):
        valor = valor.get("value")
    if not isinstance(valor, str) or not valor:
        return None
    try:
        texto = base64.b64decode(valor + "=" * (-len(valor) % 4), validate=True).decode("utf-8")
        return texto if texto.isprintable() else None
    except Exception:
        return None


def con_parametro(url: str, clave: str, valor: str) -> str:
    p = urlparse(url)
    q = {k: v for k, v in parse_qs(p.query, keep_blank_values=True).items() if k != clave}
    q[clave] = [valor]
    return p._replace(query=urlencode(q, doseq=True)).geturl()


def es_video_de_youtube(url: str) -> bool:
    """Un video o Short (no un canal ni una lista: de esos no hay un arte que sacar)."""
    p = urlparse(url)
    if host_de(url) == "youtu.be":
        return len(p.path.strip("/")) >= 6
    return bool(re.match(r"/(shorts|live|embed|v)/[\w-]{6,}", p.path) or (p.path == "/watch" and "v=" in p.query))


def meta_tags(html: str) -> list[tuple[str, str]]:
    """Las etiquetas <meta> de una página: [(property o name, content), ...]."""
    resultado = []
    for tag in RE_META.findall(html or ""):
        atribs = {}
        for nombre, _, v1, v2 in RE_ATRIB.findall(tag):
            atribs[nombre.lower()] = unescape(v1 or v2 or "")
        clave = (atribs.get("property") or atribs.get("name") or "").lower()
        if clave and atribs.get("content"):
            resultado.append((clave, atribs["content"].strip()))
    return resultado


def primer_meta(tags, *claves) -> str | None:
    for clave in claves:
        for k, v in tags:
            if k == clave and v:
                return v
    return None


def urls_meta(tags, base: str, *claves) -> list[str]:
    """Las URLs de la primera clave que tenga alguna (p. ej. todas las og:image)."""
    for clave in claves:
        urls = list(dict.fromkeys(u for k, v in tags if k == clave and (u := urljoin(base, v)).startswith("http")))
        if urls:
            return urls
    return []


def atributos_m3u8(linea: str) -> dict:
    return {k: v.strip('"') for k, v in RE_ATRIB_M3U8.findall(linea.split(":", 1)[-1])}


def tipo_por_bytes(cabecera: bytes) -> str | None:
    """El formato real de un archivo según sus primeros bytes (la página puede decir otra cosa)."""
    if cabecera.startswith(b"GIF8"):
        return "image/gif"
    if cabecera.startswith(b"\x89PNG"):
        return "image/png"
    if cabecera.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WEBP":
        return "image/webp"
    if cabecera.startswith(b"BM") and len(cabecera) > 14 and cabecera[6:10] == b"\0\0\0\0":
        return "image/bmp"
    if cabecera[4:8] == b"ftyp":
        if cabecera[8:12] in (b"avif", b"avis"):
            return "image/avif"
        if cabecera[8:12] in (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"):
            return "image/heic"  # fotos de iPhone
        return "video/quicktime" if cabecera[8:12] == b"qt  " else "video/mp4"
    if cabecera.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    if len(cabecera) > 188 and cabecera[0] == 0x47 and cabecera[188] == 0x47:
        return "video/mp2t"
    return None


def agrupar(archivos: list[tuple[bytes, str]], limite: int) -> list[list[tuple[bytes, str]]]:
    """Reparte los archivos en mensajes de máximo 10 archivos que no pasen el límite de tamaño."""
    grupos, actual, peso = [], [], 0
    for a in archivos:
        if actual and (len(actual) >= MAX_ARCHIVOS_POR_ENVIO or peso + len(a[0]) > limite):
            grupos.append(actual)
            actual, peso = [], 0
        actual.append(a)
        peso += len(a[0])
    if actual:
        grupos.append(actual)
    return grupos


def embed_fuente(f: Fuente) -> discord.Embed:
    """El recuadro del autor original: su foto y su nombre; al hacer clic se abre la publicación."""
    if f.nombre and f.usuario and f.nombre.lstrip("@").lower() != f.usuario.lower():
        quien = f"{f.nombre} (@{f.usuario})"
    elif f.usuario:
        quien = f"@{f.usuario}"
    else:
        quien = f.nombre or ""
    texto = f"{quien} · {f.sitio}" if quien else f.sitio
    embed = discord.Embed(color=COLORES_SITIO.get(f.sitio, 0x5865F2))
    embed.set_author(name=texto[:256] or "Publicación original", url=f.url if es_http(f.url) else None,
                     icon_url=f.avatar if es_http(f.avatar) else favicon(host_de(f.url or "")))
    return embed


def describir(archivos: list[tuple[bytes, str]]) -> str:
    cuenta = {"imagen(es)": 0, "GIF(s)": 0, "video(s)": 0}
    for _, nombre in archivos:
        tipo = tipo_de_archivo(nombre)
        cuenta["GIF(s)" if tipo == "gif" else "video(s)" if tipo == "video" else "imagen(es)"] += 1
    return ", ".join(f"{n} {t}" for t, n in cuenta.items() if n) or "nada"


def nombre_para_webhook(nombre: str) -> str:
    """Discord no deja que un webhook se llame "discord", "clyde", "everyone" ni "here"."""
    nombre = re.sub(r"(?i)discord|clyde", "•", nombre or "").strip()[:80]
    return nombre if nombre and nombre.lower() not in ("everyone", "here") else "Artista"


# ================================================================ 3. ffmpeg y yt-dlp
async def ejecutar_ffmpeg(*args, timeout: float = 600) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-hide_banner", *map(str, args),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return -1, "tiempo agotado"
    return proc.returncode, err.decode("utf-8", "ignore")


async def info_media(ruta: Path) -> dict:
    """Duración, ancho y códecs de un video (o de un GIF / WebP animado)."""
    _, salida = await ejecutar_ffmpeg("-i", ruta, timeout=60)
    info = {"duracion": None, "ancho": None, "vcodec": None, "acodec": None, "pixeles": None}
    if m := re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", salida):
        info["duracion"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    if m := re.search(r"Stream #.*?Video: (\w+)", salida):
        info["vcodec"] = m.group(1)
    if m := re.search(r"Stream #.*?Video: .*?, (yuvj?\d{3}p\w*|[a-z]+\d*[a-z]*)[,(]", salida):
        info["pixeles"] = m.group(1)
    if m := re.search(r"Stream #.*?Audio: (\w+)", salida):
        info["acodec"] = m.group(1)
    if m := re.search(r"Video:.*?[ ,](\d{2,5})x(\d{2,5})[ ,\[]", salida):
        info["ancho"] = int(m.group(1))
    return info


def alto_para(kbps: float) -> int:
    """La altura de video que vale la pena para esa cantidad de kbps."""
    return 1080 if kbps > 4500 else 720 if kbps > 1800 else 480 if kbps > 700 else 360


async def video_a_gif(entrada: Path, limite: int, carpeta: Path) -> bytes | None:
    """Convierte un video (los "GIF" de X o Bluesky en realidad son videos) en un .gif real que quepa en
    Discord. Va en dos pasadas (primero la paleta de colores) para no gastar mucha memoria."""
    ancho = (await info_media(entrada))["ancho"]
    paleta, salida = carpeta / "paleta.png", carpeta / "salida.gif"
    for max_ancho, fps in ((640, 24), (480, 18), (360, 15), (280, 12), (220, 10)):
        base = f"fps={fps},scale={min(max_ancho, ancho or max_ancho)}:-1:flags=lanczos"
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", entrada, "-vf",
                                          f"{base},palettegen=stats_mode=diff", "-frames:v", "1", "-update", "1", paleta)
        if codigo != 0:
            return None
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", entrada, "-i", paleta, "-lavfi",
                                          f"{base}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
                                          "-loop", "0", salida)
        if codigo == 0 and salida.exists() and 0 < salida.stat().st_size <= limite:
            return salida.read_bytes()
    return None


async def es_mp4_compatible(ruta: Path, tipo: str) -> bool:
    """MP4 con video H.264 y audio AAC: se ve en Discord y se guarda como video en cualquier dispositivo."""
    if tipo != "video/mp4":
        return False
    info = await info_media(ruta)
    return (info["vcodec"] == "h264" and info["acodec"] in (None, "aac")
            and info["pixeles"] in ("yuv420p", "yuvj420p"))


async def convertir_video(entrada: Path, limite: int, duracion: float | None, carpeta: Path) -> bytes | None:
    """Pasa cualquier video a MP4 (H.264 + AAC) y lo comprime si hace falta para que quepa en Discord."""
    duracion = duracion or (await info_media(entrada))["duracion"]
    salida = carpeta / "salida.mp4"
    for factor in ((0.92, 0.75, 0.6) if duracion else (None,)):
        if factor:
            total_kbps = limite * 8 / 1000 / duracion * factor
            audio_kbps = 128 if total_kbps > 2000 else 96 if total_kbps > 600 else 64
            video_kbps = int(min(total_kbps - audio_kbps, 8000))
            if video_kbps < 200:
                log.info("El video dura demasiado (%.0f s) para caber en %d MB con buena calidad; se omite.",
                         duracion, limite // 1048576)
                return None
        else:
            audio_kbps, video_kbps = 128, 3000
        codigo, _ = await ejecutar_ffmpeg(
            "-y", "-loglevel", "error", "-i", entrada, "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", f"scale=-2:'2*trunc(min({alto_para(video_kbps)},ih)/2)'",  # alto par (H.264 lo exige)
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-maxrate", f"{video_kbps}k", "-bufsize", f"{video_kbps * 2}k", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ac", "2", "-movflags", "+faststart", salida,
        )
        if codigo == 0 and salida.exists() and 0 < salida.stat().st_size <= limite:
            return salida.read_bytes()
    return None


async def imagen_a_png(entrada: Path, limite: int, carpeta: Path) -> tuple[bytes, str] | None:
    """Cualquier imagen → PNG; si pesa demasiado, JPG de alta calidad; si aún no cabe, JPG más chico."""
    for nombre, extra in (("salida.png", ()), ("salida.jpg", ("-q:v", "2")),
                          ("salida.jpg", ("-q:v", "4", "-vf", "scale='min(4096,iw)':-2"))):
        salida = carpeta / nombre
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", entrada, "-frames:v", "1", *extra, salida)
        if codigo == 0 and salida.exists() and 0 < salida.stat().st_size <= limite:
            return salida.read_bytes(), nombre.split(".")[1]
    return None


def es_webp_animado(ruta: Path) -> bool:
    with open(ruta, "rb") as f:
        return b"ANIM" in f.read(65536)


class _SilencioYtdlp:  # los errores de yt-dlp se manejan aquí; no hace falta mostrarlos en la ventana
    def debug(self, msg): pass
    info = warning = debug

    def error(self, msg):
        log.debug("yt-dlp: %s", msg)


OPCIONES_YTDLP = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
                  "playlist_items": "1", "socket_timeout": 30, "logger": _SilencioYtdlp()}
if DENO:
    OPCIONES_YTDLP["js_runtimes"] = {"deno": {"path": DENO}}
# Páginas que el bot maneja por su cuenta (yt-dlp solo como último recurso)
_EXTRACTORES_PROPIOS = {"Generic", "Twitter", "TwitterBroadcast", "TwitterCard", "TwitterShortener",
                        "Instagram", "InstagramIOS", "InstagramStory", "InstagramUser", "TikTok", "TikTokVM",
                        "Bluesky", "Pixiv"}
_extractores = None


def _ytdlp_dedicado(url: str) -> bool:
    """¿yt-dlp conoce esta página en particular (YouTube, Vimeo, Twitch, Reddit...)?"""
    global _extractores
    if _extractores is None:
        _extractores = [ie for ie in gen_extractor_classes() if ie.ie_key() not in _EXTRACTORES_PROPIOS]
    return any(ie.suitable(url) and ie.working() for ie in _extractores)


def texto_error(e: Exception) -> str:
    """El error de yt-dlp sin colores ni "ERROR:" (para que la ventana no se vea alarmante)."""
    texto = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
    texto = re.split(r";?\s*please report this issue", texto, flags=re.I)[0]
    return re.sub(r"^\s*ERROR:\s*", "", texto).strip()[:200]


def _x_estado(tweet_id: str) -> dict:
    """Lee un tweet con la cuenta de X configurada (para los tweets +18)."""
    with tempfile.TemporaryDirectory(prefix="solo-arte-x-") as carpeta:
        cookies = Path(carpeta) / "cookies.txt"
        ct0 = secrets.token_hex(16)  # token anti-CSRF: X solo pide que coincida con el de la cabecera
        cookies.write_text("# Netscape HTTP Cookie File\n" + "".join(
            f".x.com\tTRUE\t/\tTRUE\t2147483647\t{k}\t{v}\n" for k, v in (("auth_token", X_AUTH_TOKEN), ("ct0", ct0))))
        with yt_dlp.YoutubeDL({**OPCIONES_YTDLP, "cookiefile": str(cookies)}) as ydl:
            return ydl.get_info_extractor("Twitter")._extract_status(tweet_id)


def _ytdlp_info(url: str) -> dict | None:
    with yt_dlp.YoutubeDL({**OPCIONES_YTDLP, "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info and info.get("_type") in ("playlist", "multi_video"):  # publicación con varios videos: el primero
        info = next(iter(info.get("entries") or []), None)
    return info


def _ytdlp_bajar(url: str, carpeta: Path, alto: int = 1080) -> Path | None:
    h = f"[height<={alto}]"
    opciones = {
        **OPCIONES_YTDLP,
        "outtmpl": str(carpeta / "ytdlp.%(ext)s"),
        # Preferir H.264 + AAC (lo más compatible), con una calidad que quepa en Discord
        "format": f"bv*[vcodec^=avc1]{h}+ba[acodec^=mp4a]/b[vcodec^=avc1]{h}/bv*{h}+ba/b{h}/wv*+ba/w",
        "merge_output_format": "mp4",
        "max_filesize": MAX_DESCARGA,
    }
    if FFMPEG:
        opciones["ffmpeg_location"] = FFMPEG
    with yt_dlp.YoutubeDL(opciones) as ydl:
        ydl.extract_info(url, download=True)
    hechos = [p for p in carpeta.glob("ytdlp.*") if not p.name.endswith((".part", ".ytdl", ".temp"))]
    return max(hechos, key=lambda p: p.stat().st_size) if hechos else None


def cargar_estado() -> dict:
    try:
        datos = json.loads(ARCHIVO_ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = {}
    if not isinstance(datos, dict):
        datos = {}
    if "revisado" not in datos:  # formato antiguo: {canal: último mensaje revisado}
        datos = {"revisado": {k: v for k, v in datos.items() if str(k).isdigit()}}
    return {"revisado": datos.get("revisado") or {}, "reparado": datos.get("reparado") or {}}


def guardar_estado(estado: dict):
    try:  # primero a un archivo temporal: si la PC se apaga a mitad, el estado anterior no se pierde
        temporal = ARCHIVO_ESTADO.with_suffix(".tmp")
        temporal.write_text(json.dumps(estado, indent=1), encoding="utf-8")
        os.replace(temporal, ARCHIVO_ESTADO)
    except OSError:
        log.warning("No pude guardar %s", ARCHIVO_ESTADO.name)


# ================================================================ 4. El bot
intents = discord.Intents.default()
intents.message_content = True  # hay que activarlo también en el Developer Portal


class SoloArte(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.http_session: aiohttp.ClientSession | None = None
        self.webhooks: dict[int, discord.Webhook] = {}
        self.estado = cargar_estado()
        self.procesados: dict[int, None] = {}  # mensajes ya revisados (los últimos 5000)
        self.fallos: dict[int, int] = {}  # mensaje → intentos fallidos de publicar
        self.enviados: dict[int, int] = {}  # mensaje → envíos ya hechos (para no repetirlos al reintentar)
        self.ultimo_aviso: dict[int, float] = {}
        self.sin_permiso_avisado: set[int] = set()
        self.limpiando: set[int] = set()
        self.canales_ok: set[int] = set()
        self.primera_conexion = True
        self.tareas: set[asyncio.Task] = set()
        self.ocupado = 0  # mensajes que se están revisando ahora mismo
        self.cerrando = False
        self.sin_conexion_desde: float | None = None
        self.codigo_salida = 0
        self.turno_ffmpeg = asyncio.Semaphore(1)  # una conversión a la vez para no saturar la PC

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), trust_env=True)
        if SEGUNDO_PLANO:
            self.en_segundo_plano(self.esperar_cierre())

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    def en_segundo_plano(self, corrutina):
        tarea = asyncio.create_task(corrutina)
        self.tareas.add(tarea)  # guardar la referencia para que Python no la cancele a mitad
        tarea.add_done_callback(self.tareas.discard)

    async def esperar_cierre(self):
        """Solo en segundo plano: cuando segundo_plano.py pide cerrar el bot (para reiniciarlo, actualizarlo o
        apagarlo), se cierra en cuanto termina lo que está publicando, para no dejar nada a medias. Lo que
        llegue mientras tanto se arregla al volver. También se cierra si segundo_plano.py ya no está.
        Y si estuvo sin conexión más de 3 minutos, en cuanto vuelve el internet se cierra para que
        segundo_plano.py lo reconecte al instante (discord.py, después de un corte largo, puede tardar
        hasta 17 minutos entre reintentos)."""
        comprobado = 0.0
        while not ARCHIVO_CERRAR.exists() and segundo_plano_abierto():
            await asyncio.sleep(2)
            ahora = time.monotonic()
            if self.sin_conexion_desde and ahora - self.sin_conexion_desde > 180 and ahora - comprobado > 30:
                comprobado = ahora
                if await self.hay_internet():
                    log.info("Volvió el internet: reconectando el bot ya mismo.")
                    self.codigo_salida = SALIDA_RECONECTAR
                    break
        self.cerrando = True
        log.info("Cerrando el bot%s...", " (termino primero lo que estoy publicando)" if self.ocupado else "")
        while self.ocupado:
            await asyncio.sleep(1)
        await self.close()

    def marcar(self, mensaje_id: int):
        self.procesados[mensaje_id] = None
        if len(self.procesados) > 5000:
            del self.procesados[next(iter(self.procesados))]

    # ------------------------------------------------------------ Arranque y repaso de canales
    async def on_ready(self):
        self.sin_conexion_desde = None
        log.info("Conectado como %s — Bot Solo Arte versión %s", self.user, VERSION)
        primera, self.primera_conexion = self.primera_conexion, False
        if primera:
            log.info("Herramientas: ffmpeg %s · yt-dlp %s · deno %s · cuenta de X para tweets +18: %s",
                     "✓" if FFMPEG else "✗ FALTA", yt_dlp.version.__version__ if yt_dlp else "✗ FALTA",
                     "✓" if DENO else "✗ FALTA", "✓" if X_AUTH_TOKEN else "no (opcional)")
            if not FFMPEG:
                log.warning("No encontré ffmpeg: los GIFs de X y los videos grandes no se podrán convertir.")
            if not yt_dlp:
                log.warning("No encontré yt-dlp: los videos de YouTube, Reddit y otras páginas no se podrán bajar.")
            self.en_segundo_plano(self.borrar_comandos_viejos())
            self.en_segundo_plano(self.revision_periodica())
        self.canales_ok.clear()
        self.revisar_acceso(avisar_problemas=True)
        if primera:
            print("\n  Escribe algo en un canal de arte para probar: cada mensaje que revise el bot aparecerá aquí abajo.\n")
            if os.name == "nt" and not SEGUNDO_PLANO:
                print("*** NUEVO: el bot puede funcionar solo, sin esta ventana y al prender la PC. Para activarlo,\n"
                      "*** cierra esta ventana y abre actualizar.bat (una sola vez).\n")
        if LIMPIAR_HISTORIAL:
            self.en_segundo_plano(self.limpiar_historial())

    async def on_disconnect(self):
        if self.sin_conexion_desde is None:  # (discord.py avisa en cada reintento: se dice una sola vez)
            self.sin_conexion_desde = time.monotonic()
            log.warning("Se perdió la conexión con Discord. El bot se reconecta solo; lo que se publique "
                        "mientras tanto se arregla al volver.")

    async def on_resumed(self):
        self.sin_conexion_desde = None
        log.info("Conexión recuperada.")

    async def hay_internet(self) -> bool:
        try:
            async with self.http_session.get(URL_DISCORD, timeout=aiohttp.ClientTimeout(total=10)) as r:
                return r.status < 500
        except Exception:
            return False

    async def borrar_comandos_viejos(self):
        """Quita el comando /solo-arte de una versión anterior: este bot no tiene comandos."""
        for guild in [None, *self.guilds]:
            try:
                if await self.tree.fetch_commands(guild=guild):
                    self.tree.clear_commands(guild=guild)
                    await self.tree.sync(guild=guild)
                    log.info("Quité el comando /solo-arte%s (ya no hace falta).", f" de '{guild.name}'" if guild else "")
            except discord.HTTPException:
                pass

    async def buscar_actualizacion(self):
        """Avisa en la ventana si hay una versión más nueva del bot en GitHub."""
        res = await self.get_texto(URL_VERSION, UA_NAVEGADOR)
        m = re.search(r'^VERSION = "([^"]+)"', res[0], re.M) if res else None
        if m and m.group(1) != VERSION:
            print(f"\n*** Hay una versión nueva del bot ({m.group(1)}). Cierra esta ventana y vuelve a abrir "
                  "iniciar.bat (se actualiza solo).\n")

    def permisos_faltantes(self, canal: discord.TextChannel) -> list[str]:
        p = canal.permissions_for(canal.guild.me)
        return [nombre for nombre, ok in (
            ("Ver canal", p.view_channel), ("Enviar mensajes", p.send_messages),
            ("Adjuntar archivos", p.attach_files), ("Insertar enlaces", p.embed_links),
            ("Gestionar mensajes", p.manage_messages), ("Gestionar webhooks", p.manage_webhooks),
            ("Leer el historial de mensajes", p.read_message_history),
        ) if not ok]

    def revisar_acceso(self, avisar_problemas: bool) -> list[discord.TextChannel]:
        """Los canales en los que el bot ya puede trabajar. Avisa de los que todavía no."""
        listos = []
        for cid in sorted(CANALES_ARTE):
            canal = self.get_channel(cid)
            faltan = self.permisos_faltantes(canal) if isinstance(canal, discord.TextChannel) else ["Ver canal"]
            nombre = f"#{canal.name}" if canal else f"el canal {cid}"
            if not faltan:
                listos.append(canal)
                if cid not in self.canales_ok:
                    self.canales_ok.add(cid)
                    log.info("Vigilando %s (%s) — todo listo.", nombre, canal.guild.name)
                continue
            self.canales_ok.discard(cid)
            if not avisar_problemas:
                continue
            if "Ver canal" in faltan:
                print(f"\n*** El bot NO PUEDE VER {nombre}. Seguramente es un canal privado. Para arreglarlo, en Discord:\n"
                      f"***   clic derecho en el canal → Editar canal → Permisos → 'Añadir miembros o roles'\n"
                      f"***   → elige {self.user.name} → Listo. El bot lo notará solo en unos minutos.\n")
            else:
                print(f"\n*** En {nombre} al bot le faltan estos permisos: {', '.join(faltan)}.\n"
                      f"***   Clic derecho en el canal → Editar canal → Permisos → {self.user.name} → actívalos.\n")
        return listos

    async def revision_periodica(self):
        """Cada pocos minutos: nota los canales a los que se le dio acceso, repasa lo que se haya escapado
        (y reintenta lo que falló) y, de vez en cuando, revisa si hay una versión nueva del bot."""
        ultima_busqueda = 0.0
        while not self.is_closed():
            try:  # (en segundo plano, segundo_plano.py ya se encarga de actualizarlo solo)
                if not SEGUNDO_PLANO and (time.monotonic() - ultima_busqueda > HORAS_BUSCAR_VERSION * 3600 or not ultima_busqueda):
                    ultima_busqueda = time.monotonic()
                    await self.buscar_actualizacion()
            except Exception:
                log.debug("No pude buscar actualizaciones", exc_info=True)
            await asyncio.sleep(MINUTOS_REVISION * 60)
            try:
                if LIMPIAR_HISTORIAL:
                    await self.limpiar_historial()
                else:
                    self.revisar_acceso(avisar_problemas=False)
            except Exception:
                log.exception("Error en la revisión periódica")

    async def limpiar_historial(self):
        """Aplica las reglas a los mensajes enviados antes (o mientras el bot estaba apagado)."""
        for canal in self.revisar_acceso(avisar_problemas=False):
            await self.limpiar_canal(canal)

    async def limpiar_canal(self, canal: discord.TextChannel):
        if canal.id in self.limpiando:
            return
        self.limpiando.add(canal.id)
        try:
            try:
                await self.reparar_canal(canal)
            except Exception:
                log.exception("No pude revisar las publicaciones anteriores de #%s", canal.name)
            cid = str(canal.id)
            desde = self.estado["revisado"].get(cid)
            if not desde:
                log.info("Revisando TODO el historial de #%s (primera vez, puede tardar)...", canal.name)
            revisados = arreglados = 0
            pendiente = False  # si un mensaje falló, la próxima revisión vuelve a empezar desde él
            despues = discord.Object(id=int(desde)) if desde else None
            async for m in canal.history(limit=None, after=despues, oldest_first=True):
                if self.cerrando:
                    break
                revisados += 1
                try:
                    resultado = await self.revisar(m, en_vivo=False)
                except Exception:
                    log.exception("Error revisando un mensaje antiguo de %s", m.author)
                    resultado = False
                arreglados += bool(resultado)
                pendiente = pendiente or resultado is None
                if not pendiente:
                    self.estado["revisado"][cid] = str(m.id)
                if revisados % 25 == 0:
                    guardar_estado(self.estado)
            guardar_estado(self.estado)
            if not desde or arreglados:
                log.info("Limpieza de #%s: %d mensaje(s) revisados, %d arreglado(s) ✓", canal.name, revisados, arreglados)
        except discord.HTTPException as e:
            log.warning("No pude leer el historial de #%s: %s", canal.name, e)
        finally:
            self.limpiando.discard(canal.id)

    async def reparar_canal(self, canal: discord.TextChannel):
        """Una vez por cada VERSION_REPARACION: revisa lo que el bot publicó con versiones anteriores y, si
        ahora del mismo link sale algo mejor (p. ej. el video en vez de la foto de perfil, o el .gif en vez
        de un video), lo cambia ahí mismo, sin moverlo de lugar ni perder las reacciones."""
        cid = str(canal.id)
        if self.estado["reparado"].get(cid, 0) >= VERSION_REPARACION:
            return
        try:
            wh = await self.obtener_webhook(canal)
        except discord.HTTPException:
            return
        log.info("Revisando publicaciones anteriores del bot en #%s por si alguna quedó mal...", canal.name)
        limite, arregladas = canal.guild.filesize_limit, 0
        async for m in canal.history(limit=None, oldest_first=True):
            if self.cerrando:
                return  # se termina la próxima vez
            propio = m.webhook_id == wh.id or (m.author.id == self.user.id and not m.webhook_id)
            url = getattr(m.embeds[0].author, "url", None) if m.embeds else None
            if not propio or not m.attachments or not url:
                continue
            try:
                viejos = sorted(tipo_de_archivo(a.filename) for a in m.attachments)
                nube = es_de(host_de(url), DOMINIOS_ALMACENAMIENTO)  # antes salía el ícono de "archivo", no el archivo
                medios, fuente = await self.medios_de_link(url)
                if not medios or (sorted(x.tipo for x in medios) == viejos and not nube):
                    continue  # ya estaba bien (o ahora no sale nada): no se toca
                pub = await self.armar_publicacion(medios, fuente, limite)
                nuevos = sorted(tipo_de_archivo(n) for _, n in pub.archivos)
                if (not pub.archivos or (nuevos == viejos and not nube) or len(nuevos) < len(viejos)
                        or len(agrupar(pub.archivos, limite)) > 1):
                    continue
                if any(a.filename.startswith("SPOILER_") for a in m.attachments):
                    pub.archivos = [(d, n if n.startswith("SPOILER_") else "SPOILER_" + n) for d, n in pub.archivos]
                archivos = [discord.File(io.BytesIO(d), filename=n) for d, n in pub.archivos]
                embed = embed_fuente(pub.fuente) if pub.fuente else m.embeds[0]
                if m.webhook_id:
                    await wh.edit_message(m.id, attachments=archivos, embed=embed)
                else:
                    await m.edit(attachments=archivos, embed=embed)
                arregladas += 1
                log.info("#%s: arreglé una publicación anterior (%s → %s) ✓", canal.name,
                         ", ".join(viejos), describir(pub.archivos))
            except Exception:
                log.exception("No pude revisar una publicación anterior (%s)", url[:80])
        self.estado["reparado"][cid] = VERSION_REPARACION
        guardar_estado(self.estado)
        log.info("Publicaciones anteriores de #%s revisadas: %d arreglada(s) ✓", canal.name, arregladas)

    # ------------------------------------------------------------ Reglas de cada mensaje
    async def on_message(self, message: discord.Message):
        await self.revisar_seguro(message)

    async def on_message_edit(self, antes: discord.Message, despues: discord.Message):
        if antes.content != despues.content:  # Discord también "edita" al agregar vistas previas: eso no cuenta
            await self.revisar_seguro(despues)

    async def revisar_seguro(self, message: discord.Message):
        try:
            await self.revisar(message)
        except Exception:
            log.exception("Error revisando un mensaje de %s", message.author)

    async def revisar(self, message: discord.Message, en_vivo: bool = True) -> bool | None:
        """Aplica las reglas a un mensaje. Devuelve True si lo cambió o lo borró, False si lo dejó como
        estaba y None si algo falló (o el bot se está cerrando) y hay que reintentarlo en la próxima revisión."""
        if self.cerrando:
            return None  # se revisa al volver a abrirse
        self.ocupado += 1
        try:
            return await self.aplicar_reglas(message, en_vivo)
        finally:
            self.ocupado -= 1

    async def aplicar_reglas(self, message: discord.Message, en_vivo: bool) -> bool | None:
        if message.guild is None or message.channel.id not in CANALES_ARTE:
            return False
        if message.pinned or message.id in self.procesados:
            return False  # los fijados (reglas, anuncios) se respetan
        if message.author.id == self.user.id and not message.webhook_id:
            if not en_vivo and not message.attachments:  # un aviso viejo del bot que quedó (si se cerró antes)
                self.marcar(message.id)
                return await self.borrar(message)
            return False
        if message.author.bot or message.webhook_id:
            return False  # lo que publica el bot (con su webhook) y lo de otros bots no se toca
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return False  # mensajes del sistema
        if not message.channel.permissions_for(message.guild.me).manage_messages:
            if message.channel.id not in self.sin_permiso_avisado:  # sin poder borrar, solo se duplicaría todo
                self.sin_permiso_avisado.add(message.channel.id)
                log.warning("No tengo permiso de 'Gestionar mensajes' en #%s: no puedo hacer nada ahí.", message.channel)
            return False

        adjuntos, texto, stickers = list(message.attachments), message.content or "", list(message.stickers)
        reenviado = list(getattr(message, "message_snapshots", None) or [])
        for snap in reenviado:  # mensajes reenviados desde otro canal
            adjuntos += list(getattr(snap, "attachments", None) or [])
            texto += "\n" + (getattr(snap, "content", "") or "")
            stickers += list(getattr(snap, "stickers", None) or [])
        imagenes = [a for a in adjuntos if self.es_imagen_permitida(a)]
        if (imagenes and len(imagenes) == len(adjuntos) and not texto.strip() and not stickers
                and not reenviado and not getattr(message, "poll", None)):
            if en_vivo:
                log.info("#%s · %s: %d imagen(es) — se queda ✓", message.channel.name, message.author.display_name, len(imagenes))
            return False  # ¡perfecto! se queda como está

        self.marcar(message.id)
        quien = f"#{message.channel.name} · {message.author.display_name}"
        limite = message.guild.filesize_limit
        publicaciones: list[Publicacion] = []

        # 1) Imágenes subidas junto con texto (u otras cosas): se vuelven a publicar solas
        if imagenes:
            archivos = [await self.imagen_subida(a, limite) for a in imagenes]
            if None in archivos:  # nunca se borra la imagen de alguien sin haberla vuelto a publicar
                return self.no_se_pudo(message, "volver a subir una imagen")
            publicaciones.append(Publicacion(archivos))

        # 2) Links → las imágenes, GIFs y videos de cada publicación, con su autor original
        links = extraer_urls(texto)
        if links and en_vivo and not reenviado:
            try:  # ocultar la vista previa del link mientras se procesa
                await message.edit(suppress=True)
            except discord.HTTPException:
                pass
        en_spoiler = {u for bloque in re.findall(r"\|\|(.+?)\|\|", texto, flags=re.S) for u in extraer_urls(bloque)}
        motivos = []
        for url in links:
            pub = await self.publicacion_de_link(url, limite)
            log.info("%s: link %s → %s", quien, url[:80], describir(pub.archivos) if pub else "nada")
            if pub and pub.archivos:
                if url in en_spoiler:  # ||link|| → se publica como spoiler
                    pub.archivos = [(d, "SPOILER_" + n) for d, n in pub.archivos]
                publicaciones.append(pub)
            elif pub and pub.motivo:
                motivos.append(pub.motivo)

        # 3) Publicar con el nombre de quien lo compartió y borrar el original
        if publicaciones:
            try:
                await self.publicar_como(message, publicaciones)
            except Exception:
                log.debug("Detalle del error al publicar", exc_info=True)
                return self.no_se_pudo(message, "publicar")
        self.fallos.pop(message.id, None)
        self.enviados.pop(message.id, None)
        if not await self.borrar(message):
            return False
        cuando = "" if en_vivo else f" [mensaje antiguo del {message.created_at:%d/%m/%Y}]"
        if publicaciones:
            log.info("%s: mensaje cambiado por %s ✓%s", quien, describir([a for p in publicaciones for a in p.archivos]), cuando)
        else:
            log.info("%s: mensaje borrado (no tenía imágenes, GIFs ni videos) ✓%s", quien, cuando)
            if en_vivo:
                motivo = f"No pude sacar el contenido de ese link: {motivos[0]}" if motivos else MOTIVO_GENERICO if links else ""
                await self.avisar(message, motivo)
        return True

    def no_se_pudo(self, message: discord.Message, que: str) -> bool | None:
        """Algo falló: el mensaje original se queda. Se reintenta en las próximas revisiones (hasta 3 veces)."""
        intentos = self.fallos[message.id] = self.fallos.get(message.id, 0) + 1
        if intentos < MAX_INTENTOS:
            self.procesados.pop(message.id, None)
            log.warning("No pude %s (intento %d de %d); dejo el mensaje original y lo reintento en unos minutos.",
                        que, intentos, MAX_INTENTOS)
            return None
        self.fallos.pop(message.id, None)
        self.enviados.pop(message.id, None)
        log.warning("No pude %s después de %d intentos; dejo el mensaje original como está.", que, MAX_INTENTOS)
        return False

    def es_imagen_permitida(self, a: discord.Attachment) -> bool:
        """Archivos subidos: solo imágenes. Los GIFs y videos solo se aceptan por link."""
        tipo, nombre = (a.content_type or "").lower(), a.filename.lower()
        if (tipo == "image/gif" or nombre.endswith(".gif")) and not PERMITIR_GIFS_SUBIDOS:
            return False
        return tipo.startswith("image/") if tipo else nombre.endswith(EXT_IMAGEN)

    async def imagen_subida(self, a: discord.Attachment, limite: int) -> tuple[bytes, str] | None:
        """Una imagen subida a Discord, lista para volver a publicarla (como spoiler si lo era)."""
        nombre = ("SPOILER_" if a.is_spoiler() else "") + a.filename.removeprefix("SPOILER_")
        try:
            datos = await a.read()
        except discord.HTTPException:
            return None
        if len(datos) <= limite:
            return datos, nombre
        # Más pesada que el límite del servidor (p. ej. subida con Nitro): se achica
        with tempfile.TemporaryDirectory(prefix="solo-arte-") as tmp:
            ruta = Path(tmp) / "entrada"
            ruta.write_bytes(datos)
            res = await self.imagen_final(ruta, tipo_por_bytes(datos[:512]) or a.content_type or "", limite, Path(tmp))
        return (res[0], f"{nombre.rsplit('.', 1)[0]}.{res[1]}") if res else None

    # ------------------------------------------------------------ Publicar, avisar y borrar
    async def publicar_como(self, message: discord.Message, publicaciones: list[Publicacion]):
        """Publica con el nombre y la foto de quien lo compartió; debajo, el autor original (OP)."""
        autor, limite = message.author, message.guild.filesize_limit
        envios = [(grupo, pub.fuente) for pub in publicaciones for grupo in agrupar(pub.archivos, limite)]
        for i, (grupo, fuente) in enumerate(envios):
            if i < self.enviados.get(message.id, 0):
                continue  # ya se publicó en un intento anterior
            await self.enviar(message.channel, grupo, embed_fuente(fuente) if fuente else None,
                              nombre_para_webhook(autor.display_name), autor.display_avatar.url)
            self.enviados[message.id] = i + 1

    async def obtener_webhook(self, canal: discord.TextChannel) -> discord.Webhook:
        if canal.id in self.webhooks:
            return self.webhooks[canal.id]
        wh = next((w for w in await canal.webhooks()
                   if w.name == NOMBRE_WEBHOOK and w.token and w.user and w.user.id == self.user.id), None)
        if wh is None:
            wh = await canal.create_webhook(name=NOMBRE_WEBHOOK, reason="Publicar el arte del canal")
        self.webhooks[canal.id] = wh
        return wh

    async def enviar(self, canal, grupo, embed, nombre, avatar):
        extra = {"embed": embed} if embed else {}

        def archivos():
            return [discord.File(io.BytesIO(datos), filename=n) for datos, n in grupo]

        try:
            for intento in range(2):
                wh = await self.obtener_webhook(canal)
                try:
                    return await wh.send(files=archivos(), username=nombre, avatar_url=avatar,
                                         allowed_mentions=discord.AllowedMentions.none(), **extra)
                except discord.NotFound:  # alguien borró el webhook: se crea otro
                    self.webhooks.pop(canal.id, None)
                    if intento:
                        raise
        except discord.Forbidden:  # sin permiso de "Gestionar webhooks": lo publica el propio bot
            await canal.send(files=archivos(), allowed_mentions=discord.AllowedMentions.none(), **extra)

    async def avisar(self, message: discord.Message, motivo: str = ""):
        """Le explica la regla a quien escribió: un aviso en el canal que se borra solo, y un mensaje privado."""
        ahora = time.monotonic()
        if ahora - self.ultimo_aviso.get(message.author.id, 0) < 15:
            return  # no repetir el aviso si manda varios mensajes seguidos
        self.ultimo_aviso[message.author.id] = ahora
        if AVISO_EN_CANAL:
            try:
                await message.channel.send(f"{message.author.mention} {motivo}{TEXTO_REGLA}", delete_after=SEGUNDOS_AVISO,
                                           allowed_mentions=discord.AllowedMentions(users=[message.author]))
            except discord.HTTPException as e:
                log.warning("No pude poner el aviso en el canal: %s", e)
        if AVISAR_POR_MD:
            try:
                await message.author.send(f"Tu mensaje en **#{message.channel.name}** se eliminó. {motivo}{TEXTO_REGLA}")
            except discord.HTTPException:
                log.info("No pude mandarle mensaje privado a %s (tiene los mensajes directos cerrados).",
                         message.author.display_name)

    async def borrar(self, message: discord.Message) -> bool:
        for intento in range(2):
            try:
                await message.delete()
                return True
            except discord.NotFound:
                return True  # ya estaba borrado
            except discord.Forbidden:
                log.warning("No tengo permiso de 'Gestionar mensajes' en #%s", message.channel)
                return False
            except discord.HTTPException as e:
                if intento:
                    log.warning("No pude borrar un mensaje en #%s: %s", message.channel, e)
                    return False
                await asyncio.sleep(2)
        return False

    # ------------------------------------------------------------ Internet
    async def get_texto(self, url: str, ua: str) -> tuple[str, str] | None:
        """El texto de una página y su dirección final (después de redirecciones). Si el link es un
        archivo (imagen, video...), no se baja: el texto queda vacío."""
        try:
            async with self.http_session.get(url, headers={"User-Agent": ua}, allow_redirects=True) as r:
                if r.status != 200:
                    return None
                if (r.content_type.startswith(("image/", "video/", "audio/")) or r.content_type in TIPOS_ARCHIVO
                        or "attachment" in r.headers.get("Content-Disposition", "").lower()):
                    return "", str(r.url)  # (un archivo que se descarga: no es una página)
                datos = bytearray()
                async for trozo in r.content.iter_chunked(65536):
                    datos += trozo
                    if len(datos) > 5 * 1024 * 1024:  # suficiente para cualquier vista previa
                        break
                try:
                    return datos.decode(r.charset or "utf-8", "ignore"), str(r.url)
                except LookupError:
                    return datos.decode("utf-8", "ignore"), str(r.url)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    async def get_json(self, url: str, cabeceras: dict | None = None) -> dict | None:
        try:
            async with self.http_session.get(url, headers={"User-Agent": UA_NAVEGADOR, **(cabeceras or {})}) as r:
                if r.status != 200:
                    return None
                datos = await r.json(content_type=None)
                return datos if isinstance(datos, dict) else None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    async def post_json(self, url: str, datos, cabeceras: dict | None = None) -> tuple[int, dict | None]:
        """POST con JSON. Devuelve (código, respuesta)."""
        try:
            async with self.http_session.post(url, data=json.dumps(datos),
                                              headers={"User-Agent": UA_NAVEGADOR, "Content-Type": "application/json",
                                                       **(cabeceras or {})}) as r:
                try:
                    respuesta = await r.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    respuesta = None
                return r.status, respuesta if isinstance(respuesta, dict) else None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return 0, None

    async def sondear(self, url: str, referer: str | None = None) -> dict | None:
        """Mira qué hay en un link sin bajarlo entero: su dirección final, su tipo y su nombre (si es un
        archivo) o su HTML (si es una página)."""
        cabeceras = {"User-Agent": UA_NAVEGADOR, "Range": "bytes=0-4095", **({"Referer": referer} if referer else {})}
        try:
            async with self.http_session.get(url, headers=cabeceras, allow_redirects=True) as r:
                if r.status not in (200, 206):
                    return None
                tipo, final = r.content_type.lower(), str(r.url)
                nombre = nombre_de_disposicion(r.headers.get("Content-Disposition", ""))
                if not tipo.startswith("text/html"):
                    cabecera = b""
                    async for trozo in r.content.iter_chunked(4096):
                        cabecera += trozo
                        if len(cabecera) >= 512:
                            break
                    return {"final": final, "tipo": tipo_por_bytes(cabecera) or tipo, "nombre": nombre, "html": ""}
                if r.status == 200:
                    datos = bytearray()
                    async for trozo in r.content.iter_chunked(65536):
                        datos += trozo
                        if len(datos) > 5 * 1024 * 1024:
                            break
                    return {"final": final, "tipo": "text/html", "nombre": None,
                            "html": datos.decode("utf-8", "ignore") or " "}
            res = await self.get_texto(url, UA_NAVEGADOR)  # (una página cortada no sirve: se pide entera)
            return {"final": res[1], "tipo": "text/html", "nombre": None, "html": res[0] or " "} if res else None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    async def descargar(self, urls: list[str], destino: Path, maximo: int,
                        referer: str | None = None) -> tuple[Path, str] | None:
        """Baja el primer link que funcione, que sea una imagen o un video y que no pase de `maximo` bytes.
        Devuelve (archivo, tipo real)."""
        cabeceras = {"User-Agent": UA_NAVEGADOR, **({"Referer": referer} if referer else {})}
        espera = aiohttp.ClientTimeout(total=300, sock_read=60)
        for url in urls:
            try:
                async with self.http_session.get(url, headers=cabeceras, timeout=espera) as r:
                    if r.status != 200 or (r.content_length or 0) > maximo:
                        continue
                    tamano, cabecera = 0, b""
                    with open(destino, "wb") as f:
                        async for trozo in r.content.iter_chunked(262144):
                            if len(cabecera) < 512:
                                cabecera += trozo[:512 - len(cabecera)]
                            tamano += len(trozo)
                            if tamano > maximo:
                                break
                            f.write(trozo)
                    tipo = tipo_por_bytes(cabecera) or r.content_type.lower()
                    if tamano <= maximo and tamano >= 512 and tipo.startswith(("image/", "video/")):
                        return destino, tipo  # (una página de error no es una imagen: se prueba el siguiente)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
                continue
        return None

    # ------------------------------------------------------------ Link → archivos listos para Discord
    async def publicacion_de_link(self, url: str, limite: int) -> Publicacion:
        try:
            medios, fuente = await self.medios_de_link(url)
            return await self.armar_publicacion(medios, fuente, limite)
        except Exception:
            log.exception("Error procesando el link %s", url)
            return Publicacion([])

    async def armar_publicacion(self, medios: list[Medio], fuente: Fuente | None, limite: int) -> Publicacion:
        animados = [m for m in medios if m.tipo in ("video", "gif") and not m.ytdlp]
        if len(animados) == 1 and fuente and es_http(fuente.url) and fuente.url != animados[0].url:
            animados[0].pagina = fuente.url  # si el link directo falla, yt-dlp lo intenta desde la publicación
        archivos = []
        for medio in medios:
            try:
                a = await self.preparar(medio, limite, len(archivos) + 1, fuente.url if fuente else None)
            except Exception:
                log.exception("No pude preparar %s", medio.url[:100])
                a = None
            if a:
                archivos.append(a)
        return Publicacion(archivos, fuente if MOSTRAR_AUTOR_ORIGINAL else None, fuente.motivo if fuente else "")

    async def preparar(self, medio: Medio, limite: int, n: int, referer: str | None) -> tuple[bytes, str] | None:
        """Baja un medio y lo deja en su formato real y dentro del límite de Discord:
        imágenes → .jpg/.png, GIFs → .gif de verdad, videos → .mp4 (H.264 + AAC)."""
        with tempfile.TemporaryDirectory(prefix="solo-arte-") as tmp:
            carpeta = Path(tmp)
            if medio.tipo == "imagen":
                res = await self.descargar(self.urls_imagen(medio), carpeta / "entrada", max(limite, MAX_IMAGEN), referer)
            elif medio.tipo == "archivo":  # (de iCloud, Google Drive...: puede ser una foto, un GIF o un video)
                res = await self.descargar(self.urls_imagen(medio), carpeta / "entrada", MAX_DESCARGA, referer)
            else:
                res = await self.obtener_video_local(medio, carpeta, limite, referer)
            if not res:
                return None
            ruta, tipo = res
            if tipo == "image/gif" or (medio.tipo == "gif" and tipo.startswith("video/")):
                datos, ext = await self.gif_final(ruta, tipo, limite, carpeta), "gif"  # un GIF nunca queda como video
            elif tipo.startswith("video/"):  # (algunas páginas ponen un video como "imagen")
                datos, ext = await self.video_final(ruta, tipo, limite, medio.duracion, carpeta), "mp4"
            else:
                datos, ext = await self.imagen_final(ruta, tipo, limite, carpeta) or (None, None)
            return (datos, nombre_archivo(n, ext)) if datos else None

    @staticmethod
    def urls_imagen(medio: Medio) -> list[str]:
        urls = [medio.url] + [u for _, u in medio.variantes if u != medio.url]
        if "pbs.twimg.com/media/" in medio.url:  # X: primero la imagen original, en su máxima calidad
            base = medio.url.split("?")[0]
            formato = parse_qs(urlparse(medio.url).query).get("format", [None])[0]
            antes = f"format={formato}&" if formato else ""
            urls = [f"{base}?{antes}name={t}" for t in ("orig", "4096x4096", "large")] + [medio.url]
        return urls

    async def imagen_final(self, ruta: Path, tipo: str, limite: int, carpeta: Path) -> tuple[bytes, str] | None:
        """JPG y PNG se quedan; WebP/AVIF/BMP y otras → PNG; WebP animado → .gif; si pesa más que el
        límite → JPG. Devuelve (contenido, extensión)."""
        if tipo == "image/gif":
            datos = await self.gif_final(ruta, tipo, limite, carpeta)
            return (datos, "gif") if datos else None
        if tipo not in ("image/jpeg", "image/png") and FFMPEG:
            async with self.turno_ffmpeg:
                if tipo == "image/webp" and es_webp_animado(ruta):
                    datos = await video_a_gif(ruta, limite, carpeta)
                    if datos:
                        return datos, "gif"
                convertido = await imagen_a_png(ruta, limite, carpeta)
            if convertido:
                return convertido
        if tipo in EXTENSIONES and ruta.stat().st_size <= limite:
            return ruta.read_bytes(), EXTENSIONES[tipo]
        if FFMPEG and tipo in ("image/jpeg", "image/png"):  # demasiado pesada: JPG de alta calidad
            async with self.turno_ffmpeg:
                return await imagen_a_png(ruta, limite, carpeta)
        return None

    async def gif_final(self, ruta: Path, tipo: str, limite: int, carpeta: Path) -> bytes | None:
        """Un .gif se queda como .gif (si pesa demasiado, se achica). Un video de GIF se convierte a .gif."""
        if tipo == "image/gif" and ruta.stat().st_size <= limite:
            return ruta.read_bytes()
        if not FFMPEG:
            log.warning("Sin ffmpeg no puedo convertir este GIF; se omite.")
            return None
        log.info("El GIF pesa demasiado; achicándolo..." if tipo == "image/gif" else "Convirtiendo GIF a formato .gif...")
        async with self.turno_ffmpeg:
            return await video_a_gif(ruta, limite, carpeta)

    async def video_final(self, ruta: Path, tipo: str, limite: int, duracion: float | None,
                          carpeta: Path) -> bytes | None:
        """Deja el video como .mp4 compatible con cualquier dispositivo y que quepa en Discord."""
        compatible = await es_mp4_compatible(ruta, tipo) if FFMPEG else tipo == "video/mp4"
        if compatible and ruta.stat().st_size <= limite:
            return ruta.read_bytes()
        if not FFMPEG:
            log.warning("No hay ffmpeg para convertir este video; se omite.")
            return None
        log.info("Convirtiendo video a MP4 compatible (máx. %d MB)...", limite // 1048576)
        async with self.turno_ffmpeg:
            return await convertir_video(ruta, limite, duracion, carpeta)

    async def obtener_video_local(self, medio: Medio, carpeta: Path, limite: int,
                                  referer: str | None) -> tuple[Path, str] | None:
        """Baja un video (o GIF): link directo o por partes (.m3u8); si nada funciona, yt-dlp."""
        if not medio.ytdlp:
            for url in self.elegir_variantes(medio, limite):
                if ".m3u8" in url.lower() or (medio.hls and url == medio.url):
                    res = await self.bajar_hls(url, carpeta, limite, referer) or await self.hls_con_ffmpeg(url, carpeta)
                else:
                    res = await self.descargar([url], carpeta / "entrada", MAX_DESCARGA, referer)
                if res and (res[1].startswith("video/") or res[1] == "image/gif"):
                    return res
        pagina = medio.url if medio.ytdlp else medio.pagina
        if not pagina or not yt_dlp:
            return None
        if not medio.ytdlp:
            log.info("El link directo no funcionó; probando con yt-dlp desde %s", pagina[:80])
        alto = alto_para(limite * 8 / 1000 / medio.duracion) if medio.duracion else 1080  # no más de lo que cabe
        try:
            ruta = await asyncio.wait_for(asyncio.to_thread(_ytdlp_bajar, pagina, carpeta, alto), 900)
        except Exception as e:
            log.info("yt-dlp no pudo bajar %s: %s", pagina[:80], texto_error(e))
            return None
        if not ruta:
            return None
        with open(ruta, "rb") as f:
            return ruta, tipo_por_bytes(f.read(512)) or "video/mp4"

    @staticmethod
    def elegir_variantes(medio: Medio, limite: int) -> list[str]:
        """De las calidades disponibles, primero la mejor que quepa sin comprimir."""
        variantes = sorted({v for v in medio.variantes if v[1]}, reverse=True)
        if not variantes or not medio.duracion:
            return [medio.url] + [u for _, u in variantes if u != medio.url]
        caben = [u for b, u in variantes if b and b * medio.duracion / 8 * 1.1 <= limite]
        return list(dict.fromkeys(caben + [medio.url] + [u for _, u in variantes]))

    async def bajar_hls(self, url: str, carpeta: Path, limite: int, referer: str | None) -> tuple[Path, str] | None:
        """Videos "por partes" (.m3u8, como los de Bluesky): el bot baja las partes y ffmpeg las une."""
        if not FFMPEG:
            return None
        res = await self.get_texto(url, UA_NAVEGADOR)
        if not res or "#EXTM3U" not in res[0]:
            return None
        lista, base = res
        audio = None
        if "#EXT-X-STREAM-INF" in lista:  # lista de calidades: la mejor que quepa
            lineas = [x.strip() for x in lista.splitlines()]
            audios, variantes = {}, []
            for i, linea in enumerate(lineas):
                if linea.startswith("#EXT-X-MEDIA:"):
                    at = atributos_m3u8(linea)
                    if at.get("TYPE") == "AUDIO" and at.get("URI"):
                        grupo = audios.setdefault(at.get("GROUP-ID"), [])
                        grupo.insert(0 if at.get("DEFAULT") == "YES" else len(grupo), urljoin(base, at["URI"]))
                elif linea.startswith("#EXT-X-STREAM-INF:"):
                    at = atributos_m3u8(linea)
                    sig = next((x for x in lineas[i + 1:] if x and not x.startswith("#")), None)
                    if sig:
                        variantes.append((int(at.get("BANDWIDTH") or 0), urljoin(base, sig), at.get("AUDIO")))
            elegida = None
            for bw, var_url, grupo in sorted(variantes, reverse=True):
                r = await self.get_texto(var_url, UA_NAVEGADOR)
                if not r:
                    continue
                elegida = elegida or (r, grupo)  # la mejor, por si ninguna cabe (se comprime después)
                dur = sum(float(x) for x in re.findall(r"#EXTINF:\s*([\d.]+)", r[0]))
                if bw and dur and bw * dur / 8 * 1.05 <= limite:
                    elegida = (r, grupo)
                    break
            if not elegida:
                return None
            (lista, base), grupo = elegida
            audio = (audios.get(grupo) or [None])[0] if grupo else None
        video = await self.bajar_partes(lista, base, carpeta / "video.part", referer)
        if not video:
            return None
        pista_audio = None
        if audio and (r := await self.get_texto(audio, UA_NAVEGADOR)):
            pista_audio = await self.bajar_partes(r[0], r[1], carpeta / "audio.part", referer)
        salida = carpeta / "hls.mp4"
        args = ["-y", "-loglevel", "error", "-i", video]
        if pista_audio:
            args += ["-i", pista_audio, "-map", "0:v:0", "-map", "1:a:0"]
        codigo, _ = await ejecutar_ffmpeg(*args, "-c", "copy", "-movflags", "+faststart", salida)
        if codigo == 0 and salida.exists() and salida.stat().st_size > 0:
            return salida, "video/mp4"
        return video, "video/mp2t"  # no se pudo unir sin convertir: se convierte después

    async def bajar_partes(self, lista: str, base: str, destino: Path, referer: str | None) -> Path | None:
        if re.search(r"#EXT-X-KEY:(?!.*METHOD=NONE)", lista) or "#EXT-X-BYTERANGE" in lista:
            return None  # cifrado o por rangos: que lo intente ffmpeg o yt-dlp
        partes, duracion = [], 0.0
        for linea in (x.strip() for x in lista.splitlines()):
            if linea.startswith("#EXT-X-MAP:"):
                if uri := atributos_m3u8(linea).get("URI"):
                    partes.insert(0, urljoin(base, uri))
            elif linea.startswith("#EXTINF:"):
                m = re.match(r"#EXTINF:\s*([\d.]+)", linea)
                duracion += float(m.group(1)) if m else 0
            elif linea and not linea.startswith("#"):
                partes.append(urljoin(base, linea))
        if not partes or duracion > MAX_SEGUNDOS_VIDEO:
            return None
        cabeceras = {"User-Agent": UA_NAVEGADOR, **({"Referer": referer} if referer else {})}
        espera = aiohttp.ClientTimeout(total=120)

        async def bajar(u: str) -> bytes | None:
            for _ in range(3):
                try:
                    async with self.http_session.get(u, headers=cabeceras, timeout=espera) as r:
                        if r.status == 200:
                            return await r.read()
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    pass
            return None

        total = 0
        with open(destino, "wb") as f:
            for i in range(0, len(partes), 6):
                trozos = await asyncio.gather(*(bajar(u) for u in partes[i:i + 6]))
                if any(t is None for t in trozos):
                    return None
                for t in trozos:
                    f.write(t)
                    total += len(t)
                if total > MAX_DESCARGA:
                    return None
        return destino if total else None

    async def hls_con_ffmpeg(self, url: str, carpeta: Path) -> tuple[Path, str] | None:
        """Plan B para videos por partes: que ffmpeg los baje directamente."""
        if not FFMPEG:
            return None
        ruta = carpeta / "partes.mp4"
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", url, "-t", MAX_SEGUNDOS_VIDEO,
                                          "-c", "copy", ruta, timeout=600)
        return (ruta, "video/mp4") if codigo == 0 and ruta.exists() and ruta.stat().st_size > 0 else None

    # ------------------------------------------------------------ Link → qué hay en la publicación
    async def medios_de_link(self, url: str, redirigido: bool = False) -> tuple[list[Medio], Fuente | None]:
        """Qué imágenes, GIFs y videos tiene la publicación de un link, y quién es su autor."""
        host, ruta = host_de(url), urlparse(url).path
        if es_de(host, DOMINIOS_BLOQUEADOS):
            return [], None
        if es_de(host, DOMINIOS_DISCORD):  # archivos subidos a Discord sí; links a canales o invitaciones no
            return medio_directo(url), None
        if es_de(host, DOMINIOS_TWITTER):
            m = re.search(r"/(?:([^/]+)/)?status(?:es)?/(\d+)", ruta)
            return await self.de_twitter(m.group(2), m.group(1) if m.group(1) not in (None, "web") else "i") if m else ([], None)
        if es_de(host, DOMINIOS_TIKTOK):
            return await self.de_tiktok(url)
        if es_de(host, DOMINIOS_INSTAGRAM):
            if ruta.startswith("/share/") and (res := await self.get_texto(url, UA_NAVEGADOR)):
                ruta = urlparse(res[1]).path  # link corto de "compartir": se sigue la redirección
            m = re.search(r"/(p|reels?|tv)/([A-Za-z0-9_-]+)", ruta)
            return await self.de_instagram(m.group(2), m.group(1)) if m else ([], None)
        if es_de(host, DOMINIOS_BLUESKY):
            return await self.de_bluesky(url)
        if es_de(host, DOMINIOS_PIXIV) and (m := re.search(r"/artworks/(\d+)", ruta)):
            medios, fuente = await self.de_pagina(f"https://www.phixiv.net/artworks/{m.group(1)}", usar_ytdlp=False)
            if medios:  # phixiv da la imagen completa (pixiv solo da una miniatura)
                fuente = fuente or Fuente(url, "pixiv")
                fuente.url, fuente.sitio = f"https://www.pixiv.net/artworks/{m.group(1)}", "pixiv"
                return medios, fuente
        if es_de(host, DOMINIOS_ALMACENAMIENTO):
            return await self.de_almacenamiento(url)
        if medios := medio_directo(url):
            return medios, Fuente(url, nombre_sitio(host))
        if not VISTA_PREVIA_GENERICA:
            return [], None
        if es_de(host, DOMINIOS_YOUTUBE) and not es_video_de_youtube(url):
            return [], None  # un canal o una lista de YouTube: no hay un arte que sacar

        # Otras páginas: si yt-dlp la conoce (YouTube, Vimeo, Twitch, Reddit, Tumblr...), primero yt-dlp
        dedicado = False
        if yt_dlp:
            try:
                dedicado = await asyncio.to_thread(_ytdlp_dedicado, url)
            except Exception:
                dedicado = False
            if dedicado:
                medios, fuente = await self.de_ytdlp(url)
                if medios or (fuente and fuente.motivo):
                    return medios, fuente
        res = await self.get_texto(url, UA_DISCORD)
        if not res:
            return await self.de_ytdlp(url) if not dedicado else ([], None)
        if not redirigido:  # links cortos (t.co, bit.ly...) o de "compartir": se sigue la redirección
            final = res[1]
            if host_de(final) != host and (es_de(host_de(final), DOMINIOS_PROPIOS) or medio_directo(final)):
                return await self.medios_de_link(final, redirigido=True)
        if not res[0]:  # el link es directamente un archivo (sin extensión en la dirección)
            return [Medio(res[1], "archivo")], Fuente(res[1], nombre_sitio(host_de(res[1])))  # se revisa al bajarlo
        return await self.de_pagina(url, res, usar_ytdlp=not dedicado)

    async def de_ytdlp(self, url: str, sitio: str | None = None) -> tuple[list[Medio], Fuente | None]:
        """Videos con yt-dlp (entiende cientos de páginas)."""
        if not yt_dlp:
            return [], None
        try:
            info = await asyncio.wait_for(asyncio.to_thread(_ytdlp_info, url), 120)
        except Exception as e:
            log.info("yt-dlp no encontró video en %s: %s", url[:80], texto_error(e))
            return [], None
        if not info:
            return [], None
        fotos = ("jpg", "jpeg", "png", "webp", "gif", "avif", "mhtml")
        if not any(f.get("vcodec") != "none" and (f.get("ext") or "") not in fotos for f in info.get("formats") or [info]):
            return [], None  # no hay video (solo audio o imágenes)
        pagina = info.get("webpage_url") or url
        uid = str(info.get("uploader_id") or "").lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,30}", uid) or uid.isdigit() or re.fullmatch(r"UC[\w-]{22}", uid):
            uid = None  # IDs internos (números, canales de YouTube) no sirven como @cuenta
        fuente = Fuente(url if "/shorts/" in url else pagina,  # un Short se abre como Short
                        sitio or nombre_sitio(host_de(pagina), info.get("extractor_key")),
                        nombre=info.get("uploader") or info.get("channel") or info.get("creator"), usuario=uid)
        duracion = info.get("duration")
        if duracion and duracion > MAX_SEGUNDOS_VIDEO:
            log.info("El video de %s dura %d min; es demasiado largo, se omite.", url[:80], duracion // 60)
            fuente.motivo = f"el video dura {int(duracion // 60)} minutos y es demasiado largo para Discord. "
            return [], fuente
        return [Medio(pagina, "video", duracion, ytdlp=True)], fuente

    async def de_twitter(self, tweet_id: str, usuario: str) -> tuple[list[Medio], Fuente]:
        """X/Twitter: FxTwitter → vxTwitter → (tweets +18) la cuenta de X configurada → yt-dlp."""
        fuente = Fuente(f"https://x.com/{usuario}/status/{tweet_id}", "X", usuario=None if usuario == "i" else usuario)

        def leer_fx(t: dict) -> tuple[list[Medio], Fuente]:
            autor = t.get("author") or {}
            f = Fuente(t.get("url") or f"https://x.com/{autor.get('screen_name') or usuario}/status/{t.get('id') or tweet_id}",
                       "X", autor.get("name"), autor.get("screen_name"), autor.get("avatar_url"))
            media = t.get("media") or {}
            medios = []
            for it in media.get("all") or (media.get("photos") or []) + (media.get("videos") or []):
                tipo, u = it.get("type"), it.get("url")
                if u and tipo == "photo":
                    medios.append(Medio(u, "imagen"))
                elif u and tipo in ("gif", "video"):
                    variantes = [(int(v.get("bitrate") or 0), v["url"]) for v in it.get("variants") or []
                                 if v.get("url") and "mp4" in (v.get("content_type") or v["url"])]
                    medios.append(Medio(u, tipo, it.get("duration"), variantes))
            return medios, f

        # 1) FxTwitter
        tweet = ((await self.get_json(f"https://api.fxtwitter.com/{usuario}/status/{tweet_id}")) or {}).get("tweet")
        if isinstance(tweet, dict) and tweet:
            medios, f = leer_fx(tweet)
            if not medios and isinstance(tweet.get("quote"), dict):  # cita otro tweet que tiene el arte
                medios, f = leer_fx(tweet["quote"])
            return medios, f
        # 2) vxTwitter
        data = await self.get_json(f"https://api.vxtwitter.com/{usuario}/status/{tweet_id}")
        if data and (data.get("tweetURL") or data.get("media_extended") is not None):
            f = Fuente(data.get("tweetURL") or fuente.url, "X", data.get("user_name"),
                       data.get("user_screen_name") or fuente.usuario, data.get("user_profile_image_url"))
            medios = []
            for it in data.get("media_extended") or []:
                tipo, u, ms = it.get("type"), it.get("url"), it.get("duration_millis")
                if u and tipo == "image":
                    medios.append(Medio(u, "imagen"))
                elif u and tipo in ("gif", "video"):
                    medios.append(Medio(u, tipo, ms / 1000 if ms else None))
            return medios, f
        # 3) Los dos fallaron. ¿Es un tweet +18? X solo los muestra a cuentas con sesión iniciada.
        res = await self.get_texto(fuente.url, UA_DISCORD)
        tags = meta_tags(res[0]) if res else []
        adulto = "age-restricted" in (primer_meta(tags, "og:description") or "").lower()
        self.completar_autor(fuente, tags)
        if (av := primer_meta(tags, "og:image")) and "profile_images" in av:
            fuente.avatar = av
        if X_AUTH_TOKEN and yt_dlp:
            medios, f = await self.de_twitter_con_cuenta(tweet_id, fuente)
            if medios:
                return medios, f
        if adulto:
            if X_AUTH_TOKEN:
                fuente.motivo = ("X solo muestra ese tweet (+18) a cuentas con sesión iniciada y la cuenta "
                                 "configurada en el bot no pudo verlo. ")
            else:
                log.warning("Ese tweet es +18: X solo lo muestra a cuentas con sesión iniciada. Para que el bot pueda "
                            "convertirlos, pon X_AUTH_TOKEN en el archivo .env (instrucciones en el README).")
                fuente.motivo = "X solo muestra ese tweet (+18) a cuentas con sesión iniciada. "
            return [], fuente
        # 4) yt-dlp (solo sirve para videos)
        medios, otra = await self.de_ytdlp(fuente.url, "X")
        return medios, otra or fuente

    async def de_twitter_con_cuenta(self, tweet_id: str, fuente: Fuente) -> tuple[list[Medio], Fuente]:
        """Lee el tweet con la cuenta de X del archivo .env (X_AUTH_TOKEN)."""
        try:
            estado = await asyncio.wait_for(asyncio.to_thread(_x_estado, tweet_id), 60)
        except Exception as e:
            texto = texto_error(e)
            if re.search(r"login|log in|auth|401|403|not authorized", texto, re.I):
                log.warning("La cuenta de X (X_AUTH_TOKEN) no funcionó: %s. Si cerraste sesión en X, el token "
                            "venció: cópialo de nuevo en el archivo .env.", texto)
            else:
                log.info("No pude leer el tweet con la cuenta de X: %s", texto)
            return [], fuente

        def leer(st: dict) -> tuple[list[Medio], Fuente]:
            u = st.get("user") or {}
            usuario = u.get("screen_name") or fuente.usuario
            avatar = (u.get("profile_image_url_https") or "").replace("_normal.", "_200x200.") or fuente.avatar
            f = Fuente(f"https://x.com/{usuario or 'i'}/status/{st.get('id_str') or tweet_id}", "X",
                       u.get("name") or (fuente.nombre if usuario == fuente.usuario else None), usuario, avatar)
            medios = []
            for m in (st.get("extended_entities") or st.get("entities") or {}).get("media") or []:
                tipo, info = m.get("type"), m.get("video_info") or {}
                if tipo == "photo" and m.get("media_url_https"):
                    medios.append(Medio(m["media_url_https"], "imagen"))
                elif tipo in ("video", "animated_gif"):
                    variantes = [(int(v.get("bitrate") or 0), v["url"]) for v in info.get("variants") or []
                                 if v.get("url") and v.get("content_type") == "video/mp4"]
                    if variantes:
                        ms = info.get("duration_millis")
                        medios.append(Medio(max(variantes)[1], "gif" if tipo == "animated_gif" else "video",
                                            ms / 1000 if ms else None, variantes))
            return medios, f

        estado = estado if isinstance(estado, dict) else {}
        medios, f = leer(estado)
        if not medios and isinstance(estado.get("quoted_status"), dict):  # cita otro tweet que tiene el arte
            medios, f = leer(estado["quoted_status"])
        return medios, f

    async def de_tiktok(self, url: str) -> tuple[list[Medio], Fuente]:
        """TikTok: el video sin marca de agua, o las fotos si es un carrusel de imágenes."""
        fuente = Fuente(url, "TikTok")
        base = "https://www.tikwm.com"
        data = await self.get_json(f"{base}/api/?url={quote(url, safe='')}&hd=1") or {}
        d = data.get("data")
        if data.get("code") == 0 and isinstance(d, dict) and d:
            autor = d.get("author") or {}
            usuario, post = autor.get("unique_id"), d.get("id") or d.get("aweme_id")
            imagenes = [urljoin(base, i) for i in d.get("images") or [] if isinstance(i, str)]
            if usuario and post:
                fuente.url = f"https://www.tiktok.com/@{usuario}/{'photo' if imagenes else 'video'}/{post}"
            fuente.nombre, fuente.usuario = autor.get("nickname"), usuario
            fuente.avatar = urljoin(base, autor["avatar"]) if autor.get("avatar") else None
            if imagenes:
                return [Medio(i, "imagen") for i in imagenes[:10]], fuente
            videos = [urljoin(base, v) for v in (d.get("play"), d.get("hdplay")) if v]
            if videos:
                return [Medio(videos[0], "video", d.get("duration") or None, [(0, v) for v in videos[1:]])], fuente
        medios, otra = await self.de_ytdlp(url, "TikTok")  # plan B: yt-dlp
        if medios or (otra and otra.motivo):
            return medios, otra
        medios, otra = await self.de_pagina(url, usar_ytdlp=False)  # plan C: la vista previa de la página
        if otra and (otra.nombre or otra.usuario):
            otra.sitio = "TikTok"
            fuente = otra
        return medios, fuente

    async def de_instagram(self, codigo: str, tipo: str) -> tuple[list[Medio], Fuente]:
        """Instagram: con servicios espejo (Instagram bloquea mucho a los bots). Solo el primer medio."""
        tipo = "reel" if tipo.startswith("reel") else tipo
        fuente = Fuente(f"https://www.instagram.com/{tipo}/{codigo}/", "Instagram")
        intentos = [(f"https://www.{espejo}/{tipo}/{codigo}/", UA_DISCORD, False) for espejo in ESPEJOS_INSTAGRAM]
        intentos.append((fuente.url, UA_FACEBOOK, True))  # último intento: la vista previa de Instagram mismo
        for direccion, ua, solo_cdn in intentos:
            res = await self.get_texto(direccion, ua)
            if not res:
                continue
            tags = meta_tags(res[0])
            self.completar_autor(fuente, tags)
            videos = urls_meta(tags, res[1], "og:video:secure_url", "og:video:url", "og:video")
            imgs = [i for i in urls_meta(tags, res[1], "og:image", "twitter:image") if "/rsrc.php" not in i]
            if solo_cdn:  # Instagram pone su logo cuando no deja ver el post
                videos = [v for v in videos if "cdninstagram" in v or "fbcdn" in v]
                imgs = [i for i in imgs if "cdninstagram" in i or "fbcdn" in i]
            if videos:
                return [Medio(videos[0], "video")], fuente
            if imgs:
                return [Medio(imgs[0], "imagen")], fuente
        medios, otra = await self.de_ytdlp(fuente.url, "Instagram")  # último recurso (solo videos)
        if otra:
            otra.usuario = otra.usuario or fuente.usuario
        return medios, otra or fuente

    async def de_bluesky(self, url: str) -> tuple[list[Medio], Fuente | None]:
        """Bluesky: imágenes en tamaño original, galerías, videos y GIFs, con el autor. Funciona también con
        cuentas que se ocultan a quien no inició sesión (se lee el post directo de su servidor)."""
        m = re.search(r"/profile/([^/]+)/post/([A-Za-z0-9]+)", urlparse(url).path)
        if not m and host_de(url) != "bsky.app" and (res := await self.get_texto(url, UA_NAVEGADOR)):
            m = re.search(r"/profile/([^/]+)/post/([A-Za-z0-9]+)", urlparse(res[1]).path)  # link corto (go.bsky.app)
        if not m:
            return [], None  # un perfil u otra página: no hay arte que sacar
        actor, rkey = m.groups()
        api = "https://public.api.bsky.app/xrpc"
        did = actor if actor.startswith("did:") else None
        for servidor in ([] if did else [api, "https://bsky.social/xrpc"]):
            did = ((await self.get_json(f"{servidor}/com.atproto.identity.resolveHandle?handle={quote(actor)}")) or {}).get("did")
            if did:
                break
        if not did:
            return await self.de_ytdlp(url, "Bluesky")

        def fuente_de(autor: dict, handle: str | None, rk: str, avatar: str | None = None) -> Fuente:
            avatar = avatar or (autor.get("avatar") if isinstance(autor.get("avatar"), str) else None)
            return Fuente(f"https://bsky.app/profile/{handle or actor}/post/{rk}", "Bluesky",
                          nombre=autor.get("displayName") or None, usuario=handle or None, avatar=avatar)

        def cdn(d: str, cid: str) -> str:
            return f"https://cdn.bsky.app/img/feed_fullsize/plain/{d}/{cid}@jpeg"

        def externo(embed: dict) -> list[Medio]:  # un GIF o video puesto como link
            uri = (embed.get("external") or {}).get("uri") or ""
            return [] if es_de(host_de(uri), DOMINIOS_BLOQUEADOS) else medio_directo(uri)

        def leer_vista(embed: dict) -> list[Medio]:
            if isinstance(embed.get("media"), dict):  # post que cita otro y además tiene imágenes o video
                embed = embed["media"]
            medios = []
            # "images" (hasta 4 fotos), "items" (galería de hasta 10) o un solo video
            for it in [*(embed.get("images") or []), *(embed.get("items") or []), embed]:
                if not isinstance(it, dict):
                    continue
                if it.get("playlist"):
                    medios.append(Medio(it["playlist"], "gif" if it.get("presentation") == "gif" else "video", hls=True))
                elif it.get("fullsize") and it is not embed:
                    # La imagen original tal como la subió el artista (el CDN de Bluesky la recomprime mucho)
                    m = re.search(r"/img/[^/]+/plain/(did:[^/]+)/([a-z0-9]+)", it["fullsize"])
                    medios.append(Medio(f"https://bsky.social/xrpc/com.atproto.sync.getBlob?did={quote(m[1])}&cid={m[2]}",
                                        "imagen", variantes=[(0, cdn(m[1], m[2]))]) if m else Medio(it["fullsize"], "imagen"))
            return medios or externo(embed)

        # 1) La API pública de Bluesky
        at_uri = quote(f"at://{did}/app.bsky.feed.post/{rkey}", safe="")
        posts = ((await self.get_json(f"{api}/app.bsky.feed.getPosts?uris={at_uri}")) or {}).get("posts") or []
        if posts and isinstance(posts[0], dict):
            post, embed = posts[0], posts[0].get("embed") or {}
            autor = post.get("author") or {}
            fuente = fuente_de(autor, autor.get("handle"), rkey)
            medios = leer_vista(embed)
            citado = embed.get("record") if isinstance(embed.get("record"), dict) else {}
            citado = citado.get("record", citado) if isinstance(citado.get("record", citado), dict) else {}
            if not medios and citado.get("embeds") and isinstance(citado["embeds"][0], dict):  # cita un post con arte
                medios = leer_vista(citado["embeds"][0])
                a = citado.get("author") or {}
                if medios and a.get("handle"):
                    fuente = fuente_de(a, a["handle"], str(citado.get("uri", "")).rsplit("/", 1)[-1])
            if medios:
                return medios, fuente

        # 2) Directo del servidor de la cuenta (sirve aunque la API no muestre el post)
        if did.startswith("did:plc:"):
            doc = await self.get_json(f"https://plc.directory/{did}")
        else:
            doc = await self.get_json(f"https://{did.removeprefix('did:web:')}/.well-known/did.json")
        doc = doc or {}
        pds = next((sv.get("serviceEndpoint") for sv in doc.get("service") or []
                    if isinstance(sv, dict) and str(sv.get("id", "")).endswith("#atproto_pds")), None)
        handle = next((a[5:] for a in doc.get("alsoKnownAs") or [] if str(a).startswith("at://")), None)
        if pds:
            pds = pds.rstrip("/")
            base = f"{pds}/xrpc/com.atproto.repo.getRecord?repo={quote(did)}"
            rec = (await self.get_json(f"{base}&collection=app.bsky.feed.post&rkey={rkey}")) or {}
            perfil = ((await self.get_json(f"{base}&collection=app.bsky.actor.profile&rkey=self")) or {}).get("value") or {}

            def blob(b) -> str | None:
                return ((b or {}).get("ref") or {}).get("$link") if isinstance(b, dict) else None

            def original(cid: str) -> str:
                return f"{pds}/xrpc/com.atproto.sync.getBlob?did={quote(did)}&cid={cid}"

            embed = (rec.get("value") or {}).get("embed") or {}
            if isinstance(embed.get("media"), dict):
                embed = embed["media"]
            medios = []
            for it in [*(embed.get("images") or []), *(embed.get("items") or []), embed]:
                if not isinstance(it, dict):
                    continue
                if (cid := blob(it.get("image"))) and it is not embed:
                    medios.append(Medio(original(cid), "imagen", variantes=[(0, cdn(did, cid))]))
                if cid := blob(it.get("video")):
                    medios.append(Medio(f"https://video.bsky.app/watch/{quote(did, safe='')}/{cid}/playlist.m3u8",
                                        "gif" if it.get("presentation") == "gif" else "video",
                                        hls=True, variantes=[(0, original(cid))]))
            medios = medios or externo(embed)
            if medios:
                av = blob(perfil.get("avatar"))
                return medios, fuente_de(perfil, handle, rkey, f"https://cdn.bsky.app/img/avatar/plain/{did}/{av}@jpeg" if av else None)

        # 3) Último recurso para videos
        return await self.de_ytdlp(url, "Bluesky")

    @staticmethod
    def completar_autor(fuente: Fuente, tags):
        """Saca el nombre y la @cuenta del autor de la vista previa de la página."""
        titulo = primer_meta(tags, "og:title", "twitter:title") or ""
        descripcion = primer_meta(tags, "og:description", "description") or ""
        m = re.match(r"^\s*@?([A-Za-z0-9._]{1,30})\s*$", titulo)
        if m and not fuente.usuario and "instagram" not in titulo.lower():
            fuente.usuario = m.group(1)
        if m := re.search(r"^(.{1,80}?)\s*\(@([A-Za-z0-9._-]{1,60})\)", titulo):
            fuente.nombre = fuente.nombre or m.group(1).strip()
            fuente.usuario = fuente.usuario or m.group(2)
        if (m := re.search(r"^(.{1,80}?) on Instagram", titulo)) and not fuente.nombre:
            fuente.nombre = m.group(1).strip()
        if (m := re.search(r"comments? - ([A-Za-z0-9._]{1,30}) on ", descripcion)) and not fuente.usuario:
            fuente.usuario = m.group(1)
        creador = primer_meta(tags, "twitter:creator")
        if creador and creador.startswith("@") and not fuente.usuario:
            fuente.usuario = creador[1:]
        autor = primer_meta(tags, "author", "article:author")
        if autor and not autor.startswith("http") and not fuente.nombre:
            fuente.nombre = autor[:80]

    async def de_pagina(self, url: str, res: tuple[str, str] | None = None,
                        usar_ytdlp: bool = True) -> tuple[list[Medio], Fuente | None]:
        """Cualquier otra página: su vista previa (la misma que usa Discord) y, para videos, yt-dlp."""
        res = res or await self.get_texto(url, UA_DISCORD)
        if not res:
            return await self.de_ytdlp(url) if usar_ytdlp else ([], None)
        html, final = res
        tags = meta_tags(html)
        og_url = urljoin(final, primer_meta(tags, "og:url") or "")
        fuente = Fuente(og_url if es_http(og_url) else url, nombre_sitio(host_de(final), primer_meta(tags, "og:site_name")))
        self.completar_autor(fuente, tags)

        tipo_video = (primer_meta(tags, "og:video:type") or "").lower()
        videos = [v for v in urls_meta(tags, final, "og:video:secure_url", "og:video:url", "og:video")
                  if tipo_video.startswith("video/") or urlparse(v).path.lower().endswith(EXT_VIDEO)]
        if videos:
            return [Medio(videos[0], "video")], fuente
        es_pagina_de_video = (any(k.startswith("og:video") for k, _ in tags)
                              or (primer_meta(tags, "og:type") or "").startswith("video")
                              or primer_meta(tags, "twitter:card") == "player")
        imgs = urls_meta(tags, final, "og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src")
        imgs = [i for i in imgs if not parece_avatar(i)]  # la foto de perfil no es el arte
        if (es_pagina_de_video or not imgs) and usar_ytdlp:
            medios, otra = await self.de_ytdlp(final)
            if medios or (otra and otra.motivo):
                if otra and not (otra.nombre or otra.usuario):
                    otra.nombre, otra.usuario = fuente.nombre, fuente.usuario
                return medios, otra
        if es_pagina_de_video or not imgs:  # un <video> en la página (reproductores sencillos)
            for v in re.findall(r'<(?:video|source)\b[^>]*\bsrc="([^"]+)"', html, re.IGNORECASE):
                v = urljoin(final, unescape(v))
                if es_http(v) and urlparse(v).path.lower().endswith(EXT_VIDEO + EXT_VIDEO_OTRAS + (".m3u8",)):
                    return medio_directo(v) or [Medio(v, "video")], fuente
        if es_pagina_de_video:
            return [], fuente  # es un video que no se pudo bajar: su miniatura no es el arte
        return [Medio(i, "imagen") for i in imgs[:4]], fuente


    # ------------------------------------------------------------ Archivos en la nube (iCloud, Drive, Dropbox...)
    async def de_almacenamiento(self, url: str) -> tuple[list[Medio], Fuente]:
        """Links para compartir un archivo guardado en la nube o en una app: se baja el archivo de verdad.
        (La vista previa de esas páginas es solo un ícono de "archivo": nunca se publica.)"""
        host, p = host_de(url), urlparse(url)
        sitio = next(n for d, n in SITIOS_ALMACENAMIENTO.items() if es_de(host, (d,)))
        fuente = Fuente(url, sitio)
        medios: list[Medio] = []
        try:
            if sitio == "iCloud":
                medios = await self.de_icloud(url, fuente)
            elif sitio == "Google Drive":
                medios = await self.de_google_drive(url)
            elif sitio == "Dropbox":
                medios = await self.de_dropbox(url)
            elif sitio == "OneDrive":
                medios = await self.de_onedrive(url)
            elif sitio == "MediaFire":
                medios = await self.de_mediafire(url)
            elif sitio == "Pixeldrain":
                medios = await self.de_pixeldrain(p.path)
            elif sitio == "Box":
                medios = await self.de_box(url)
            elif sitio == "WeTransfer":
                medios = await self.de_wetransfer(url)
            elif sitio == "pCloud":
                medios = await self.de_pcloud(url)
            elif sitio == "Google Fotos":
                medios = await self.de_google_fotos(url)
            elif sitio == "Telegram":
                return await self.de_telegram(url, fuente)
        except Exception:
            log.exception("No pude leer el link de %s: %s", sitio, url[:100])
            medios = []
        medios = medios[:MAX_ARCHIVOS_POR_ENVIO]
        if sitio in ("MEGA", "Gofile", "TeraBox"):
            fuente.motivo = (f"{sitio} no deja bajar sus archivos sin su página o su app. Comparte el link de la "
                             "publicación original o sube la imagen directamente. ")
        else:  # (por si el archivo no se puede bajar o no es una imagen, un GIF ni un video)
            fuente.motivo = (f"no pude bajar el archivo de {fuente.sitio}. Revisa que el link sea público (que "
                             "cualquiera con el link pueda verlo), que no haya vencido y que sea una imagen, un GIF o un video. ")
        log.info("%s: %d archivo(s) en %s", fuente.sitio, len(medios), url[:80])
        return medios, fuente

    async def de_icloud(self, url: str, fuente: Fuente) -> list[Medio]:
        """iCloud: archivos de iCloud Drive, Mail Drop, álbumes compartidos y fotos compartidas con link."""
        p = urlparse(url)
        ruta, fragmento = p.path, unquote(p.fragment or "")
        if m := re.match(r"/iclouddrive/([0-9A-Za-z_-]{10,})", ruta):
            fuente.sitio = "iCloud Drive"
            return await self.icloud_drive(m.group(1), fragmento)
        if ruta.startswith("/attachment") and (u := parse_qs(p.query).get("u")):  # Mail Drop
            nombre = (parse_qs(p.query).get("f") or ["archivo"])[0]
            fuente.sitio = "iCloud Mail Drop"
            return [medio_de_archivo(u[0].replace("${f}", quote(nombre)), nombre)] if es_http(u[0]) else []
        if ruta.startswith("/sharedalbum"):
            fuente.sitio = "iCloud Fotos"
            token, _, foto = fragmento.lstrip("#/").partition(";")
            return await self.icloud_album(token, foto, fuente)
        guid = None
        if host_de(url) == "share.icloud.com" and (m := re.match(r"/photos/([0-9A-Za-z_-]{10,})", ruta)):
            guid = m.group(1)
        elif ruta.startswith("/photos") and (m := re.match(r"/?([0-9A-Za-z_-]{10,})", fragmento.lstrip("#/"))):
            guid = m.group(1)
        if guid:
            fuente.sitio = "iCloud Fotos"
            return await self.icloud_fotos(guid)
        return []

    async def icloud_drive(self, guid: str, nombre_link: str) -> list[Medio]:
        """iCloud Drive: CloudKit da el link de descarga del archivo compartido (el mismo que usa icloud.com)."""
        codigo, datos = await self.post_json(CK_RESOLVER.format("com.apple.cloudkit"),
                                             {"shortGUIDs": [{"value": guid}]}, CABECERAS_ICLOUD)
        raiz = ((datos or {}).get("results") or [{}])[0].get("rootRecord") or {}
        campos = raiz.get("fields") or {}
        archivo = (campos.get("fileContent") or {}).get("value") or {}
        enlace = archivo.get("downloadURL")
        if not es_http(enlace):
            log.info("iCloud Drive no dio el archivo (código %s); ¿es una carpeta o un link privado?", codigo)
            return []
        extension = str((campos.get("extension") or {}).get("value") or "").strip(".")
        nombre = nombre_link or texto_base64(campos.get("encryptedBasename")) or "archivo"
        if extension and not nombre.lower().endswith("." + extension.lower()):
            nombre += "." + extension
        return [medio_de_archivo(enlace.replace("${f}", quote(nombre)), nombre)]

    async def icloud_album(self, token: str, foto: str, fuente: Fuente) -> list[Medio]:
        """Álbum compartido de Fotos de iCloud (icloud.com/sharedalbum/#B0...): fotos y videos en su máxima calidad."""
        if not re.fullmatch(r"[0-9A-Za-z]{10,}", token):
            return []
        particion = 0
        for letra in token[1] if token[0] == "A" else token[1:3]:
            particion = particion * 62 + BASE62.index(letra)
        base = f"https://p{particion:02d}-sharedstreams.icloud.com/{token}/sharedstreams/"
        codigo, datos = await self.post_json(base + "webstream", {"streamCtag": None}, CABECERAS_ICLOUD)
        if codigo == 330 and (otro := (datos or {}).get("X-Apple-MMe-Host")):  # el álbum vive en otro servidor
            base = f"https://{otro}/{token}/sharedstreams/"
            codigo, datos = await self.post_json(base + "webstream", {"streamCtag": None}, CABECERAS_ICLOUD)
        if codigo != 200 or not datos:
            return []
        dueno = " ".join(filter(None, (datos.get("userFirstName"), datos.get("userLastName")))).strip()
        fuente.nombre = dueno or None
        elegidos: dict[str, tuple[str, str]] = {}  # foto → (checksum de la mejor versión, tipo)
        for f in datos.get("photos") or []:
            if not isinstance(f, dict) or not f.get("photoGuid") or (foto and f["photoGuid"] != foto):
                continue
            es_video = f.get("mediaAssetType") == "video"
            versiones = [(int(d.get("fileSize") or 0), d["checksum"]) for k, d in (f.get("derivatives") or {}).items()
                         if isinstance(d, dict) and d.get("checksum") and not (es_video and k == "PosterFrame")]
            if versiones:
                elegidos[f["photoGuid"]] = (max(versiones)[1], "video" if es_video else "archivo")
            if len(elegidos) >= MAX_ARCHIVOS_POR_ENVIO:
                break
        if not elegidos:
            return []
        _, urls = await self.post_json(base + "webasseturls", {"photoGuids": list(elegidos)}, CABECERAS_ICLOUD)
        items = (urls or {}).get("items") or {}
        medios = []
        for suma, tipo in elegidos.values():
            item = items.get(suma) or {}
            if item.get("url_location") and item.get("url_path"):
                medios.append(Medio(f"https://{item['url_location']}{item['url_path']}", tipo))
        return medios

    async def icloud_fotos(self, guid: str) -> list[Medio]:
        """Foto o video compartido con "Copiar enlace de iCloud" (share.icloud.com/photos/...)."""
        _, datos = await self.post_json(CK_RESOLVER.format("com.apple.photos.cloud"),
                                        {"shortGUIDs": [{"value": guid}]}, CABECERAS_ICLOUD)
        medios = []
        for resultado in (datos or {}).get("results") or []:
            for registro in [resultado.get("rootRecord")] + list(resultado.get("ancestorRecords") or []):
                if medio := self.mejor_version_icloud((registro or {}).get("fields") or {}):
                    medios.append(medio)
        return medios

    @staticmethod
    def mejor_version_icloud(campos: dict) -> Medio | None:
        """De las versiones de una foto de iCloud: el video completo si es un video; si no, la foto en JPG
        a tamaño completo (o la original)."""
        versiones = {k: v["value"] for k, v in campos.items()
                     if isinstance(v, dict) and isinstance(v.get("value"), dict) and es_http(v["value"].get("downloadURL"))}
        videos = sorted((int(v.get("size") or 0), k) for k, v in versiones.items() if "vid" in k.lower())
        if videos:
            return Medio(versiones[videos[-1][1]]["downloadURL"].replace("${f}", "video.mov"), "video")
        for clave in ("resJPEGFullRes", "resOriginalRes"):
            if clave in versiones:
                return Medio(versiones[clave]["downloadURL"].replace("${f}", "foto"), "archivo")
        if versiones:
            mayor = max(versiones, key=lambda k: int(versiones[k].get("size") or 0))
            return Medio(versiones[mayor]["downloadURL"].replace("${f}", "archivo"), "archivo")
        return None

    async def de_google_drive(self, url: str) -> list[Medio]:
        p = urlparse(url)
        m = re.search(r"/d/([\w-]{20,})", p.path)
        archivo_id = m.group(1) if m else (parse_qs(p.query).get("id") or [None])[0]
        if not archivo_id or "/folders/" in p.path:
            return []  # (una carpeta o un documento de texto)
        enlace = f"https://drive.usercontent.google.com/download?id={quote(archivo_id)}&export=download&confirm=t"
        datos = await self.sondear(enlace)
        if datos and datos["html"]:  # archivos grandes: el aviso de "no se pudo revisar si tiene virus" trae el link
            form = re.search(r'<form[^>]*id="download-form"[^>]*action="([^"]+)"(.*?)</form>', datos["html"], re.S)
            if not form:
                return []
            campos = dict(re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', form.group(2)))
            enlace = unescape(form.group(1)) + "?" + urlencode(campos)
            datos = await self.sondear(enlace)
        if not datos or datos["html"]:
            return []
        return [medio_de_archivo(enlace, datos["nombre"], datos["tipo"])]

    async def de_dropbox(self, url: str) -> list[Medio]:
        p = urlparse(url)
        if p.path.startswith(("/sh/", "/scl/fo/")):
            return []  # carpetas
        enlace = url if es_de(host_de(url), ("dropboxusercontent.com",)) else con_parametro(url, "dl", "1")
        datos = await self.sondear(enlace)
        if not datos or datos["html"]:
            return []
        return [medio_de_archivo(enlace, datos["nombre"] or unquote(p.path.rsplit("/", 1)[-1]), datos["tipo"])]

    async def de_onedrive(self, url: str) -> list[Medio]:
        if es_de(host_de(url), ("sharepoint.com",)):  # OneDrive del trabajo o la escuela
            candidatos = [con_parametro(url, "download", "1")]
        else:
            res = await self.get_texto(url, UA_NAVEGADOR)  # 1drv.ms → onedrive.live.com/...
            q = parse_qs(urlparse(res[1] if res else url).query)
            candidatos = []
            if q.get("resid") and q.get("authkey"):
                candidatos.append("https://onedrive.live.com/download?" + urlencode(
                    {"cid": (q.get("cid") or [""])[0], "resid": q["resid"][0], "authkey": q["authkey"][0]}))
            codigo = base64.urlsafe_b64encode(url.encode()).decode().rstrip("=")
            candidatos.append(f"https://api.onedrive.com/v1.0/shares/u!{codigo}/root/content")
        for enlace in candidatos:
            datos = await self.sondear(enlace)
            if datos and not datos["html"] and datos["tipo"].startswith(("image/", "video/")):
                return [medio_de_archivo(enlace, datos["nombre"], datos["tipo"])]
        return []

    async def de_mediafire(self, url: str) -> list[Medio]:
        res = await self.get_texto(url, UA_NAVEGADOR)
        html = res[0] if res else ""
        enlace = None
        if m := re.search(r'href="(https?://download[^"]*\.mediafire\.com/[^"]+)"', html):
            enlace = unescape(m.group(1))
        elif m := re.search(r'data-scrambled-url="([A-Za-z0-9+/=]+)"', html):
            enlace = texto_base64(m.group(1))
        return [medio_de_archivo(enlace, unquote(enlace.rsplit("/", 1)[-1]))] if es_http(enlace) else []

    async def de_pixeldrain(self, ruta: str) -> list[Medio]:
        if m := re.match(r"/u/(\w+)", ruta):
            return [Medio(f"https://pixeldrain.com/api/file/{m.group(1)}", "archivo")]
        if m := re.match(r"/l/(\w+)", ruta):
            datos = await self.get_json(f"https://pixeldrain.com/api/list/{m.group(1)}")
            return [medio_de_archivo(f"https://pixeldrain.com/api/file/{f['id']}", f.get("name"), f.get("mime_type", ""))
                    for f in (datos or {}).get("files") or [] if isinstance(f, dict) and f.get("id")]
        return []

    async def de_box(self, url: str) -> list[Medio]:
        p = urlparse(url)
        if "/shared/static/" in p.path:  # ya es el archivo
            return [medio_de_archivo(url)]
        m = re.match(r"/s/(\w+)", p.path)
        res = await self.get_texto(url, UA_NAVEGADOR) if m else None
        html = res[0] if res else ""
        archivo = re.search(r'"typedID"\s*:\s*"f_(\d+)"', html) or re.search(r'"itemID"\s*:\s*(\d+)', html)
        if not (m and archivo):
            return []
        return [Medio(f"https://app.box.com/index.php?rm=box_download_shared_file&shared_name={m.group(1)}"
                      f"&file_id=f_{archivo.group(1)}", "archivo")]

    async def de_wetransfer(self, url: str) -> list[Medio]:
        res = await self.get_texto(url, UA_NAVEGADOR)  # we.tl/... → wetransfer.com/downloads/<id>/<hash>
        partes = [x for x in urlparse(res[1] if res else url).path.split("/") if x]
        if len(partes) < 3 or partes[0] != "downloads":
            return []
        cuerpo = {"security_hash": partes[-1], "intent": "entire_transfer"}
        if len(partes) == 4:
            cuerpo["recipient_id"] = partes[2]
        _, datos = await self.post_json(f"https://wetransfer.com/api/v4/transfers/{partes[1]}/download", cuerpo,
                                        {"X-Requested-With": "XMLHttpRequest"})
        enlace = (datos or {}).get("direct_link")
        return [Medio(enlace, "archivo")] if es_http(enlace) else []  # (si son varios archivos es un .zip: no sirve)

    async def de_pcloud(self, url: str) -> list[Medio]:
        codigo = (parse_qs(urlparse(url).query).get("code") or [None])[0]
        if not codigo:
            return []
        for api in ("api.pcloud.com", "eapi.pcloud.com"):  # (cuentas de EE. UU. y de Europa)
            datos = await self.get_json(f"https://{api}/getpublinkdownload?code={quote(codigo)}")
            if datos and datos.get("result") == 0 and datos.get("hosts") and datos.get("path"):
                return [medio_de_archivo(f"https://{datos['hosts'][0]}{datos['path']}", datos["path"].rsplit("/", 1)[-1])]
        return []

    async def de_google_fotos(self, url: str) -> list[Medio]:
        """Google Fotos (photos.app.goo.gl o photos.google.com/share): las fotos en su calidad original y los
        videos completos."""
        res = await self.get_texto(url, UA_NAVEGADOR)
        if not res or not res[0]:
            return []
        html, final = res
        if "/photo/" in urlparse(final).path:  # una sola foto: la de la vista previa
            imagen = primer_meta(meta_tags(html), "og:image") or ""
            bases = re.findall(r"https://lh3\.googleusercontent\.com/pw/[A-Za-z0-9_-]{30,}", imagen)
        else:  # un álbum: todas sus fotos (en orden)
            bases = re.findall(r"https://lh3\.googleusercontent\.com/pw/[A-Za-z0-9_-]{30,}", html)
        medios = []
        for base in list(dict.fromkeys(bases))[:MAX_ARCHIVOS_POR_ENVIO]:
            datos = await self.sondear(base + "=dv")  # (=dv: el video; =d: la foto original)
            medios.append(Medio(base + "=dv", "video") if datos and datos["tipo"].startswith("video/")
                          else Medio(base + "=d", "archivo"))
        return medios

    async def de_telegram(self, url: str, fuente: Fuente) -> tuple[list[Medio], Fuente]:
        """Publicaciones de canales públicos de Telegram (t.me/canal/123): sus fotos y videos."""
        m = re.match(r"/(?:s/)?([A-Za-z0-9_]{4,})/(\d+)", urlparse(url).path)
        if not m:
            return [], fuente
        fuente.url = f"https://t.me/{m.group(1)}/{m.group(2)}"
        res = await self.get_texto(fuente.url + "?embed=1&mode=tme", UA_NAVEGADOR)
        html = res[0] if res else ""
        if autor := re.search(r'class="tgme_widget_message_owner_name"[^>]*>(?:<span[^>]*>)?([^<]+)', html):
            fuente.nombre = unescape(autor.group(1)).strip()
        if foto := re.search(r'tgme_widget_message_user_photo[^>]*>\s*<img[^>]+src="([^"]+)"', html):
            fuente.avatar = unescape(foto.group(1))
        fuente.usuario = m.group(1)
        medios = []  # (en el orden de la publicación; las miniaturas de los videos no)
        for v in re.finditer(r'<video[^>]+src="([^"]+)"|tgme_widget_message_photo_wrap[^>]*background-image:url\(\'([^\']+)\'\)', html):
            medios.append(Medio(unescape(v.group(1)), "video") if v.group(1) else Medio(unescape(v.group(2)), "imagen"))
        if not medios:
            fuente.motivo = "esa publicación de Telegram no tiene fotos ni videos públicos. "
        return medios[:MAX_ARCHIVOS_POR_ENVIO], fuente

# ================================================================ Inicio
_candado = None


def segundo_plano_abierto() -> bool:
    """¿Sigue funcionando segundo_plano.py? (tiene ocupado su puerto)"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", PUERTO_SEGUNDO_PLANO))
        return False
    except OSError:
        return True
    finally:
        s.close()


def esperar_internet() -> bool:
    """Al prender la PC (o al despertarla) el Wi-Fi tarda un poco: se espera a que haya internet en vez de
    fallar. Devuelve False si mientras tanto segundo_plano.py pidió cerrar el bot."""
    avisado = False
    while True:
        try:
            urllib.request.urlopen(urllib.request.Request(URL_DISCORD, headers={"User-Agent": UA_NAVEGADOR}),
                                   timeout=10).close()
            return True
        except urllib.error.HTTPError:
            return True  # Discord respondió (aunque sea con un error): hay internet
        except Exception:
            pass
        if SEGUNDO_PLANO and (ARCHIVO_CERRAR.exists() or not segundo_plano_abierto()):
            return False
        if not avisado:
            avisado = True
            log.warning("No hay internet. El bot se conectará solo en cuanto vuelva (lo que se publique "
                        "mientras tanto se arregla al volver).")
        time.sleep(10)


class AvisoDeReconexion(logging.Filter):
    """discord.py muestra un error largo cada vez que reintenta conectarse: se cambia por un aviso corto."""

    def filter(self, registro: logging.LogRecord) -> bool:
        if registro.name == "discord.client" and str(registro.msg).startswith("Attempting a reconnect"):
            registro.msg = "Sin conexión con Discord: reintento en %.0f segundos."
            registro.levelno, registro.levelname = logging.WARNING, "WARNING"
            registro.exc_info, registro.exc_text = None, None
        return True


def otro_bot_abierto() -> bool:
    """Si el bot ya está corriendo en otra ventana, dos copias publicarían todo dos veces."""
    global _candado
    _candado = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _candado.bind(("127.0.0.1", PUERTO_CANDADO))
        _candado.listen(1)
        return False
    except OSError:
        return True


def main() -> int | None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
    for manejador in logging.getLogger().handlers:
        manejador.addFilter(AvisoDeReconexion())
    if otro_bot_abierto():
        print("\n*** El bot ya está funcionando (en segundo plano o en otra ventana): no hace falta abrirlo otra vez.\n")
        return
    rehacer = "*** Borra el archivo .env, vuelve a abrir iniciar.bat y pega el token con el botón 'Copy' + Ctrl+V.\n"
    if not TOKEN or TOKEN == "pega_aqui_el_token":
        print("\n*** Falta el token del bot.\n" + rehacer)
        return
    app_id = id_de_aplicacion(TOKEN)
    if app_id is None:
        print("\n*** El token parece mal copiado (no se debe escribir a mano: hay mayúsculas/minúsculas y\n"
              "*** letras que se parecen a números). Genera uno nuevo con 'Reset Token' en:\n"
              f"    {link_portal(None)}\n" + rehacer)
        return
    if not esperar_internet():
        return 0
    cliente = SoloArte()
    try:
        cliente.run(TOKEN, log_handler=None)
        return cliente.codigo_salida
    except discord.LoginFailure:
        print("\n*** Discord dice que el token no es válido. Genera uno nuevo con 'Reset Token' aquí:\n"
              f"    {link_portal(app_id)}\n" + rehacer)
    except discord.PrivilegedIntentsRequired:
        print("\n*** Falta activar 'MESSAGE CONTENT INTENT'. Abre este link, baja hasta\n"
              "*** 'Privileged Gateway Intents', activa 'Message Content Intent' y pulsa 'Save Changes':\n\n"
              f"    {link_portal(app_id)}\n\n"
              "*** Luego cierra esta ventana y vuelve a abrir iniciar.bat\n")


if __name__ == "__main__":
    sys.exit(main())
