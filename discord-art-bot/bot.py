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
  * Los administradores activan un canal escribiendo /solo-arte activar dentro de él.
"""

import asyncio
import base64
import io
import json
import logging
import os
import re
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
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()

try:  # ffmpeg sirve para convertir videos de GIF a .gif de verdad y para comprimir videos grandes
    import imageio_ffmpeg

    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = shutil.which("ffmpeg")


def _si(valor: str | None, defecto: bool) -> bool:
    if valor is None or not valor.strip():
        return defecto
    return valor.strip().lower() in ("si", "sí", "yes", "y", "true", "1", "on")


# ---------------------------------------------------------------- Configuración
TOKEN = os.getenv("DISCORD_TOKEN", "").strip().strip("\"'").strip()
CANALES_ENV = {int(x) for x in re.findall(r"\d{15,}", os.getenv("CANALES_ARTE", ""))}
PERMITIR_GIFS_SUBIDOS = _si(os.getenv("PERMITIR_GIFS"), False)  # archivos .gif subidos desde la PC
VISTA_PREVIA_GENERICA = _si(os.getenv("VISTA_PREVIA_OTRAS_PAGINAS"), True)
MOSTRAR_AUTOR_ORIGINAL = _si(os.getenv("MOSTRAR_AUTOR_ORIGINAL"), True)
AVISAR_POR_MD = _si(os.getenv("AVISAR_POR_MENSAJE_DIRECTO"), True)
AVISO_EN_CANAL = _si(os.getenv("AVISO_EN_CANAL"), True)
SEGUNDOS_AVISO = int(float(os.getenv("SEGUNDOS_AVISO", "8")))
LIMPIAR_HISTORIAL = _si(os.getenv("LIMPIAR_HISTORIAL"), True)

NOMBRE_WEBHOOK = "Solo Arte"
MAX_LINKS_POR_MENSAJE = 5
MAX_ARCHIVOS_POR_ENVIO = 10  # límite de Discord
MAX_DESCARGA = 300 * 1024 * 1024  # no bajar videos de más de 300 MB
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
DOMINIOS_DISCORD_CDN = ("discordapp.com", "discordapp.net", "discord.com")

EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp")
EXT_VIDEO = (".mp4", ".webm", ".mov", ".m4v")

NOMBRES_SITIO = {
    "x.com": "X", "twitter.com": "X", "instagram.com": "Instagram", "bsky.app": "Bluesky",
    "pixiv.net": "pixiv", "tumblr.com": "Tumblr", "deviantart.com": "DeviantArt",
    "artstation.com": "ArtStation", "reddit.com": "Reddit", "furaffinity.net": "Fur Affinity",
    "tiktok.com": "TikTok", "threads.net": "Threads", "threads.com": "Threads",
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
            f"&permissions={PERMISOS_BOT}&scope=bot+applications.commands")


# ---------------------------------------------------------------- Datos
@dataclass
class Medio:
    """Algo que hay que bajar de una publicación."""
    url: str
    tipo: str  # "imagen", "gif" o "video"
    duracion: float | None = None
    variantes: list[tuple[int, str]] = field(default_factory=list)  # (bitrate, url) de un video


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
RE_COMANDO_TEXTO = re.compile(r"^\s*[/!]\s*solo-?arte\s+(activar|desactivar|estado)\s*$", re.IGNORECASE)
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
        return "image/avif" if cabecera[8:12] in (b"avif", b"avis") else "video/mp4"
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
        if nombre.startswith("gif"):
            cuenta["GIF(s)"] += 1
        elif nombre.startswith("video"):
            cuenta["video(s)"] += 1
        else:
            cuenta["imagen(es)"] += 1
    partes = [f"{n} {t}" for t, n in cuenta.items() if n]
    return ", ".join(partes) or "nada"


# ---------------------------------------------------------------- ffmpeg (GIFs y videos)
async def ejecutar_ffmpeg(*args) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        FFMPEG, "-hide_banner", *map(str, args),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await proc.communicate()
    return proc.returncode, err.decode("utf-8", "ignore")


async def info_video(ruta: Path) -> tuple[float | None, int | None]:
    """Duración (segundos) y ancho del video."""
    _, salida = await ejecutar_ffmpeg("-i", ruta)
    duracion = ancho = None
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", salida)
    if m:
        duracion = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"Video:.*?[ ,](\d{2,5})x(\d{2,5})[ ,\[]", salida)
    if m:
        ancho = int(m.group(1))
    return duracion, ancho


async def video_a_gif(entrada: Path, limite: int, carpeta: Path) -> bytes | None:
    """Convierte un video (los "GIF" de Twitter son videos) en un archivo .gif real que quepa en Discord."""
    _, ancho = await info_video(entrada)
    salida = carpeta / "salida.gif"
    for max_ancho, fps in ((640, 24), (480, 18), (360, 15), (280, 12), (220, 10)):
        w = min(max_ancho, ancho or max_ancho)
        filtro = (f"fps={fps},scale={w}:-1:flags=lanczos,split[a][b];"
                  "[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle")
        codigo, _ = await ejecutar_ffmpeg("-y", "-loglevel", "error", "-i", entrada, "-vf", filtro, "-loop", "0", salida)
        if codigo == 0 and salida.exists() and 0 < salida.stat().st_size <= limite:
            return salida.read_bytes()
    return None


async def comprimir_video(entrada: Path, limite: int, duracion: float | None, carpeta: Path) -> bytes | None:
    """Reduce un video para que quepa en el límite de Discord."""
    if not duracion:
        duracion, _ = await info_video(entrada)
    if not duracion:
        return None
    salida = carpeta / "salida.mp4"
    for factor in (0.90, 0.75, 0.6):
        total_kbps = limite * 8 / 1000 / duracion * factor
        audio_kbps = 96 if total_kbps > 600 else 64
        video_kbps = int(total_kbps - audio_kbps)
        if video_kbps < 100:
            log.info("El video dura demasiado (%.0f s) para caber en %d MB; se omite.", duracion, limite // 1048576)
            return None
        alto = 720 if video_kbps > 1800 else 480 if video_kbps > 700 else 360
        codigo, _ = await ejecutar_ffmpeg(
            "-y", "-loglevel", "error", "-i", entrada,
            "-vf", f"scale=-2:'min({alto},ih)'", "-c:v", "libx264", "-preset", "veryfast",
            "-b:v", f"{video_kbps}k", "-maxrate", f"{video_kbps}k", "-bufsize", f"{video_kbps * 2}k",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ac", "2",
            "-movflags", "+faststart", salida,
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


# ---------------------------------------------------------------- Estado guardado
def cargar_estado() -> dict:
    try:
        datos = json.loads(ARCHIVO_ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = {}
    if "revisado" not in datos:  # formato anterior: {canal: último mensaje revisado}
        datos = {"revisado": {k: v for k, v in datos.items() if str(k).isdigit()}}
    datos.setdefault("canales", [])
    datos.setdefault("desactivados", [])
    return datos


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
        self.comandos_sincronizados = False
        self.turno_ffmpeg = asyncio.Semaphore(1)  # una conversión a la vez para no saturar la PC

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=25))
        self.registrar_comandos()

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    # ------------------------------------------------------------ Canales de arte
    def canales_arte(self) -> set[int]:
        activados = {int(c) for c in self.estado["canales"]}
        desactivados = {int(c) for c in self.estado["desactivados"]}
        return (CANALES_ENV | activados) - desactivados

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

    # ------------------------------------------------------------ Comando /solo-arte
    def activar_canal(self, canal: discord.TextChannel, limpiar: bool, quien: str) -> tuple[str, bool]:
        """Marca el canal como de solo arte. Devuelve (texto de respuesta, si hay que limpiar ahora)."""
        cid = str(canal.id)
        if cid not in self.estado["canales"]:
            self.estado["canales"].append(cid)
        if cid in self.estado["desactivados"]:
            self.estado["desactivados"].remove(cid)
        if limpiar:
            self.estado["revisado"].pop(cid, None)  # revisar todo el historial
        else:  # empezar desde ahora
            self.estado["revisado"][cid] = str(discord.utils.time_snowflake(discord.utils.utcnow()))
        guardar_estado(self.estado)
        log.info("Canal #%s (%s) activado por %s", canal.name, canal.guild.name, quien)
        faltan = self.permisos_faltantes(canal)
        texto = f"✅ **#{canal.name}** ahora es un canal de solo arte."
        if faltan:
            texto += f"\n⚠️ Pero al bot le faltan estos permisos en este canal: **{', '.join(faltan)}**."
        elif limpiar:
            texto += "\n🧹 Estoy aplicando las reglas a los mensajes anteriores (los fijados no se tocan)."
        return texto, limpiar and not faltan

    def desactivar_canal(self, canal, quien: str) -> str:
        cid = str(canal.id)
        if cid in self.estado["canales"]:
            self.estado["canales"].remove(cid)
        if int(cid) in CANALES_ENV and cid not in self.estado["desactivados"]:
            self.estado["desactivados"].append(cid)
        guardar_estado(self.estado)
        log.info("Canal #%s desactivado por %s", canal.name, quien)
        return f"Listo: **#{canal.name}** ya no es de solo arte."

    def texto_estado(self, guild: discord.Guild) -> str:
        canales = [c for c in (self.get_channel(i) for i in self.canales_arte())
                   if c is not None and c.guild == guild]
        if not canales:
            return "Ningún canal de este servidor es de solo arte. Usa `/solo-arte activar` dentro del canal."
        lineas = []
        for c in canales:
            faltan = self.permisos_faltantes(c)
            lineas.append(f"• {c.mention}: " + (f"⚠️ faltan permisos: {', '.join(faltan)}" if faltan else "✅ funcionando"))
        return "Canales de solo arte:\n" + "\n".join(lineas)

    # ------------------------------------------------------------ Comando /solo-arte
    def registrar_comandos(self):
        grupo = app_commands.Group(
            name="solo-arte", description="Configurar los canales de solo arte",
            guild_only=True, default_permissions=discord.Permissions(manage_channels=True),
        )

        @grupo.command(name="activar", description="Convierte ESTE canal en un canal de solo arte")
        @app_commands.describe(limpiar_mensajes_anteriores=(
            "Aplicar también las reglas a los mensajes que ya están en el canal (los fijados no se tocan)"))
        async def activar(interaction: discord.Interaction, limpiar_mensajes_anteriores: bool = True):
            canal = interaction.channel
            if not isinstance(canal, discord.TextChannel):
                await interaction.response.send_message("Esto solo funciona en canales de texto.", ephemeral=True)
                return
            texto, limpiar_ya = self.activar_canal(canal, limpiar_mensajes_anteriores, interaction.user.display_name)
            await interaction.response.send_message(texto, ephemeral=True)
            if limpiar_ya:
                asyncio.create_task(self.limpiar_canal(canal))

        @grupo.command(name="desactivar", description="Este canal deja de ser de solo arte")
        async def desactivar(interaction: discord.Interaction):
            texto = self.desactivar_canal(interaction.channel, interaction.user.display_name)
            await interaction.response.send_message(texto, ephemeral=True)

        @grupo.command(name="estado", description="Ver qué canales de este servidor son de solo arte")
        async def estado(interaction: discord.Interaction):
            await interaction.response.send_message(self.texto_estado(interaction.guild), ephemeral=True)

        self.tree.add_command(grupo)

    async def comando_de_texto(self, message: discord.Message) -> bool:
        """Por si "/solo-arte activar" se envió como mensaje normal (sin elegir el comando de la lista)."""
        if message.guild is None or message.author.bot or message.webhook_id:
            return False
        m = RE_COMANDO_TEXTO.match(message.content or "")
        if not m or not isinstance(message.channel, discord.TextChannel) or not isinstance(message.author, discord.Member):
            return False
        if not message.channel.permissions_for(message.author).manage_channels:
            return False  # no es admin: se trata como un mensaje cualquiera
        accion, canal = m.group(1).lower(), message.channel
        limpiar_ya = False
        if accion == "activar":
            texto, limpiar_ya = self.activar_canal(canal, True, message.author.display_name)
        elif accion == "desactivar":
            texto = self.desactivar_canal(canal, message.author.display_name)
        else:
            texto = self.texto_estado(message.guild)
        self.procesados.add(message.id)
        await self.borrar(message)
        try:
            await canal.send(texto + "\n-# (este aviso se borra solo)", delete_after=20,
                             allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            log.warning("No pude responder en #%s: %s", canal.name, e)
        if limpiar_ya:
            asyncio.create_task(self.limpiar_canal(canal))
        return True

    async def sincronizar_comandos(self, guild: discord.Guild):
        self.tree.copy_global_to(guild=guild)
        try:
            await self.tree.sync(guild=guild)
        except discord.Forbidden:
            print(f"\n*** Para usar /solo-arte en el servidor '{guild.name}', abre este link y vuelve a autorizar el bot\n"
                  f"*** (no hace falta sacarlo del servidor):\n    {link_invitacion(str(self.user.id))}\n")
        except discord.HTTPException as e:
            log.warning("No pude registrar /solo-arte en %s: %s", guild.name, e)

    # ------------------------------------------------------------ Arranque
    async def on_ready(self):
        log.info("Conectado como %s", self.user)
        if not self.comandos_sincronizados:
            self.comandos_sincronizados = True
            for guild in self.guilds:
                await self.sincronizar_comandos(guild)

        canales = self.canales_arte()
        for cid in canales:
            canal = self.get_channel(cid)
            if canal is None:
                if self.get_guild(cid):
                    print(f"\n*** {cid} es el ID de un SERVIDOR, no de un canal. Mejor escribe /solo-arte activar\n"
                          "*** dentro del canal que quieras.\n")
                else:
                    print(f"\n*** No encuentro el canal {cid}: o el ID está mal copiado (¿le falta un número?),\n"
                          "*** o el bot no está en ese servidor. Para agregarlo usa este link:\n"
                          f"    {link_invitacion(str(self.user.id))}\n")
                continue
            faltan = self.permisos_faltantes(canal)
            if faltan:
                log.warning("En #%s (%s) al bot le faltan permisos: %s", canal.name, canal.guild.name, ", ".join(faltan))
            else:
                log.info("Vigilando #%s (%s) — todo listo.", canal.name, canal.guild.name)

        if not FFMPEG:
            log.warning("No encontré ffmpeg: los GIFs de Twitter y los videos grandes no se podrán convertir.")
        print("\n  Para activar otro canal: escribe  /solo-arte activar  dentro de ese canal (hay que ser admin).")
        print(f"  Para agregar el bot a otro servidor: {link_invitacion(str(self.user.id))}")
        print("\n  Escribe algo en un canal de arte para probar: cada mensaje que revise el bot aparecerá aquí abajo.\n")
        if LIMPIAR_HISTORIAL:
            asyncio.create_task(self.limpiar_historial())

    async def on_guild_join(self, guild: discord.Guild):
        log.info("El bot entró al servidor '%s'. Escribe /solo-arte activar en el canal de arte de ese servidor.", guild.name)
        await self.sincronizar_comandos(guild)

    async def on_disconnect(self):
        log.warning("Se perdió la conexión con Discord. Reintentando...")

    async def on_resumed(self):
        log.info("Conexión recuperada.")

    # ------------------------------------------------------------ Limpieza de mensajes anteriores
    async def limpiar_historial(self):
        """Aplica las reglas a los mensajes enviados antes (o mientras el bot estaba apagado)."""
        for cid in self.canales_arte():
            canal = self.get_channel(cid)
            if isinstance(canal, discord.TextChannel) and not self.permisos_faltantes(canal):
                await self.limpiar_canal(canal)

    async def limpiar_canal(self, canal: discord.TextChannel):
        if canal.id in self.limpiando:
            return
        self.limpiando.add(canal.id)
        try:
            cid = str(canal.id)
            desde = self.estado["revisado"].get(cid)
            log.info("Revisando los mensajes anteriores de #%s%s...", canal.name,
                     "" if desde else " (primera vez: todo el historial, puede tardar)")
            revisados = arreglados = 0
            despues = discord.Object(id=int(desde)) if desde else None
            async for m in canal.history(limit=None, after=despues, oldest_first=True):
                if not self.es_canal_arte(canal.id):
                    break  # lo desactivaron mientras tanto
                revisados += 1
                try:
                    if await self.revisar(m, en_vivo=False):
                        arreglados += 1
                except Exception:
                    log.exception("Error revisando un mensaje antiguo de %s", m.author)
                self.estado["revisado"][cid] = str(m.id)
                if revisados % 25 == 0:
                    guardar_estado(self.estado)
            guardar_estado(self.estado)
            log.info("Limpieza de #%s terminada: %d mensaje(s) revisados, %d arreglado(s) ✓",
                     canal.name, revisados, arreglados)
        except discord.HTTPException as e:
            log.warning("No pude leer el historial de #%s: %s", canal.name, e)
        finally:
            self.limpiando.discard(canal.id)

    def es_canal_arte(self, cid: int) -> bool:
        return cid in self.canales_arte()

    # ------------------------------------------------------------ Eventos
    async def on_message(self, message: discord.Message):
        try:
            if await self.comando_de_texto(message):
                return
        except Exception:
            log.exception("Error con el comando de texto")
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
    async def revisar(self, message: discord.Message, en_vivo: bool = True) -> bool:
        """Aplica las reglas a un mensaje. Devuelve True si lo cambió o lo borró."""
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
        for url in extraer_urls(texto):
            try:
                pub = await self.publicacion_de_link(url, limite)
                log.info("%s: link %s → %s", quien, url[:80], describir(pub.archivos) if pub else "nada")
                if pub and pub.archivos:
                    publicaciones.append(pub)
            except Exception:
                log.exception("Error procesando el link %s", url)

        if publicaciones:
            try:
                await self.publicar_como(message, publicaciones)
            except Exception:
                log.exception("No pude publicar; dejo el mensaje original.")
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
                await self.avisar(message)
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

    async def avisar(self, message: discord.Message):
        """Le explica la regla a quien escribió: un aviso en el canal que se borra solo, y un mensaje privado."""
        ahora = time.monotonic()
        if ahora - self.ultimo_aviso.get(message.author.id, 0) < 15:
            return  # no repetir el aviso si manda varios mensajes seguidos
        self.ultimo_aviso[message.author.id] = ahora
        if AVISO_EN_CANAL:
            try:
                await message.channel.send(
                    f"{message.author.mention} {TEXTO_REGLA}", delete_after=SEGUNDOS_AVISO,
                    allowed_mentions=discord.AllowedMentions(users=[message.author]),
                )
            except discord.HTTPException as e:
                log.warning("No pude poner el aviso en el canal: %s", e)
        if AVISAR_POR_MD:
            try:
                await message.author.send(f"Tu mensaje en **#{message.channel.name}** se eliminó. {TEXTO_REGLA}")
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
        """Baja un medio y lo deja en su formato correcto (imagen, .gif o .mp4) y dentro del límite."""
        with tempfile.TemporaryDirectory(prefix="solo-arte-") as tmp:
            carpeta = Path(tmp)
            entrada = carpeta / "entrada"

            if medio.tipo == "imagen":
                urls = [medio.url]
                if "pbs.twimg.com/media/" in medio.url:  # mejor calidad de Twitter primero
                    base = medio.url.split("?")[0]
                    urls = [base + "?name=orig", base + "?name=4096x4096", base + "?name=large", medio.url]
                res = await self.descargar(urls, entrada, max(limite, 40 * 1048576), referer)
                if not res:
                    return None
                ruta, tipo = res
                if tipo == "image/gif":
                    return (ruta.read_bytes(), f"gif_{n}.gif") if ruta.stat().st_size <= limite else None
                if tipo.startswith("video/"):  # algunas páginas ponen un video como "imagen"
                    medio = Medio(medio.url, "video")
                elif not tipo.startswith("image/"):
                    return None
                elif tipo in ("image/webp", "image/avif", "image/bmp") and FFMPEG:
                    async with self.turno_ffmpeg:
                        convertido = await imagen_a_png(ruta, limite, carpeta)
                    if convertido:
                        return convertido[0], f"imagen_{n}.{convertido[1]}"
                    # (p. ej. un WebP animado): se sube tal cual si cabe
                    if ruta.stat().st_size <= limite:
                        return ruta.read_bytes(), f"imagen_{n}.{EXTENSIONES.get(tipo, 'webp')}"
                    return None
                else:
                    if ruta.stat().st_size > limite:
                        return None
                    return ruta.read_bytes(), f"imagen_{n}.{EXTENSIONES.get(tipo, 'png')}"

            if medio.tipo == "gif":
                res = await self.descargar([medio.url], entrada, MAX_DESCARGA, referer)
                if not res:
                    return None
                ruta, tipo = res
                if tipo == "image/gif" and ruta.stat().st_size <= limite:
                    return ruta.read_bytes(), f"gif_{n}.gif"
                if not FFMPEG:
                    log.warning("Sin ffmpeg no puedo convertir este GIF a .gif; se omite.")
                    return None
                log.info("Convirtiendo GIF a formato .gif...")
                async with self.turno_ffmpeg:
                    datos = await video_a_gif(ruta, limite, carpeta)
                return (datos, f"gif_{n}.gif") if datos else None

            # Video
            urls = self.elegir_variantes(medio, limite)
            res = await self.descargar(urls, entrada, MAX_DESCARGA, referer)
            if not res:
                return None
            ruta, tipo = res
            if not tipo.startswith("video/"):
                return None
            if ruta.stat().st_size <= limite:
                return ruta.read_bytes(), f"video_{n}.{EXTENSIONES.get(tipo, 'mp4')}"
            if not FFMPEG:
                log.warning("El video pesa más de lo que permite el servidor y no hay ffmpeg para comprimirlo.")
                return None
            log.info("Comprimiendo video para que quepa en %d MB...", limite // 1048576)
            async with self.turno_ffmpeg:
                datos = await comprimir_video(ruta, limite, medio.duracion, carpeta)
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

        fuente_directa = None if es_de(host, DOMINIOS_DISCORD_CDN) else Fuente(url, nombre_sitio(host))
        if ruta.lower().endswith(EXT_VIDEO):
            return [Medio(url, "video")], fuente_directa
        if ruta.lower().endswith(".gif"):
            return [Medio(url, "gif")], fuente_directa
        if ruta.lower().endswith(EXT_IMAGEN):
            return [Medio(url, "imagen")], fuente_directa

        if VISTA_PREVIA_GENERICA:
            return await self.de_pagina(url)
        return [], None

    async def de_twitter(self, tweet_id: str, usuario: str) -> tuple[list[Medio], Fuente]:
        fuente = Fuente(f"https://x.com/{usuario}/status/{tweet_id}", "X",
                        usuario=None if usuario == "i" else usuario)
        # 1) FxTwitter
        data = await self.get_json(f"https://api.fxtwitter.com/{usuario}/status/{tweet_id}")
        tweet = (data or {}).get("tweet") or {}
        if tweet:
            autor = tweet.get("author") or {}
            fuente = Fuente(
                url=tweet.get("url") or f"https://x.com/{autor.get('screen_name') or usuario}/status/{tweet_id}",
                sitio="X", nombre=autor.get("name"), usuario=autor.get("screen_name") or fuente.usuario,
                avatar=autor.get("avatar_url"),
            )
            media = tweet.get("media") or {}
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
            if medios:
                return medios, fuente
        # 2) vxTwitter
        data = await self.get_json(f"https://api.vxtwitter.com/{usuario}/status/{tweet_id}")
        if data:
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
        return [], fuente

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
            video = d.get("hdplay") or d.get("play")
            if video:
                return [Medio(urljoin(base, video), "video", d.get("duration") or None)], fuente
        medios, otra = await self.de_pagina(url)  # plan B: la vista previa de la página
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
        return [], fuente

    async def de_pagina(self, url: str) -> tuple[list[Medio], Fuente | None]:
        """Cualquier otra página: usa su vista previa (la misma que usa Discord)."""
        res = await self.get_texto(url, UA_DISCORD)
        if not res:
            return [], None
        html, final = res
        tags = meta_tags(html)
        host = host_de(final)
        fuente = Fuente(primer_meta(tags, "og:url") or url, nombre_sitio(host, primer_meta(tags, "og:site_name")))
        self.completar_autor(fuente, tags)

        tipo_video = (primer_meta(tags, "og:video:type") or "").lower()
        videos = [v for v in urls_meta(tags, final, "og:video:secure_url", "og:video:url", "og:video")
                  if tipo_video.startswith("video/") or urlparse(v).path.lower().endswith(EXT_VIDEO)]
        es_pagina_de_video = (any(k.startswith("og:video") for k, _ in tags)
                              or (primer_meta(tags, "og:type") or "").startswith("video"))
        if videos:
            return [Medio(videos[0], "video")], fuente
        if es_pagina_de_video:
            return [], fuente  # video que no se puede bajar (YouTube, etc.)
        imgs = urls_meta(tags, final, "og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src")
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
