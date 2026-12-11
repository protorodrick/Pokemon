"""
Bot "Solo Arte" para Discord.

En los canales de arte:
  * Los mensajes que son SOLO imágenes (subidas desde PC o celular) se quedan tal cual.
  * Los links (X/Twitter, Instagram y cualquier página con vista previa) se cambian por
    las imágenes, GIFs o videos de la publicación, sin link ni texto. Se publican con el
    nombre y la foto de quien lo compartió, y debajo aparece el autor original (OP):
    al hacer clic, Discord pregunta si quieres abrir la publicación original.
  * Cada cosa se sube en su formato: imágenes como imagen, GIFs como .gif y videos como .mp4.
  * Todo lo demás (texto, stickers, GIFs/videos subidos como archivo, encuestas...) se borra.
  * Al encenderse, aplica lo mismo a los mensajes anteriores. Los mensajes fijados no se tocan.
  * Los canales de arte se configuran solo aquí (CANALES_FIJOS) o en el archivo .env: no hay comandos en Discord.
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
import tempfile
import time
from dataclasses import dataclass, field
from html import unescape
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

import aiohttp
import discord
from discord import app_commands  # solo para quitar el comando de la versión anterior
from dotenv import load_dotenv

load_dotenv()

try:  # ffmpeg sirve para convertir videos de GIF a .gif de verdad y para comprimir videos grandes
    import imageio_ffmpeg

    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = shutil.which("ffmpeg")

try:  # yt-dlp saca los videos de casi cualquier página (YouTube, Reddit, Tumblr, Bluesky...)
    import yt_dlp
    from yt_dlp.extractor import gen_extractor_classes
except Exception:
    yt_dlp = None

try:  # Deno: YouTube lo necesita para entregar sus videos (se instala solo con iniciar.bat)
    import deno as _deno

    DENO = _deno.find_deno_bin()
except Exception:
    DENO = shutil.which("deno")

VERSION = "2026.12.11-5"
URL_VERSION = ("https://raw.githubusercontent.com/protorodrick/Pokemon/"
               "claude/discord-art-channel-images-perluq/discord-art-bot/bot.py")


def _si(valor: str | None, defecto: bool) -> bool:
    if valor is None or not valor.strip():
        return defecto
    return valor.strip().lower() in ("si", "sí", "yes", "y", "true", "1", "on")


# ---------------------------------------------------------------- Configuración
TOKEN = os.getenv("DISCORD_TOKEN", "").strip().strip("\"'").strip()
# Canales de arte. Solo el dueño del bot los cambia (aquí o en CANALES_ARTE del archivo .env).
CANALES_FIJOS = {
    1580745260013846668,  # #arte
    1580747585595904040,  # #arte-nsfw
}
CANALES_ARTE = CANALES_FIJOS | {int(x) for x in re.findall(r"\d{15,}", os.getenv("CANALES_ARTE", ""))}
PERMITIR_GIFS_SUBIDOS = _si(os.getenv("PERMITIR_GIFS"), False)  # archivos .gif subidos desde la PC
VISTA_PREVIA_GENERICA = _si(os.getenv("VISTA_PREVIA_OTRAS_PAGINAS"), True)
MOSTRAR_AUTOR_ORIGINAL = _si(os.getenv("MOSTRAR_AUTOR_ORIGINAL"), True)
AVISAR_POR_MD = _si(os.getenv("AVISAR_POR_MENSAJE_DIRECTO"), True)
AVISO_EN_CANAL = _si(os.getenv("AVISO_EN_CANAL"), True)
SEGUNDOS_AVISO = int(float(os.getenv("SEGUNDOS_AVISO", "8")))
LIMPIAR_HISTORIAL = _si(os.getenv("LIMPIAR_HISTORIAL"), True)
# Opcional: la cookie "auth_token" de una cuenta de X (+18). X solo muestra los tweets con
# contenido para adultos a cuentas con sesión iniciada; sin esto, esos tweets no se pueden convertir.
X_AUTH_TOKEN = os.getenv("X_AUTH_TOKEN", "").strip().strip("\"'").strip()

NOMBRE_WEBHOOK = "Solo Arte"
MAX_LINKS_POR_MENSAJE = 5
MAX_ARCHIVOS_POR_ENVIO = 10  # límite de Discord
MAX_DESCARGA = 300 * 1024 * 1024  # no bajar videos de más de 300 MB
MAX_SEGUNDOS_VIDEO = 15 * 60  # videos más largos no se intentan (no cabrían en Discord)
MINUTOS_REVISION = 3  # cada cuánto se vuelve a revisar los canales (por si algo se escapó)
VERSION_REPARACION = 1  # al subirlo, el bot vuelve a revisar una vez lo que publicó antes
ARCHIVO_ESTADO = Path(__file__).with_name("estado.json")  # canales activados y hasta dónde se revisaron
PUERTO_CANDADO = 47613  # para no abrir el bot dos veces a la vez
TEXTO_REGLA = ("En este canal solo se pueden publicar **imágenes** (desde tu PC o la galería del celular) "
               "o **links** de publicaciones con imágenes, GIFs o videos. "
               "Los GIFs y videos solo se aceptan por link. 🎨")

UA_NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
UA_DISCORD = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
UA_FACEBOOK = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"

# GIFs de reacción (el botón GIF de Discord): nunca se convierten.
DOMINIOS_BLOQUEADOS = ("tenor.com", "giphy.com", "gfycat.com", "klipy.com")

DOMINIOS_TWITTER = (
    "twitter.com", "x.com", "fxtwitter.com", "vxtwitter.com", "fixupx.com",
    "fixvx.com", "twittpr.com", "nitter.net", "xcancel.com",
)
DOMINIOS_INSTAGRAM = (
    "instagram.com", "ddinstagram.com", "kkinstagram.com", "instagramez.com",
    "uuinstagram.com", "vxinstagram.com",
)
# Servicios que muestran el contenido de un post de Instagram (se prueban en orden).
ESPEJOS_INSTAGRAM = ("kkinstagram.com", "instagramez.com", "uuinstagram.com", "ddinstagram.com")
DOMINIOS_TIKTOK = ("tiktok.com",)  # incluye vm.tiktok.com y vt.tiktok.com
DOMINIOS_DISCORD_CDN = ("discordapp.com", "discordapp.net", "discord.com", "discord.gg")

EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp")
EXT_VIDEO = (".mp4", ".webm", ".mov", ".m4v")

NOMBRES_SITIO = {
    "x.com": "X", "twitter.com": "X", "instagram.com": "Instagram", "bsky.app": "Bluesky",
    "pixiv.net": "pixiv", "tumblr.com": "Tumblr", "deviantart.com": "DeviantArt",
    "artstation.com": "ArtStation", "reddit.com": "Reddit", "furaffinity.net": "Fur Affinity",
    "tiktok.com": "TikTok", "threads.net": "Threads", "threads.com": "Threads",
    "youtube.com": "YouTube", "youtu.be": "YouTube", "e621.net": "e621", "imgur.com": "Imgur",
}
COLORES_SITIO = {"X": 0x0F1419, "Instagram": 0xE1306C, "Bluesky": 0x1185FE, "pixiv": 0x0096FA}

log = logging.getLogger("solo-arte")

# Permisos que necesita el bot (para el link de invitación)
PERMISOS_BOT = 536996864  # Ver canal, Enviar, Gestionar mensajes, Insertar enlaces, Adjuntar, Historial, Webhooks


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


def link_invitacion(app_id: str) -> str:
    return (f"https://discord.com/oauth2/authorize?client_id={app_id}"
            f"&permissions={PERMISOS_BOT}&scope=bot")


# ---------------------------------------------------------------- Datos
@dataclass
class Medio:
    """Algo que hay que bajar de una publicación."""
    url: str
    tipo: str  # "imagen", "gif" o "video"
    duracion: float | None = None
    variantes: list[tuple[int, str]] = field(default_factory=list)  # (bitrate, url) de un video
    hls: bool = False  # video por partes (.m3u8): se baja con ffmpeg
    ytdlp: bool = False  # se baja con yt-dlp desde la página
    pagina: str | None = None  # si el link directo falla, se intenta con yt-dlp desde esta página


@dataclass
class Fuente:
    """La publicación original y su autor (OP)."""
    url: str
    sitio: str
    nombre: str | None = None
    usuario: str | None = None
    avatar: str | None = None


@dataclass
class Publicacion:
    archivos: list[tuple[bytes, str]]  # (contenido, nombre_de_archivo)
    fuente: Fuente | None = None


# ---------------------------------------------------------------- Utilidades
RE_URL = re.compile(r"https?://[^\s<>|]+", re.IGNORECASE)
RE_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
RE_ATRIB = re.compile(r'([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|\'([^\']*)\')')


def host_de(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for prefijo in ("www.", "m.", "mobile.", "d.", "g."):
        if host.startswith(prefijo):
            host = host[len(prefijo):]
    return host


def es_de(host: str, dominios) -> bool:
    return any(host == d or host.endswith("." + d) for d in dominios)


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


def extraer_urls(texto: str) -> list[str]:
    urls = []
    for u in RE_URL.findall(texto or ""):
        u = u.rstrip(").,!?;:'\"*_~")
        if u not in urls:
            urls.append(u)
    return urls[:MAX_LINKS_POR_MENSAJE]


def meta_tags(html: str) -> list[tuple[str, str]]:
    """Devuelve [(property/name, content), ...] de las etiquetas <meta>."""
    resultado = []
    for tag in RE_META.findall(html):
        atribs = {}
        for nombre, _, v1, v2 in RE_ATRIB.findall(tag):
            atribs[nombre.lower()] = unescape(v1 if v1 is not None and v1 != "" else (v2 or ""))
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
    """URLs de la primera clave que tenga alguna (p. ej. todas las og:image)."""
    for clave in claves:
        urls = []
        for k, v in tags:
            if k == clave:
                u = urljoin(base, v)
                if u.startswith("http") and u not in urls:
                    urls.append(u)
        if urls:
            return urls
    return []


RE_ATRIB_M3U8 = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


def atributos_m3u8(linea: str) -> dict:
    return {k: v.strip('"') for k, v in RE_ATRIB_M3U8.findall(linea.split(":", 1)[-1])}


def tipo_por_bytes(cabecera: bytes) -> str | None:
    """Reconoce el formato real del archivo por sus primeros bytes."""
    if cabecera.startswith(b"GIF8"):
        return "image/gif"
    if cabecera.startswith(b"\x89PNG"):
        return "image/png"
    if cabecera.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WEBP":
        return "image/webp"
    if cabecera[4:8] == b"ftyp":
        if cabecera[8:12] in (b"avif", b"avis"):
            return "image/avif"
        return "video/quicktime" if cabecera[8:12] == b"qt  " else "video/mp4"
    if cabecera.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"
    return None


EXTENSIONES = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp",
               "image/avif": "avif", "image/bmp": "bmp", "video/mp4": "mp4", "video/webm": "webm",
               "video/quicktime": "mov"}


def agrupar(archivos: list[tuple[bytes, str]], limite: int) -> list[list[tuple[bytes, str]]]:
    """Reparte los archivos en mensajes de máximo 10 archivos y sin pasar el límite de tamaño."""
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
    """El recuadro con el autor original: su foto y su nombre; al hacer clic se abre la publicación."""
    if f.nombre and f.usuario and f.nombre.lstrip("@").lower() != f.usuario.lower():
        quien = f"{f.nombre} (@{f.usuario})"
    elif f.usuario:
        quien = f"@{f.usuario}"
    else:
        quien = f.nombre or ""
    texto = f"{quien} · {f.sitio}" if quien else f.sitio
    embed = discord.Embed(color=COLORES_SITIO.get(f.sitio, 0x5865F2))
    embed.set_author(name=texto[:256], url=f.url, icon_url=f.avatar or favicon(host_de(f.url)))
    return embed


def describir(archivos: list[tuple[bytes, str]]) -> str:
    cuenta = {"imagen(es)": 0, "GIF(s)": 0, "video(s)": 0}
    for _, nombre in archivos:
        nombre = nombre.removeprefix("SPOILER_")
        if nombre.startswith("gif"):
            cuenta["GIF(s)"] += 1
        elif nombre.startswith("video"):
            cuenta["video(s)"] += 1
        else:
            cuenta["imagen(es)"] += 1
    partes = [f"{n} {t}" for t, n in cuenta.items() if n]
    return ", ".join(partes) or "nada"


# ---------------------------------------------------------------- ffmpeg (GIFs y videos)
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
    """Duración, ancho y códecs de un video (o GIF / WebP animado)."""
    _, salida = await ejecutar_ffmpeg("-i", ruta, timeout=60)
    info = {"duracion": None, "ancho": None, "vcodec": None, "acodec": None, "pixeles": None}
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", salida)
    if m:
        info["duracion"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Stream #.*?Video: (\w+)", salida)
    if m:
        info["vcodec"] = m.group(1)
    m = re.search(r"Stream #.*?Video: .*?, (yuvj?\d{3}p\w*|[a-z]+\d*[a-z]*)[,(]", salida)
    if m:
        info["pixeles"] = m.group(1)
    m = re.search(r"Stream #.*?Audio: (\w+)", salida)
    if m:
        info["acodec"] = m.group(1)
    m = re.search(r"Video:.*?[ ,](\d{2,5})x(\d{2,5})[ ,\[]", salida)
    if m:
        info["ancho"] = int(m.group(1))
    return info


async def video_a_gif(entrada: Path, limite: int, carpeta: Path) -> bytes | None:
    """Convierte un video (los "GIF" de Twitter son videos) en un archivo .gif real que quepa en Discord.
    Se hace en dos pasadas (primero la paleta de colores) para no gastar mucha memoria."""
    ancho = (await info_media(entrada))["ancho"]
    paleta, salida = carpeta / "paleta.png", carpeta / "salida.gif"
    for max_ancho, fps in ((640, 24), (480, 18), (360, 15), (280, 12), (220, 10)):
        base = f"fps={fps},scale={min(max_ancho, ancho or max_ancho)}:-1:flags=lanczos"
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", entrada,
                                          "-vf", f"{base},palettegen=stats_mode=diff", "-frames:v", "1", "-update", "1", paleta)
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
    """Pasa cualquier video a MP4 (H.264 + AAC) y lo comprime si hace falta para caber en Discord."""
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
        alto = 1080 if video_kbps > 4500 else 720 if video_kbps > 1800 else 480 if video_kbps > 700 else 360
        codigo, _ = await ejecutar_ffmpeg(
            "-y", "-loglevel", "error", "-i", entrada, "-map", "0:v:0", "-map", "0:a:0?",
            "-vf", f"scale=-2:'2*trunc(min({alto},ih)/2)'",  # alto par (H.264 lo exige)
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-maxrate", f"{video_kbps}k", "-bufsize", f"{video_kbps * 2}k", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ac", "2", "-movflags", "+faststart", salida,
        )
        if codigo == 0 and salida.exists() and 0 < salida.stat().st_size <= limite:
            return salida.read_bytes()
    return None


async def imagen_a_png(entrada: Path, limite: int, carpeta: Path) -> tuple[bytes, str] | None:
    """WebP/AVIF → PNG (o JPG si es muy pesado), para que se guarde bien en cualquier dispositivo."""
    for nombre, extra in (("salida.png", ()), ("salida.jpg", ("-q:v", "2"))):
        salida = carpeta / nombre
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", entrada, "-frames:v", "1", *extra, salida)
        if codigo == 0 and salida.exists() and 0 < salida.stat().st_size <= limite:
            return salida.read_bytes(), nombre.split(".")[1]
    return None


def es_webp_animado(ruta: Path) -> bool:
    with open(ruta, "rb") as f:
        return b"ANIM" in f.read(65536)


# ---------------------------------------------------------------- yt-dlp (videos de cualquier página)
class _SilencioYtdlp:  # los errores de yt-dlp se manejan aquí; no hace falta mostrarlos en la ventana
    def debug(self, msg): pass
    info = warning = debug

    def error(self, msg):
        log.debug("yt-dlp: %s", msg)


OPCIONES_YTDLP = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
                  "playlist_items": "1", "socket_timeout": 30, "logger": _SilencioYtdlp()}
if DENO:
    OPCIONES_YTDLP["js_runtimes"] = {"deno": {"path": DENO}}
# Páginas que el bot ya maneja por su cuenta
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
    """Lee un tweet con la cuenta de X configurada (sirve para los tweets +18)."""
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
    if info and info.get("_type") in ("playlist", "multi_video"):
        info = next(iter(info.get("entries") or []), None)
    return info


def _ytdlp_bajar(url: str, carpeta: Path, alto: int = 1080) -> Path | None:
    h = f"[height<={alto}]"
    opciones = {
        **OPCIONES_YTDLP,
        "outtmpl": str(carpeta / "ytdlp.%(ext)s"),
        # Preferir H.264 + AAC (el formato más compatible), de una calidad que quepa en Discord
        "format": (f"bv*[vcodec^=avc1]{h}+ba[acodec^=mp4a]/b[vcodec^=avc1]{h}/"
                   f"bv*{h}+ba/b{h}/wv*+ba/w"),
        "merge_output_format": "mp4",
        "max_filesize": MAX_DESCARGA,
    }
    if FFMPEG:
        opciones["ffmpeg_location"] = FFMPEG
    with yt_dlp.YoutubeDL(opciones) as ydl:
        ydl.extract_info(url, download=True)
    hechos = [p for p in carpeta.glob("ytdlp.*") if not p.name.endswith((".part", ".ytdl", ".temp"))]
    return max(hechos, key=lambda p: p.stat().st_size) if hechos else None


# ---------------------------------------------------------------- Estado guardado
def cargar_estado() -> dict:
    try:
        datos = json.loads(ARCHIVO_ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = {}
    if "revisado" not in datos:  # formato anterior: {canal: último mensaje revisado}
        datos = {"revisado": {k: v for k, v in datos.items() if str(k).isdigit()}}
    return {"revisado": datos["revisado"], "reparado": datos.get("reparado") or {}}


def guardar_estado(estado: dict):
    try:
        ARCHIVO_ESTADO.write_text(json.dumps(estado, indent=1), encoding="utf-8")
    except OSError:
        log.warning("No pude guardar %s", ARCHIVO_ESTADO.name)


# ---------------------------------------------------------------- Bot
intents = discord.Intents.default()
intents.message_content = True  # Hay que activarlo también en el Developer Portal


class SoloArte(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.http_session: aiohttp.ClientSession | None = None
        self.webhooks: dict[int, discord.Webhook] = {}
        self.procesados: set[int] = set()
        self.ultimo_aviso: dict[int, float] = {}
        self.limpiando: set[int] = set()
        self.estado = cargar_estado()
        self.comandos_borrados = False
        self.canales_ok: set[int] = set()
        self.revision_iniciada = False
        self.turno_ffmpeg = asyncio.Semaphore(1)  # una conversión a la vez para no saturar la PC
        self.fallos: dict[int, int] = {}  # mensajes que no se pudieron publicar (se reintentan)
        self.motivos: dict[str, str] = {}  # por qué no se pudo sacar nada de un link (para el aviso)

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25), trust_env=True)

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    # ------------------------------------------------------------ Canales de arte
    def canales_arte(self) -> set[int]:
        return CANALES_ARTE

    def permisos_faltantes(self, canal: discord.TextChannel) -> list[str]:
        p = canal.permissions_for(canal.guild.me)
        return [nombre for nombre, ok in (
            ("Ver canal", p.view_channel),
            ("Enviar mensajes", p.send_messages),
            ("Adjuntar archivos", p.attach_files),
            ("Insertar enlaces", p.embed_links),
            ("Gestionar mensajes", p.manage_messages),
            ("Gestionar webhooks", p.manage_webhooks),
            ("Leer el historial de mensajes", p.read_message_history),
        ) if not ok]

    async def buscar_actualizacion(self):
        """Avisa en la ventana si hay una versión más nueva del bot en GitHub."""
        res = await self.get_texto(URL_VERSION, UA_NAVEGADOR)
        m = re.search(r'^VERSION = "([^"]+)"', res[0], re.M) if res else None
        if m and m.group(1) != VERSION:
            print(f"\n*** Hay una versión nueva del bot ({m.group(1)}). Cierra esta ventana y vuelve a abrir iniciar.bat (se actualiza solo)\n")

    async def borrar_comandos_viejos(self):
        """Quita de los servidores el comando /solo-arte de la versión anterior (ya no se usa)."""
        try:
            if await self.tree.fetch_commands():
                self.tree.clear_commands(guild=None)
                await self.tree.sync()
        except discord.HTTPException:
            pass
        for guild in self.guilds:
            try:
                if await self.tree.fetch_commands(guild=guild):
                    self.tree.clear_commands(guild=guild)
                    await self.tree.sync(guild=guild)
                    log.info("Quité el comando /solo-arte de '%s' (ya no hace falta).", guild.name)
            except discord.HTTPException:
                pass

    # ------------------------------------------------------------ Arranque
    async def on_ready(self):
        log.info("Conectado como %s — Bot Solo Arte versión %s", self.user, VERSION)
        if not self.comandos_borrados:
            self.comandos_borrados = True
            asyncio.create_task(self.borrar_comandos_viejos())
            asyncio.create_task(self.buscar_actualizacion())
            log.info("Herramientas: ffmpeg %s · yt-dlp %s · deno %s · cuenta de X para tweets +18: %s",
                     "✓" if FFMPEG else "✗ FALTA", yt_dlp.version.__version__ if yt_dlp else "✗ FALTA",
                     "✓" if DENO else "✗ FALTA", "✓" if X_AUTH_TOKEN else "no (opcional)")

        self.canales_ok.clear()
        self.revisar_acceso(avisar_problemas=True)
        if not FFMPEG:
            log.warning("No encontré ffmpeg: los GIFs de Twitter y los videos grandes no se podrán convertir.")
        if not yt_dlp:
            log.warning("No encontré yt-dlp: los videos de YouTube, Reddit y otras páginas no se podrán bajar.")
        print("\n  Escribe algo en un canal de arte para probar: cada mensaje que revise el bot aparecerá aquí abajo.\n")
        if LIMPIAR_HISTORIAL:
            asyncio.create_task(self.limpiar_historial())
        if not self.revision_iniciada:
            self.revision_iniciada = True
            asyncio.create_task(self.revision_periodica())

    def revisar_acceso(self, avisar_problemas: bool) -> list[discord.TextChannel]:
        """Canales en los que el bot ya puede trabajar. Avisa de los que todavía no."""
        listos = []
        for cid in sorted(self.canales_arte()):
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
        """Cada pocos minutos: detecta canales a los que se le dio acceso y repasa lo que se haya escapado."""
        while not self.is_closed():
            await asyncio.sleep(MINUTOS_REVISION * 60)
            try:
                if LIMPIAR_HISTORIAL:
                    await self.limpiar_historial()
                else:
                    self.revisar_acceso(avisar_problemas=False)
            except Exception:
                log.exception("Error en la revisión periódica")

    async def on_disconnect(self):
        log.warning("Se perdió la conexión con Discord. Reintentando...")

    async def on_resumed(self):
        log.info("Conexión recuperada.")

    # ------------------------------------------------------------ Limpieza de mensajes anteriores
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
                if not self.es_canal_arte(canal.id):
                    break  # lo desactivaron mientras tanto
                revisados += 1
                try:
                    resultado = await self.revisar(m, en_vivo=False)
                except Exception:
                    log.exception("Error revisando un mensaje antiguo de %s", m.author)
                    resultado = False
                if resultado:
                    arreglados += 1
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
        """Una sola vez por versión: revisa lo que el bot publicó antes con versiones viejas y, si ahora
        se puede sacar algo mejor del mismo link (p. ej. el video en vez de la foto de perfil, o un GIF
        que quedó como video), lo cambia ahí mismo, sin moverlo de lugar ni perder las reacciones."""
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
            if not self.es_canal_arte(canal.id):
                return
            propio = m.webhook_id == wh.id or (m.author.id == self.user.id and not m.webhook_id)
            if not propio or not m.attachments or not m.embeds:
                continue
            autor = m.embeds[0].author
            url = getattr(autor, "url", None)
            if not url:
                continue
            try:
                viejos = sorted(tipo_de_archivo(a.filename) for a in m.attachments)
                medios, _ = await self.medios_de_link(url)
                if not medios or sorted(x.tipo for x in medios) == viejos and len(medios) == len(viejos):
                    continue
                pub = await self.publicacion_de_link(url, limite)
                if not pub or not pub.archivos:
                    continue
                nuevos = sorted(tipo_de_archivo(n) for _, n in pub.archivos)
                if nuevos == viejos or len(nuevos) < len(viejos) or len(agrupar(pub.archivos, limite)) > 1:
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

    def es_canal_arte(self, cid: int) -> bool:
        return cid in self.canales_arte()

    # ------------------------------------------------------------ Eventos
    async def on_message(self, message: discord.Message):
        await self.revisar_seguro(message)

    async def on_message_edit(self, antes: discord.Message, despues: discord.Message):
        # Solo si cambió el texto (Discord también "edita" mensajes al agregar vistas previas).
        if antes.content != despues.content:
            await self.revisar_seguro(despues)

    async def revisar_seguro(self, message: discord.Message):
        try:
            await self.revisar(message)
        except Exception:
            log.exception("Error revisando un mensaje de %s", message.author)

    # ------------------------------------------------------------ Lógica principal
    async def revisar(self, message: discord.Message, en_vivo: bool = True) -> bool | None:
        """Aplica las reglas a un mensaje. Devuelve True si lo cambió o lo borró, None si hay que reintentar."""
        if message.guild is None or not self.es_canal_arte(message.channel.id):
            return False
        quien = f"#{message.channel.name} · {message.author.display_name}"
        if message.pinned or message.id in self.procesados:
            return False  # los mensajes fijados (reglas, anuncios) se respetan
        if message.author.id == self.user.id and not message.webhook_id:
            # Avisos viejos del propio bot que quedaron (p. ej. si se cerró antes de borrarlos)
            if not en_vivo and not message.attachments:
                self.procesados.add(message.id)
                await self.borrar(message)
                return True
            return False
        if message.author.bot or message.webhook_id:
            return False
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return False  # mensajes del sistema

        adjuntos = list(message.attachments)
        texto = message.content or ""
        stickers = list(message.stickers)
        reenviados = list(getattr(message, "message_snapshots", None) or [])
        for snap in reenviados:  # mensajes "reenviados" desde otro canal
            adjuntos += list(getattr(snap, "attachments", []) or [])
            texto += "\n" + (getattr(snap, "content", "") or "")
            stickers += list(getattr(snap, "stickers", []) or [])

        imagenes = [a for a in adjuntos if self.es_imagen_permitida(a)]
        otros = [a for a in adjuntos if a not in imagenes]

        solo_imagenes = (
            imagenes and not texto.strip() and not stickers and not otros
            and not reenviados and not getattr(message, "poll", None)
        )
        if solo_imagenes:
            if en_vivo:
                log.info("%s: %d imagen(es) — se queda ✓", quien, len(imagenes))
            return False  # ¡Perfecto! Se queda como está.

        self.procesados.add(message.id)
        if len(self.procesados) > 5000:
            self.procesados.clear()

        limite = message.guild.filesize_limit
        publicaciones: list[Publicacion] = []

        # Imágenes subidas junto con texto: se quedan, sin el texto
        archivos: list[tuple[bytes, str]] = []
        for a in imagenes:
            if a.size <= limite:
                try:
                    nombre = ("SPOILER_" if a.is_spoiler() else "") + a.filename.removeprefix("SPOILER_")
                    archivos.append((await a.read(), nombre))
                except discord.HTTPException:
                    pass
        if archivos:
            publicaciones.append(Publicacion(archivos))

        # Links → imágenes / GIFs / videos de la publicación, con su autor original
        links = extraer_urls(texto)
        if links and en_vivo and not reenviados:
            try:  # ocultar la vista previa del link mientras se procesa
                await message.edit(suppress=True)
            except discord.HTTPException:
                pass
        en_spoiler = {u for bloque in re.findall(r"\|\|(.+?)\|\|", texto, flags=re.S) for u in extraer_urls(bloque)}
        for url in links:
            try:
                pub = await self.publicacion_de_link(url, limite)
                log.info("%s: link %s → %s", quien, url[:80], describir(pub.archivos) if pub else "nada")
                if pub and pub.archivos:
                    if url in en_spoiler:  # ||link|| → se publica como spoiler
                        pub.archivos = [(d, "SPOILER_" + n) for d, n in pub.archivos]
                    publicaciones.append(pub)
            except Exception:
                log.exception("Error procesando el link %s", url)

        if publicaciones:
            try:
                await self.publicar_como(message, publicaciones)
            except Exception:
                self.fallos[message.id] = self.fallos.get(message.id, 0) + 1
                if self.fallos[message.id] < 3:
                    log.exception("No pude publicar; dejo el mensaje original y lo reintento en unos minutos.")
                    self.procesados.discard(message.id)
                    return None
                log.exception("No pude publicar después de 3 intentos; dejo el mensaje original como está.")
                return False

        if not await self.borrar(message):
            return False
        cuando = "" if en_vivo else f" [mensaje antiguo del {message.created_at:%d/%m/%Y}]"
        if publicaciones:
            todo = [a for p in publicaciones for a in p.archivos]
            log.info("%s: mensaje cambiado por %s ✓%s", quien, describir(todo), cuando)
        else:
            log.info("%s: mensaje borrado (no tenía imágenes, GIFs ni videos) ✓%s", quien, cuando)
            if en_vivo:
                motivo = ("No pude sacar imágenes, GIFs ni videos de ese link (no tiene, la página no lo permite "
                          "o el video es demasiado largo). ") if links else ""
                especiales = [self.motivos.pop(u) for u in list(self.motivos) if any(u.split("/status/")[-1] in l for l in links)]
                if especiales:
                    motivo = "No pude sacar el contenido de ese link: " + especiales[0]
                await self.avisar(message, motivo)
        return True

    async def borrar(self, message: discord.Message) -> bool:
        try:
            await message.delete()
            return True
        except discord.NotFound:
            return True  # ya estaba borrado
        except discord.Forbidden:
            log.warning("No tengo permiso de 'Gestionar mensajes' en #%s", message.channel)
            return False

    def es_imagen_permitida(self, a: discord.Attachment) -> bool:
        """Archivos subidos: solo imágenes. Los GIFs y videos solo se aceptan por link."""
        tipo = (a.content_type or "").lower()
        nombre = a.filename.lower()
        es_gif = tipo == "image/gif" or nombre.endswith(".gif")
        if es_gif and not PERMITIR_GIFS_SUBIDOS:
            return False
        if tipo:
            return tipo.startswith("image/")
        return nombre.endswith(EXT_IMAGEN)

    # ------------------------------------------------------------ Publicar
    async def obtener_webhook(self, canal: discord.TextChannel) -> discord.Webhook:
        wh = self.webhooks.get(canal.id)
        if wh:
            return wh
        for w in await canal.webhooks():
            if w.name == NOMBRE_WEBHOOK and w.token and w.user and w.user.id == self.user.id:
                wh = w
                break
        if wh is None:
            wh = await canal.create_webhook(name=NOMBRE_WEBHOOK, reason="Publicar el arte del canal")
        self.webhooks[canal.id] = wh
        return wh

    async def publicar_como(self, message: discord.Message, publicaciones: list[Publicacion]):
        """Publica con el nombre y la foto de quien lo compartió; debajo, el autor original (OP)."""
        autor = message.author
        nombre = re.sub(r"(?i)discord|clyde", "•", autor.display_name)[:80] or "Artista"
        limite = message.guild.filesize_limit
        for pub in publicaciones:
            grupos = agrupar(pub.archivos, limite)
            for grupo in grupos:
                embed = embed_fuente(pub.fuente) if pub.fuente else None
                await self.enviar(message.channel, grupo, embed, nombre, autor.display_avatar.url)

    async def enviar(self, canal, grupo, embed, nombre, avatar):
        extra = {"embed": embed} if embed else {}
        sin_menciones = discord.AllowedMentions.none()

        def files():
            return [discord.File(io.BytesIO(datos), filename=n) for datos, n in grupo]

        try:
            wh = await self.obtener_webhook(canal)
            try:
                await wh.send(files=files(), username=nombre, avatar_url=avatar,
                              allowed_mentions=sin_menciones, **extra)
            except discord.NotFound:  # alguien borró el webhook: lo recreamos
                self.webhooks.pop(canal.id, None)
                wh = await self.obtener_webhook(canal)
                await wh.send(files=files(), username=nombre, avatar_url=avatar,
                              allowed_mentions=sin_menciones, **extra)
        except discord.Forbidden:
            # Sin permiso de "Gestionar webhooks": lo publica el propio bot.
            await canal.send(files=files(), allowed_mentions=sin_menciones, **extra)

    async def avisar(self, message: discord.Message, motivo: str = ""):
        """Le explica la regla a quien escribió: un aviso en el canal que se borra solo, y un mensaje privado."""
        ahora = time.monotonic()
        if ahora - self.ultimo_aviso.get(message.author.id, 0) < 15:
            return  # no repetir el aviso si manda varios mensajes seguidos
        self.ultimo_aviso[message.author.id] = ahora
        if AVISO_EN_CANAL:
            try:
                await message.channel.send(
                    f"{message.author.mention} {motivo}{TEXTO_REGLA}", delete_after=SEGUNDOS_AVISO,
                    allowed_mentions=discord.AllowedMentions(users=[message.author]),
                )
            except discord.HTTPException as e:
                log.warning("No pude poner el aviso en el canal: %s", e)
        if AVISAR_POR_MD:
            try:
                await message.author.send(f"Tu mensaje en **#{message.channel.name}** se eliminó. {motivo}{TEXTO_REGLA}")
            except discord.HTTPException:
                log.info("No pude mandarle mensaje privado a %s (tiene los mensajes directos cerrados).",
                         message.author.display_name)

    # ------------------------------------------------------------ Internet
    async def get_texto(self, url: str, ua: str) -> tuple[str, str] | None:
        try:
            async with self.http_session.get(url, headers={"User-Agent": ua}, allow_redirects=True) as r:
                if r.status != 200:
                    return None
                return (await r.text(errors="ignore")), str(r.url)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None

    async def get_json(self, url: str) -> dict | None:
        try:
            async with self.http_session.get(url, headers={"User-Agent": UA_NAVEGADOR}) as r:
                if r.status != 200:
                    return None
                return await r.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return None

    async def descargar(self, urls: list[str], destino: Path, maximo: int,
                        referer: str | None = None) -> tuple[Path, str] | None:
        """Baja el primer link que funcione y no pase de `maximo` bytes. Devuelve (archivo, tipo real)."""
        cabeceras = {"User-Agent": UA_NAVEGADOR}
        if referer:
            cabeceras["Referer"] = referer
        espera = aiohttp.ClientTimeout(total=300, sock_read=60)
        for url in urls:
            try:
                async with self.http_session.get(url, headers=cabeceras, timeout=espera) as r:
                    if r.status != 200 or (r.content_length or 0) > maximo:
                        continue
                    tamano, demasiado, cabecera = 0, False, b""
                    with open(destino, "wb") as f:
                        async for trozo in r.content.iter_chunked(262144):
                            if not cabecera:
                                cabecera = trozo[:16]
                            tamano += len(trozo)
                            if tamano > maximo:
                                demasiado = True
                                break
                            f.write(trozo)
                    if demasiado or tamano < 512:
                        continue
                    tipo = tipo_por_bytes(cabecera) or r.headers.get("Content-Type", "").split(";")[0].strip().lower()
                    return destino, tipo
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                continue
        return None

    # ------------------------------------------------------------ Link → publicación
    async def publicacion_de_link(self, url: str, limite: int) -> Publicacion | None:
        medios, fuente = await self.medios_de_link(url)
        if not medios:
            return None
        animados = [m for m in medios if m.tipo in ("video", "gif") and not m.ytdlp]
        if len(animados) == 1 and fuente and fuente.url and fuente.url != animados[0].url:
            animados[0].pagina = fuente.url  # si el link directo falla, yt-dlp lo intenta desde la publicación
        archivos = []
        for medio in medios:
            try:
                a = await self.preparar(medio, limite, len(archivos) + 1, fuente.url if fuente else None)
            except Exception:
                log.exception("No pude preparar %s", medio.url)
                a = None
            if a:
                archivos.append(a)
        return Publicacion(archivos, fuente if MOSTRAR_AUTOR_ORIGINAL else None)

    async def preparar(self, medio: Medio, limite: int, n: int, referer: str | None) -> tuple[bytes, str] | None:
        """Baja un medio y lo deja en su formato correcto y dentro del límite:
        imágenes → .jpg/.png, GIFs → .gif de verdad, videos → .mp4 (H.264 + AAC)."""
        with tempfile.TemporaryDirectory(prefix="solo-arte-") as tmp:
            carpeta = Path(tmp)

            if medio.tipo == "imagen":
                urls = [medio.url] + [u for _, u in medio.variantes if u != medio.url]
                if "pbs.twimg.com/media/" in medio.url:  # mejor calidad de Twitter primero
                    base = medio.url.split("?")[0]
                    urls = [base + "?name=orig", base + "?name=4096x4096", base + "?name=large", medio.url]
                res = await self.descargar(urls, carpeta / "entrada", max(limite, 40 * 1048576), referer)
                if not res:
                    return None
                ruta, tipo = res
                if tipo == "image/gif":
                    return await self.gif_final(ruta, limite, carpeta, n)
                if tipo.startswith("video/"):  # algunas páginas ponen un video como "imagen"
                    return await self.video_final(ruta, tipo, limite, None, carpeta, n)
                if not tipo.startswith("image/"):
                    return None
                if tipo in ("image/webp", "image/avif", "image/bmp") and FFMPEG:
                    async with self.turno_ffmpeg:
                        if tipo == "image/webp" and es_webp_animado(ruta):  # WebP animado → GIF
                            datos = await video_a_gif(ruta, limite, carpeta)
                            if datos:
                                return datos, f"gif_{n}.gif"
                        convertido = await imagen_a_png(ruta, limite, carpeta)
                    if convertido:
                        return convertido[0], f"imagen_{n}.{convertido[1]}"
                if ruta.stat().st_size <= limite:
                    return ruta.read_bytes(), f"imagen_{n}.{EXTENSIONES.get(tipo, 'png')}"
                if FFMPEG:  # demasiado pesada: se pasa a JPG de alta calidad
                    async with self.turno_ffmpeg:
                        convertido = await imagen_a_png(ruta, limite, carpeta)
                    if convertido:
                        return convertido[0], f"imagen_{n}.{convertido[1]}"
                return None

            res = await self.obtener_video_local(medio, carpeta, limite, referer)
            if not res:
                return None
            ruta, tipo = res

            if medio.tipo == "gif":
                if tipo == "image/gif":
                    return await self.gif_final(ruta, limite, carpeta, n)
                if not FFMPEG:
                    log.warning("Sin ffmpeg no puedo convertir este GIF a .gif; se omite.")
                    return None
                log.info("Convirtiendo GIF a formato .gif...")
                async with self.turno_ffmpeg:
                    datos = await video_a_gif(ruta, limite, carpeta)
                return (datos, f"gif_{n}.gif") if datos else None

            if tipo == "image/gif":  # era un GIF aunque la página dijera "video"
                return await self.gif_final(ruta, limite, carpeta, n)
            if not tipo.startswith("video/"):
                return None
            return await self.video_final(ruta, tipo, limite, medio.duracion, carpeta, n)

    async def gif_final(self, ruta: Path, limite: int, carpeta: Path, n: int) -> tuple[bytes, str] | None:
        """Un .gif se queda como .gif; si pesa demasiado para Discord, se achica (sigue siendo .gif)."""
        if ruta.stat().st_size <= limite:
            return ruta.read_bytes(), f"gif_{n}.gif"
        if not FFMPEG:
            return None
        log.info("El GIF pesa demasiado; achicándolo...")
        async with self.turno_ffmpeg:
            datos = await video_a_gif(ruta, limite, carpeta)
        return (datos, f"gif_{n}.gif") if datos else None

    async def obtener_video_local(self, medio: Medio, carpeta: Path, limite: int,
                                  referer: str | None) -> tuple[Path, str] | None:
        """Baja un video (o GIF): link directo, video por partes (.m3u8) y, si nada de eso funciona, yt-dlp."""
        if not medio.ytdlp:
            for url in self.elegir_variantes(medio, limite):
                if ".m3u8" in url.lower() or (medio.hls and url == medio.url):
                    res = await self.bajar_hls(url, carpeta, limite, referer)
                    if not res:
                        res = await self.hls_con_ffmpeg(url, carpeta)
                else:
                    res = await self.descargar([url], carpeta / "entrada", MAX_DESCARGA, referer)
                if res and (res[1].startswith("video/") or res[1] == "image/gif"):
                    return res
        pagina = medio.url if medio.ytdlp else medio.pagina
        if not pagina or not yt_dlp:
            return None
        if not medio.ytdlp:
            log.info("El link directo no funcionó; probando con yt-dlp desde %s", pagina[:80])
        alto = 1080
        if medio.duracion:  # no bajar más calidad de la que cabe en Discord
            kbps = limite * 8 / 1000 / medio.duracion
            alto = 1080 if kbps > 4500 else 720 if kbps > 1800 else 480 if kbps > 700 else 360
        try:
            ruta = await asyncio.wait_for(asyncio.to_thread(_ytdlp_bajar, pagina, carpeta, alto), 900)
        except Exception as e:
            log.info("yt-dlp no pudo bajar %s: %s", pagina[:80], texto_error(e))
            return None
        if not ruta:
            return None
        with open(ruta, "rb") as f:
            return ruta, tipo_por_bytes(f.read(16)) or "video/mp4"

    async def bajar_hls(self, url: str, carpeta: Path, limite: int,
                        referer: str | None) -> tuple[Path, str] | None:
        """Videos "por partes" (.m3u8, como los de Bluesky): el bot baja las partes y ffmpeg las une."""
        if not FFMPEG:
            return None
        res = await self.get_texto(url, UA_NAVEGADOR)
        if not res or "#EXTM3U" not in res[0]:
            return None
        lista, base = res
        audio = None
        if "#EXT-X-STREAM-INF" in lista:  # lista de calidades: se elige la mejor que quepa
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
                if elegida is None:
                    elegida = (r, grupo)  # la mejor, por si ninguna cabe (se comprime después)
                dur = sum(float(x) for x in re.findall(r"#EXTINF:\s*([\d.]+)", r[0]))
                if bw and dur and bw * dur / 8 * 1.05 <= limite:
                    elegida = (r, grupo)
                    break
            if not elegida:
                return None
            (lista, base), grupo = elegida
            if grupo and audios.get(grupo):
                audio = audios[grupo][0]
        video = await self.bajar_partes(lista, base, carpeta / "video.part", referer)
        if not video:
            return None
        pista_audio = None
        if audio:
            r = await self.get_texto(audio, UA_NAVEGADOR)
            pista_audio = await self.bajar_partes(r[0], r[1], carpeta / "audio.part", referer) if r else None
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
                uri = atributos_m3u8(linea).get("URI")
                if uri:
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

    async def video_final(self, ruta: Path, tipo: str, limite: int, duracion: float | None,
                          carpeta: Path, n: int) -> tuple[bytes, str] | None:
        """Deja el video como .mp4 compatible con cualquier dispositivo y que quepa en Discord."""
        if FFMPEG:
            compatible = await es_mp4_compatible(ruta, tipo)
        else:
            compatible = tipo == "video/mp4"
        if compatible and ruta.stat().st_size <= limite:
            return ruta.read_bytes(), f"video_{n}.mp4"
        if not FFMPEG:
            log.warning("No hay ffmpeg para convertir este video; se omite.")
            return None
        log.info("Convirtiendo video a MP4 compatible (máx. %d MB)...", limite // 1048576)
        async with self.turno_ffmpeg:
            datos = await convertir_video(ruta, limite, duracion, carpeta)
        return (datos, f"video_{n}.mp4") if datos else None

    @staticmethod
    def elegir_variantes(medio: Medio, limite: int) -> list[str]:
        """De las calidades disponibles, primero la mejor que quepa sin comprimir."""
        variantes = sorted({v for v in medio.variantes if v[1]}, reverse=True)
        if not variantes or not medio.duracion:
            return [medio.url] + [u for _, u in variantes if u != medio.url]
        caben = [u for b, u in variantes if b and b * medio.duracion / 8 * 1.1 <= limite]
        resto = [u for _, u in variantes if u not in caben]
        return list(dict.fromkeys(caben + [medio.url] + resto))

    async def medios_de_link(self, url: str) -> tuple[list[Medio], Fuente | None]:
        host = host_de(url)
        if es_de(host, DOMINIOS_BLOQUEADOS):
            return [], None
        ruta = urlparse(url).path
        r = ruta.lower()

        if es_de(host, DOMINIOS_DISCORD_CDN):  # archivos subidos a Discord sí; links a canales/invitaciones no
            if r.endswith(EXT_VIDEO):
                return [Medio(url, "video")], None
            if r.endswith(".gif"):
                return [Medio(url, "gif")], None
            if r.endswith(EXT_IMAGEN):
                return [Medio(url, "imagen")], None
            return [], None

        if es_de(host, DOMINIOS_TWITTER):
            m = re.search(r"/(?:([^/]+)/)?status(?:es)?/(\d+)", ruta)
            return await self.de_twitter(m.group(2), m.group(1) or "i") if m else ([], None)

        if es_de(host, DOMINIOS_TIKTOK):
            return await self.de_tiktok(url)

        if es_de(host, DOMINIOS_INSTAGRAM):
            if ruta.startswith("/share/"):  # links cortos de "compartir": seguir la redirección
                res = await self.get_texto(url, UA_NAVEGADOR)
                if res:
                    ruta = urlparse(res[1]).path
            m = re.search(r"/(p|reels?|tv)/([A-Za-z0-9_-]+)", ruta)
            return await self.de_instagram(m.group(2), m.group(1)) if m else ([], None)

        if es_de(host, ("bsky.app",)):
            return await self.de_bluesky(url)

        if es_de(host, ("pixiv.net",)):
            m = re.search(r"/artworks/(\d+)", ruta)
            if m:  # phixiv da la imagen completa (pixiv solo da una miniatura)
                medios, fuente = await self.de_pagina(f"https://www.phixiv.net/artworks/{m.group(1)}", usar_ytdlp=False)
                if medios:
                    fuente = fuente or Fuente(url, "pixiv")
                    fuente.url, fuente.sitio = f"https://www.pixiv.net/artworks/{m.group(1)}", "pixiv"
                    return medios, fuente

        fuente_directa = Fuente(url, nombre_sitio(host))
        if r.endswith(".gifv"):  # Imgur: el "gifv" es un video
            return [Medio(url[: -len(".gifv")] + ".mp4", "gif")], fuente_directa
        if r.endswith(EXT_VIDEO):
            return [Medio(url, "video")], fuente_directa
        if r.endswith(".gif"):
            return [Medio(url, "gif")], fuente_directa
        if r.endswith(EXT_IMAGEN):
            return [Medio(url, "imagen")], fuente_directa
        if r.endswith(".m3u8"):
            return [Medio(url, "video", hls=True)], fuente_directa

        dedicado = False
        if yt_dlp:  # YouTube (también Shorts), Vimeo, Twitch, Reddit, Tumblr, Facebook... → yt-dlp primero
            try:
                dedicado = await asyncio.to_thread(_ytdlp_dedicado, url)
            except Exception:
                dedicado = False
            if dedicado:
                medios, fuente = await self.de_ytdlp(url)
                if medios:
                    return medios, fuente
        if VISTA_PREVIA_GENERICA:
            return await self.de_pagina(url, usar_ytdlp=not dedicado)
        return [], None

    async def de_ytdlp(self, url: str) -> tuple[list[Medio], Fuente | None]:
        """Último recurso para videos: yt-dlp entiende cientos de páginas."""
        if not yt_dlp:
            return [], None
        try:
            info = await asyncio.wait_for(asyncio.to_thread(_ytdlp_info, url), 120)
        except Exception as e:
            log.info("yt-dlp no encontró video en %s: %s", url[:80], texto_error(e))
            return [], None
        if not info:
            return [], None
        formatos = info.get("formats") or [info]
        imagen = ("jpg", "jpeg", "png", "webp", "gif", "avif")
        es_video = (any((f.get("vcodec") or "none") != "none" and f.get("ext") not in imagen for f in formatos)
                    or bool(info.get("duration")))
        if not es_video:
            return [], None
        duracion = info.get("duration")
        if duracion and duracion > MAX_SEGUNDOS_VIDEO:
            log.info("El video de %s dura %d min; es demasiado largo, se omite.", url[:80], duracion // 60)
            return [], None
        pagina = info.get("webpage_url") or url
        uid = str(info.get("uploader_id") or "").lstrip("@")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,30}", uid) or uid.isdigit() or re.fullmatch(r"UC[\w-]{22}", uid):
            uid = None
        enlace = url if "/shorts/" in url else pagina  # un Short se abre como Short
        fuente = Fuente(enlace, nombre_sitio(host_de(pagina), info.get("extractor_key")),
                        nombre=info.get("uploader") or info.get("channel") or info.get("creator"), usuario=uid)
        return [Medio(pagina, "video", duracion, ytdlp=True)], fuente

    async def de_bluesky(self, url: str) -> tuple[list[Medio], Fuente | None]:
        """Bluesky: imágenes en tamaño completo, videos y GIFs, con el autor. Funciona también con
        cuentas que se ocultan a quien no inició sesión (se lee el post directo de su servidor)."""
        m = re.search(r"/profile/([^/]+)/post/([A-Za-z0-9]+)", urlparse(url).path)
        if not m:
            return [], None  # un perfil u otra página: no hay arte que sacar
        actor, rkey = m.groups()
        api = "https://public.api.bsky.app/xrpc"
        did = actor
        if not actor.startswith("did:"):
            r = await self.get_json(f"{api}/com.atproto.identity.resolveHandle?handle={quote(actor)}")
            did = (r or {}).get("did")
            if not did:
                r = await self.get_json(f"https://bsky.social/xrpc/com.atproto.identity.resolveHandle?handle={quote(actor)}")
                did = (r or {}).get("did")
        if not did:
            return await self.de_ytdlp(url)

        def video_url(cid: str) -> str:
            return f"https://video.bsky.app/watch/{quote(did, safe='')}/{cid}/playlist.m3u8"

        def imagen(fullsize: str) -> Medio:
            """La imagen original tal como la subió el artista (el CDN de Bluesky la recomprime mucho)."""
            m = re.search(r"/img/[^/]+/plain/(did:[^/]+)/([a-z0-9]+)", fullsize)
            if not m:
                return Medio(fullsize, "imagen")
            d, cid = m.groups()
            return Medio(f"https://bsky.social/xrpc/com.atproto.sync.getBlob?did={quote(d)}&cid={cid}", "imagen",
                         variantes=[(0, f"https://cdn.bsky.app/img/feed_fullsize/plain/{d}/{cid}@jpeg")])

        def externo(embed: dict) -> list[Medio]:  # GIFs puestos como link (p. ej. de Tenor)
            uri = ((embed.get("external") or {}).get("uri") or "")
            ruta = urlparse(uri).path.lower()
            if ruta.endswith(".gif") or ruta.endswith(".gifv"):
                return [Medio(uri, "gif")]
            if ruta.endswith(EXT_VIDEO):
                return [Medio(uri, "video")]
            return []

        def leer_vista(embed: dict) -> list[Medio]:
            if isinstance(embed.get("media"), dict):  # post que cita otro post y además tiene imágenes/video
                embed = embed["media"]
            medios = []
            # "images" (hasta 4 fotos), "items" (galería de hasta 10, con fotos y videos) o un solo video
            for it in [*(embed.get("images") or []), *(embed.get("items") or []), embed]:
                if not isinstance(it, dict):
                    continue
                if it.get("playlist"):
                    medios.append(Medio(it["playlist"], "gif" if it.get("presentation") == "gif" else "video", hls=True))
                elif it.get("fullsize") and it is not embed:
                    medios.append(imagen(it["fullsize"]))
            return medios or externo(embed)

        # 1) La API pública de Bluesky
        at_uri = quote(f"at://{did}/app.bsky.feed.post/{rkey}", safe="")
        data = await self.get_json(f"{api}/app.bsky.feed.getPosts?uris={at_uri}")
        posts = (data or {}).get("posts") or []
        if posts:
            post = posts[0]
            autor = post.get("author") or {}
            fuente = Fuente(f"https://bsky.app/profile/{autor.get('handle') or actor}/post/{rkey}", "Bluesky",
                            nombre=autor.get("displayName") or None, usuario=autor.get("handle"), avatar=autor.get("avatar"))
            medios = leer_vista(post.get("embed") or {})
            citado = (post.get("embed") or {}).get("record") or {}
            citado = citado.get("record", citado) if isinstance(citado, dict) else {}
            if not medios and isinstance(citado, dict) and citado.get("embeds"):  # cita un post que tiene el arte
                medios = leer_vista(citado["embeds"][0] or {})
                a = citado.get("author") or {}
                if medios and a.get("handle"):
                    rk = str(citado.get("uri", "")).rsplit("/", 1)[-1]
                    fuente = Fuente(f"https://bsky.app/profile/{a['handle']}/post/{rk}", "Bluesky",
                                    nombre=a.get("displayName") or None, usuario=a.get("handle"), avatar=a.get("avatar"))
            if medios:
                return medios, fuente

        # 2) Directo del servidor de la cuenta (sirve aunque la API no muestre el post)
        if did.startswith("did:plc:"):
            doc = await self.get_json(f"https://plc.directory/{did}")
        else:
            doc = await self.get_json(f"https://{did.removeprefix('did:web:')}/.well-known/did.json")
        pds = next((sv.get("serviceEndpoint") for sv in (doc or {}).get("service") or []
                    if str(sv.get("id", "")).endswith("#atproto_pds")), None)
        handle = next((a[5:] for a in (doc or {}).get("alsoKnownAs") or [] if a.startswith("at://")), None)
        if pds:
            base = f"{pds.rstrip('/')}/xrpc/com.atproto.repo.getRecord?repo={quote(did)}"
            rec = await self.get_json(f"{base}&collection=app.bsky.feed.post&rkey={rkey}")
            perfil = ((await self.get_json(f"{base}&collection=app.bsky.actor.profile&rkey=self")) or {}).get("value") or {}

            def blob(b) -> str | None:
                return ((b or {}).get("ref") or {}).get("$link") if isinstance(b, dict) else None

            def original(cid: str) -> str:
                return f"{pds.rstrip('/')}/xrpc/com.atproto.sync.getBlob?did={quote(did)}&cid={cid}"

            embed = ((rec or {}).get("value") or {}).get("embed") or {}
            if isinstance(embed.get("media"), dict):
                embed = embed["media"]
            medios = []
            for it in [*(embed.get("images") or []), *(embed.get("items") or []), embed]:
                if not isinstance(it, dict):
                    continue
                cid = blob(it.get("image"))
                if cid and it is not embed:
                    medios.append(Medio(original(cid), "imagen",
                                        variantes=[(0, f"https://cdn.bsky.app/img/feed_fullsize/plain/{did}/{cid}@jpeg")]))
                cid = blob(it.get("video"))
                if cid:
                    medios.append(Medio(video_url(cid), "gif" if it.get("presentation") == "gif" else "video",
                                        hls=True, variantes=[(0, original(cid))]))
            medios = medios or externo(embed)
            if medios:
                av = blob(perfil.get("avatar"))
                fuente = Fuente(f"https://bsky.app/profile/{handle or actor}/post/{rkey}", "Bluesky",
                                nombre=perfil.get("displayName") or None, usuario=handle or None,
                                avatar=f"https://cdn.bsky.app/img/avatar/plain/{did}/{av}@jpeg" if av else None)
                return medios, fuente

        # 3) Último recurso para videos
        medios, fuente = await self.de_ytdlp(url)
        if fuente:
            fuente.sitio = "Bluesky"
        return medios, fuente

    async def de_twitter(self, tweet_id: str, usuario: str) -> tuple[list[Medio], Fuente]:
        fuente = Fuente(f"https://x.com/{usuario}/status/{tweet_id}", "X",
                        usuario=None if usuario == "i" else usuario)

        def leer_fx(t: dict) -> tuple[list[Medio], Fuente]:
            autor = t.get("author") or {}
            f = Fuente(url=t.get("url") or f"https://x.com/{autor.get('screen_name') or usuario}/status/{t.get('id') or tweet_id}",
                       sitio="X", nombre=autor.get("name"), usuario=autor.get("screen_name"),
                       avatar=autor.get("avatar_url"))
            media = t.get("media") or {}
            items = media.get("all") or ((media.get("photos") or []) + (media.get("videos") or []))
            medios = []
            for it in items:
                tipo, u = it.get("type"), it.get("url")
                if not u:
                    continue
                if tipo == "photo":
                    medios.append(Medio(u, "imagen"))
                elif tipo in ("gif", "video"):
                    variantes = [(int(v.get("bitrate") or 0), v.get("url")) for v in (it.get("variants") or [])
                                 if v.get("url") and "mp4" in (v.get("content_type") or v.get("url"))]
                    medios.append(Medio(u, "gif" if tipo == "gif" else "video", it.get("duration"), variantes))
            return medios, f

        # 1) FxTwitter
        data = await self.get_json(f"https://api.fxtwitter.com/{usuario}/status/{tweet_id}")
        tweet = (data or {}).get("tweet") or {}
        if tweet:
            medios, fuente = leer_fx(tweet)
            if not medios and isinstance(tweet.get("quote"), dict):  # tweet que cita otro con el arte
                medios, fuente = leer_fx(tweet["quote"])
            return medios, fuente
        # 2) vxTwitter
        data = await self.get_json(f"https://api.vxtwitter.com/{usuario}/status/{tweet_id}")
        if data and (data.get("tweetURL") or data.get("media_extended") is not None):
            fuente = Fuente(
                url=data.get("tweetURL") or fuente.url, sitio="X",
                nombre=data.get("user_name") or fuente.nombre,
                usuario=data.get("user_screen_name") or fuente.usuario,
                avatar=data.get("user_profile_image_url") or fuente.avatar,
            )
            medios = []
            for it in data.get("media_extended") or []:
                tipo, u = it.get("type"), it.get("url")
                if not u:
                    continue
                if tipo == "image":
                    medios.append(Medio(u, "imagen"))
                elif tipo in ("gif", "video"):
                    ms = it.get("duration_millis")
                    medios.append(Medio(u, "gif" if tipo == "gif" else "video", ms / 1000 if ms else None))
            return medios, fuente
        # 3) Tweets +18: X solo los muestra a cuentas con sesión iniciada
        res = await self.get_texto(fuente.url, UA_DISCORD)
        tags = meta_tags(res[0]) if res else []
        adulto = "age-restricted" in (primer_meta(tags, "og:description") or "").lower()
        if tags:
            self.completar_autor(fuente, tags)
            av = primer_meta(tags, "og:image")
            fuente.avatar = av if av and "profile_images" in av else fuente.avatar
        if X_AUTH_TOKEN and yt_dlp:
            medios, f = await self.de_twitter_con_cuenta(tweet_id, fuente)
            if medios:
                return medios, f
        if adulto:
            if not X_AUTH_TOKEN:
                log.warning("Ese tweet es +18: X solo lo muestra a cuentas con sesión iniciada. Para que el bot pueda "
                            "convertirlos, pon X_AUTH_TOKEN en el archivo .env (instrucciones en el README).")
            if len(self.motivos) > 100:
                self.motivos.clear()
            self.motivos[fuente.url] = "X solo muestra ese tweet (+18) a cuentas con sesión iniciada. "
            return [], fuente
        # 4) yt-dlp (solo sirve para videos)
        medios, otra = await self.de_ytdlp(fuente.url)
        if otra:
            otra.sitio = "X"
        return medios, otra or fuente

    async def de_twitter_con_cuenta(self, tweet_id: str, fuente: Fuente) -> tuple[list[Medio], Fuente]:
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
                tipo = m.get("type")
                if tipo == "photo" and m.get("media_url_https"):
                    medios.append(Medio(m["media_url_https"], "imagen"))
                elif tipo in ("video", "animated_gif"):
                    info = m.get("video_info") or {}
                    variantes = [(int(v.get("bitrate") or 0), v["url"]) for v in info.get("variants") or []
                                 if v.get("url") and v.get("content_type") == "video/mp4"]
                    if variantes:
                        ms = info.get("duration_millis")
                        medios.append(Medio(max(variantes)[1], "gif" if tipo == "animated_gif" else "video",
                                            ms / 1000 if ms else None, variantes))
            return medios, f

        medios, f = leer(estado or {})
        if not medios and isinstance((estado or {}).get("quoted_status"), dict):  # cita a otro tweet con el arte
            medios, f = leer(estado["quoted_status"])
        return medios, f

    async def de_tiktok(self, url: str) -> tuple[list[Medio], Fuente]:
        """TikTok: video sin marca de agua, o las fotos si es un carrusel de imágenes."""
        fuente = Fuente(url, "TikTok")
        base = "https://www.tikwm.com"
        data = await self.get_json(f"{base}/api/?url={quote(url, safe='')}&hd=1")
        d = (data or {}).get("data") or {}
        if (data or {}).get("code") == 0 and isinstance(d, dict) and d:
            autor = d.get("author") or {}
            usuario, post = autor.get("unique_id"), d.get("id") or d.get("aweme_id")
            imagenes = [urljoin(base, i) for i in (d.get("images") or []) if isinstance(i, str)]
            if usuario and post:
                fuente.url = f"https://www.tiktok.com/@{usuario}/{'photo' if imagenes else 'video'}/{post}"
            fuente.nombre, fuente.usuario = autor.get("nickname"), usuario
            fuente.avatar = urljoin(base, autor["avatar"]) if autor.get("avatar") else None
            if imagenes:
                return [Medio(i, "imagen") for i in imagenes[:10]], fuente
            videos = [urljoin(base, v) for v in (d.get("play"), d.get("hdplay")) if v]
            if videos:
                return [Medio(videos[0], "video", d.get("duration") or None,
                              [(0, v) for v in videos[1:]])], fuente
        medios, otra = await self.de_ytdlp(url)  # plan B: yt-dlp
        if medios:
            if otra:
                otra.sitio = "TikTok"
            return medios, otra or fuente
        medios, otra = await self.de_pagina(url, usar_ytdlp=False)  # plan C: la vista previa de la página
        if otra and (otra.nombre or otra.usuario):
            otra.sitio = "TikTok"
            fuente = otra
        return medios, fuente

    @staticmethod
    def completar_autor(fuente: Fuente, tags):
        """Saca el nombre y la @cuenta del autor de la vista previa de la página."""
        titulo = primer_meta(tags, "og:title", "twitter:title") or ""
        descripcion = primer_meta(tags, "og:description", "description") or ""
        m = re.match(r"^\s*@?([A-Za-z0-9._]{1,30})\s*$", titulo)
        if m and not fuente.usuario and "instagram" not in titulo.lower():
            fuente.usuario = m.group(1)
        m = re.search(r"^(.{1,80}?)\s*\(@([A-Za-z0-9._-]{1,60})\)", titulo)
        if m:
            fuente.nombre = fuente.nombre or m.group(1).strip()
            fuente.usuario = fuente.usuario or m.group(2)
        m = re.search(r"^(.{1,80}?) on Instagram", titulo)
        if m and not fuente.nombre:
            fuente.nombre = m.group(1).strip()
        m = re.search(r"comments? - ([A-Za-z0-9._]{1,30}) on ", descripcion)
        if m and not fuente.usuario:
            fuente.usuario = m.group(1)
        creador = primer_meta(tags, "twitter:creator")
        if creador and creador.startswith("@") and not fuente.usuario:
            fuente.usuario = creador[1:]
        autor = primer_meta(tags, "author", "article:author")
        if autor and not autor.startswith("http") and not fuente.nombre:
            fuente.nombre = autor[:80]

    async def de_instagram(self, codigo: str, tipo: str) -> tuple[list[Medio], Fuente]:
        tipo = "reel" if tipo.startswith("reel") else tipo
        fuente = Fuente(f"https://www.instagram.com/{tipo}/{codigo}/", "Instagram")
        for espejo in ESPEJOS_INSTAGRAM:
            res = await self.get_texto(f"https://www.{espejo}/{tipo}/{codigo}/", UA_DISCORD)
            if not res:
                continue
            html, final = res
            tags = meta_tags(html)
            self.completar_autor(fuente, tags)
            videos = urls_meta(tags, final, "og:video:secure_url", "og:video:url", "og:video")
            imgs = [i for i in urls_meta(tags, final, "og:image", "twitter:image") if "/rsrc.php" not in i]
            if videos:
                return [Medio(videos[0], "video")], fuente
            if imgs:
                return [Medio(imgs[0], "imagen")], fuente
        # Último intento: la propia vista previa de Instagram
        res = await self.get_texto(fuente.url, UA_FACEBOOK)
        if res:
            tags = meta_tags(res[0])
            self.completar_autor(fuente, tags)
            videos = [v for v in urls_meta(tags, res[1], "og:video:secure_url", "og:video") if "cdninstagram" in v or "fbcdn" in v]
            imgs = [i for i in urls_meta(tags, res[1], "og:image") if "cdninstagram" in i or "fbcdn" in i]
            if videos:
                return [Medio(videos[0], "video")], fuente
            if imgs:
                return [Medio(imgs[0], "imagen")], fuente
        medios, otra = await self.de_ytdlp(fuente.url)  # último recurso (solo videos)
        if otra:
            otra.sitio = "Instagram"
            otra.usuario = otra.usuario or fuente.usuario
        return medios, otra or fuente

    async def de_pagina(self, url: str, usar_ytdlp: bool = True) -> tuple[list[Medio], Fuente | None]:
        """Cualquier otra página: usa su vista previa (la misma que usa Discord) y, para videos, yt-dlp."""
        res = await self.get_texto(url, UA_DISCORD)
        if not res:
            return await self.de_ytdlp(url) if usar_ytdlp else ([], None)
        html, final = res
        tags = meta_tags(html)
        host = host_de(final)
        fuente = Fuente(primer_meta(tags, "og:url") or url, nombre_sitio(host, primer_meta(tags, "og:site_name")))
        self.completar_autor(fuente, tags)

        tipo_video = (primer_meta(tags, "og:video:type") or "").lower()
        videos = [v for v in urls_meta(tags, final, "og:video:secure_url", "og:video:url", "og:video")
                  if tipo_video.startswith("video/") or urlparse(v).path.lower().endswith(EXT_VIDEO)]
        es_pagina_de_video = (any(k.startswith("og:video") for k, _ in tags)
                              or (primer_meta(tags, "og:type") or "").startswith("video")
                              or primer_meta(tags, "twitter:card") == "player")
        if videos:
            return [Medio(videos[0], "video")], fuente
        imgs = urls_meta(tags, final, "og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src")
        imgs = [i for i in imgs if not parece_avatar(i)]  # la foto de perfil no es el arte
        if (es_pagina_de_video or not imgs) and usar_ytdlp:
            medios, otra = await self.de_ytdlp(url)
            if medios:
                if otra and not (otra.nombre or otra.usuario):
                    otra.nombre, otra.usuario = fuente.nombre, fuente.usuario
                return medios, otra or fuente
        if es_pagina_de_video:
            return [], fuente  # es un video pero no se pudo bajar: no se pone su miniatura como si fuera arte
        return [Medio(i, "imagen") for i in imgs[:4]], fuente


# ---------------------------------------------------------------- Inicio
_candado = None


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


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s")
    if otro_bot_abierto():
        print("\n*** El bot ya está abierto en otra ventana. Ciérrala primero (solo debe haber una).\n")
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
    try:
        SoloArte().run(TOKEN, log_handler=None)
    except discord.LoginFailure:
        print("\n*** Discord dice que el token no es válido. Genera uno nuevo con 'Reset Token' aquí:\n"
              f"    {link_portal(app_id)}\n" + rehacer)
    except discord.PrivilegedIntentsRequired:
        print("\n*** Falta activar 'MESSAGE CONTENT INTENT'. Abre este link, baja hasta\n"
              "*** 'Privileged Gateway Intents', activa 'Message Content Intent' y pulsa 'Save Changes':\n\n"
              f"    {link_portal(app_id)}\n\n"
              "*** Luego cierra esta ventana y vuelve a abrir iniciar.bat\n")


if __name__ == "__main__":
    main()
