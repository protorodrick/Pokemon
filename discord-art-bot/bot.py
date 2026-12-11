"""
Bot "Solo Arte" para Discord.

En los canales configurados:
  * Los mensajes que son SOLO imágenes (subidas desde PC o celular) se quedan tal cual.
  * Los links de X/Twitter, Instagram (y otras páginas con imagen de vista previa)
    se convierten en la imagen de la publicación, sin link ni texto, y se publican
    con el nombre y la foto de perfil de quien la compartió.
  * Todo lo demás (texto, GIFs, stickers, videos, encuestas, etc.) se borra.
  * Las reacciones siguen funcionando normalmente.
"""

import asyncio
import base64
import io
import json
import logging
import os
import re
import socket
import time
from html import unescape
from pathlib import Path
from urllib.parse import urljoin, urlparse

import aiohttp
import discord
from dotenv import load_dotenv

load_dotenv()


def _si(valor: str | None, defecto: bool) -> bool:
    if valor is None or not valor.strip():
        return defecto
    return valor.strip().lower() in ("si", "sí", "yes", "y", "true", "1", "on")


# ---------------------------------------------------------------- Configuración
TOKEN = os.getenv("DISCORD_TOKEN", "").strip().strip("\"'").strip()
CANALES_ARTE = {int(x) for x in re.findall(r"\d{15,}", os.getenv("CANALES_ARTE", ""))}
PERMITIR_GIFS = _si(os.getenv("PERMITIR_GIFS"), False)
VISTA_PREVIA_GENERICA = _si(os.getenv("VISTA_PREVIA_OTRAS_PAGINAS"), True)
AVISAR_POR_MD = _si(os.getenv("AVISAR_POR_MENSAJE_DIRECTO"), True)
AVISO_EN_CANAL = _si(os.getenv("AVISO_EN_CANAL"), True)
SEGUNDOS_AVISO = int(float(os.getenv("SEGUNDOS_AVISO", "8")))
LIMPIAR_HISTORIAL = _si(os.getenv("LIMPIAR_HISTORIAL"), True)
LIMITE_BYTES = int(float(os.getenv("LIMITE_MB", "10")) * 1024 * 1024)

NOMBRE_WEBHOOK = "Solo Arte"
MAX_LINKS_POR_MENSAJE = 5
MAX_ARCHIVOS_POR_ENVIO = 10  # límite de Discord
ARCHIVO_ESTADO = Path(__file__).with_name("estado.json")  # hasta dónde se revisó cada canal
PUERTO_CANDADO = 47613  # para no abrir el bot dos veces a la vez
TEXTO_REGLA = ("En este canal solo se pueden publicar **imágenes** (desde tu PC o la galería del celular) "
               "o links de publicaciones que tengan imágenes. 🎨")

UA_NAVEGADOR = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
UA_DISCORD = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"
UA_FACEBOOK = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"

# Sitios de GIFs: nunca se convierten.
DOMINIOS_BLOQUEADOS = ("tenor.com", "giphy.com", "gfycat.com", "klipy.com")

DOMINIOS_TWITTER = (
    "twitter.com", "x.com", "fxtwitter.com", "vxtwitter.com", "fixupx.com",
    "fixvx.com", "twittpr.com", "nitter.net", "xcancel.com",
)
DOMINIOS_INSTAGRAM = (
    "instagram.com", "ddinstagram.com", "kkinstagram.com", "instagramez.com",
    "uuinstagram.com", "vxinstagram.com",
)
# Servicios que muestran la imagen de un post de Instagram (se prueban en orden).
ESPEJOS_INSTAGRAM = ("kkinstagram.com", "instagramez.com", "uuinstagram.com", "ddinstagram.com")

EXT_IMAGEN = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".bmp")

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
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&permissions={PERMISOS_BOT}&scope=bot"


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
            resultado.append((clave, atribs["content"]))
    return resultado


def imagenes_og(html: str, base: str) -> tuple[list[str], bool]:
    """Imágenes de vista previa (og:image / twitter:image) y si la página es un video."""
    tags = meta_tags(html)
    es_video = any(k in ("og:video", "og:video:url", "og:video:secure_url") for k, _ in tags) or any(
        k == "og:type" and v.startswith("video") for k, v in tags
    )
    imgs = []
    for clave in ("og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src"):
        for k, v in tags:
            if k == clave:
                u = urljoin(base, v.strip())
                if u.startswith("http") and u not in imgs:
                    imgs.append(u)
        if imgs:
            break
    return imgs, es_video


# ---------------------------------------------------------------- Bot
intents = discord.Intents.default()
intents.message_content = True  # Hay que activarlo también en el Developer Portal


class SoloArte(discord.Client):
    def __init__(self):
        super().__init__(intents=intents)
        self.http_session: aiohttp.ClientSession | None = None
        self.webhooks: dict[int, discord.Webhook] = {}
        self.procesados: set[int] = set()
        self.ultimo_aviso: dict[int, float] = {}
        self.limpiando = False

    async def setup_hook(self):
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))

    async def close(self):
        if self.http_session:
            await self.http_session.close()
        await super().close()

    async def on_ready(self):
        log.info("Conectado como %s", self.user)
        if not CANALES_ARTE:
            log.warning("No configuraste CANALES_ARTE en el archivo .env: el bot no hará nada.")
        for cid in CANALES_ARTE:
            canal = self.get_channel(cid)
            if canal is None:
                print(
                    f"\n*** No encuentro el canal {cid}. Probablemente el bot todavía no está en tu servidor.\n"
                    f"*** Abre este link, elige tu servidor y pulsa 'Autorizar':\n\n"
                    f"    {link_invitacion(str(self.user.id))}\n\n"
                    f"*** Luego cierra esta ventana y vuelve a abrir iniciar.bat\n"
                )
                continue
            p = canal.permissions_for(canal.guild.me)
            faltan = [
                nombre for nombre, ok in (
                    ("Ver canal", p.view_channel),
                    ("Enviar mensajes", p.send_messages),
                    ("Adjuntar archivos", p.attach_files),
                    ("Gestionar mensajes", p.manage_messages),
                    ("Gestionar webhooks", p.manage_webhooks),
                    ("Leer el historial de mensajes", p.read_message_history),
                ) if not ok
            ]
            if faltan:
                log.warning("En #%s al bot le faltan permisos: %s", canal.name, ", ".join(faltan))
            else:
                log.info("Vigilando #%s (%s) — todo listo.", canal.name, canal.guild.name)

        print("\n  Escribe algo en el canal de arte para probar: cada mensaje que revise el bot aparecerá aquí abajo.\n")
        if LIMPIAR_HISTORIAL and not self.limpiando:
            asyncio.create_task(self.limpiar_historial())

    # ------------------------------------------------------------ Limpieza de mensajes anteriores
    async def limpiar_historial(self):
        """Aplica las reglas a los mensajes enviados antes (o mientras el bot estaba apagado)."""
        self.limpiando = True
        try:
            estado = cargar_estado()
            for cid in CANALES_ARTE:
                canal = self.get_channel(cid)
                if canal is None:
                    continue
                desde = estado.get(str(cid))
                log.info("Revisando los mensajes anteriores de #%s%s...", canal.name,
                         "" if desde else " (primera vez: todo el historial, puede tardar)")
                revisados = arreglados = 0
                despues = discord.Object(id=int(desde)) if desde else None
                async for m in canal.history(limit=None, after=despues, oldest_first=True):
                    revisados += 1
                    try:
                        if await self.revisar(m, en_vivo=False):
                            arreglados += 1
                    except Exception:
                        log.exception("Error revisando un mensaje antiguo de %s", m.author)
                    estado[str(cid)] = str(m.id)
                    if revisados % 50 == 0:
                        guardar_estado(estado)
                guardar_estado(estado)
                log.info("Limpieza de #%s terminada: %d mensaje(s) revisados, %d arreglado(s) ✓",
                         canal.name, revisados, arreglados)
        finally:
            self.limpiando = False

    async def on_disconnect(self):
        log.warning("Se perdió la conexión con Discord. Reintentando...")

    async def on_resumed(self):
        log.info("Conexión recuperada.")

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
    async def revisar(self, message: discord.Message, en_vivo: bool = True) -> bool:
        """Aplica las reglas a un mensaje. Devuelve True si lo cambió o lo borró."""
        if message.guild is None or message.channel.id not in CANALES_ARTE:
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

        # Cada imagen se guarda como (bytes, nombre_de_archivo)
        archivos: list[tuple[bytes, str]] = []
        for a in imagenes:
            if a.size <= LIMITE_BYTES:
                try:
                    nombre = ("SPOILER_" if a.is_spoiler() else "") + a.filename.removeprefix("SPOILER_")
                    archivos.append((await a.read(), nombre))
                except discord.HTTPException:
                    pass

        for url in extraer_urls(texto):
            try:
                encontradas = await self.imagenes_de_link(url)
                antes = len(archivos)
                for img_url in encontradas:
                    datos = await self.descargar(img_url)
                    if datos:
                        contenido, ext = datos
                        archivos.append((contenido, f"imagen_{len(archivos) + 1}.{ext}"))
                log.info("%s: link %s → %d imagen(es)", quien, url[:80], len(archivos) - antes)
            except Exception:
                log.exception("Error procesando el link %s", url)

        if archivos:
            try:
                await self.publicar_como(message, archivos)
            except Exception:
                log.exception("No pude publicar las imágenes; dejo el mensaje original.")
                return False

        if not await self.borrar(message):
            return False
        cuando = "" if en_vivo else f" [mensaje antiguo del {message.created_at:%d/%m/%Y}]"
        if archivos:
            log.info("%s: mensaje cambiado por %d imagen(es) ✓%s", quien, len(archivos), cuando)
        else:
            log.info("%s: mensaje borrado (no tenía imágenes) ✓%s", quien, cuando)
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
        tipo = (a.content_type or "").lower()
        nombre = a.filename.lower()
        es_gif = tipo == "image/gif" or nombre.endswith(".gif")
        if es_gif and not PERMITIR_GIFS:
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
            wh = await canal.create_webhook(name=NOMBRE_WEBHOOK, reason="Publicar imágenes del canal de arte")
        self.webhooks[canal.id] = wh
        return wh

    async def publicar_como(self, message: discord.Message, archivos: list[tuple[bytes, str]]):
        """Publica las imágenes con el nombre y la foto de perfil de quien las compartió."""
        autor = message.author
        nombre = re.sub(r"(?i)discord|clyde", "•", autor.display_name)[:80] or "Artista"
        grupos = [archivos[i:i + MAX_ARCHIVOS_POR_ENVIO] for i in range(0, len(archivos), MAX_ARCHIVOS_POR_ENVIO)]
        sin_menciones = discord.AllowedMentions.none()

        def files(grupo):
            return [discord.File(io.BytesIO(datos), filename=n) for datos, n in grupo]

        try:
            wh = await self.obtener_webhook(message.channel)
            for grupo in grupos:
                try:
                    await wh.send(files=files(grupo), username=nombre,
                                  avatar_url=autor.display_avatar.url, allowed_mentions=sin_menciones)
                except discord.NotFound:  # alguien borró el webhook: lo recreamos
                    self.webhooks.pop(message.channel.id, None)
                    wh = await self.obtener_webhook(message.channel)
                    await wh.send(files=files(grupo), username=nombre,
                                  avatar_url=autor.display_avatar.url, allowed_mentions=sin_menciones)
        except discord.Forbidden:
            # Sin permiso de "Gestionar webhooks": lo publica el propio bot.
            for grupo in grupos:
                await message.channel.send(files=files(grupo), allowed_mentions=sin_menciones)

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

    # ------------------------------------------------------------ Links → imágenes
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

    async def imagenes_de_link(self, url: str) -> list[str]:
        host = host_de(url)
        if es_de(host, DOMINIOS_BLOQUEADOS):
            return []
        ruta = urlparse(url).path

        if es_de(host, DOMINIOS_TWITTER):
            m = re.search(r"/(?:([^/]+)/)?status(?:es)?/(\d+)", ruta)
            return await self.imagenes_twitter(m.group(2), m.group(1) or "i") if m else []

        if es_de(host, DOMINIOS_INSTAGRAM):
            if ruta.startswith("/share/"):  # links cortos de "compartir": seguir la redirección
                res = await self.get_texto(url, UA_NAVEGADOR)
                if res:
                    ruta = urlparse(res[1]).path
            m = re.search(r"/(p|reels?|tv)/([A-Za-z0-9_-]+)", ruta)
            if not m or m.group(1) != "p":
                return []  # reels/videos no tienen imagen
            return await self.imagenes_instagram(m.group(2))

        if ruta.lower().endswith(EXT_IMAGEN):  # link directo a una imagen
            return [url]

        if VISTA_PREVIA_GENERICA:
            res = await self.get_texto(url, UA_DISCORD)
            if res:
                imgs, es_video = imagenes_og(*res)
                if not es_video:
                    return imgs[:4]
        return []

    async def imagenes_twitter(self, tweet_id: str, usuario: str = "i") -> list[str]:
        # 1) FxTwitter
        data = await self.get_json(f"https://api.fxtwitter.com/{usuario}/status/{tweet_id}")
        tweet = (data or {}).get("tweet") or {}
        fotos = ((tweet.get("media") or {}).get("photos")) or []
        urls = [f.get("url") for f in fotos if f.get("url")]
        if urls:
            return urls
        # 2) vxTwitter
        data = await self.get_json(f"https://api.vxtwitter.com/Twitter/status/{tweet_id}")
        media = (data or {}).get("media_extended") or []
        return [m["url"] for m in media if m.get("type") == "image" and m.get("url")]

    async def imagenes_instagram(self, codigo: str) -> list[str]:
        for espejo in ESPEJOS_INSTAGRAM:
            res = await self.get_texto(f"https://www.{espejo}/p/{codigo}/", UA_DISCORD)
            if res:
                imgs, es_video = imagenes_og(*res)
                imgs = [i for i in imgs if "/rsrc.php" not in i]
                if es_video and not imgs:
                    return []
                if imgs:
                    return imgs[:1]
        # Último intento: la propia vista previa de Instagram
        res = await self.get_texto(f"https://www.instagram.com/p/{codigo}/", UA_FACEBOOK)
        if res:
            imgs, _ = imagenes_og(*res)
            return [i for i in imgs if "cdninstagram" in i or "fbcdn" in i][:1]
        return []

    async def descargar(self, url: str) -> tuple[bytes, str] | None:
        candidatos = [url]
        if "pbs.twimg.com/media/" in url:  # pedir la mejor calidad de Twitter
            base = url.split("?")[0]
            candidatos = [base + "?name=orig", base + "?name=large", url]
        for u in candidatos:
            try:
                async with self.http_session.get(u, headers={"User-Agent": UA_NAVEGADOR}) as r:
                    tipo = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
                    if r.status != 200 or not tipo.startswith("image/"):
                        continue
                    if tipo == "image/gif" and not PERMITIR_GIFS:
                        return None
                    if (r.content_length or 0) > LIMITE_BYTES:
                        continue
                    datos = bytearray()
                    async for trozo in r.content.iter_chunked(65536):
                        datos += trozo
                        if len(datos) > LIMITE_BYTES:
                            break
                    if len(datos) > LIMITE_BYTES or len(datos) < 1024:
                        continue
                    ext = {"image/jpeg": "jpg", "image/svg+xml": "svg"}.get(tipo, tipo.split("/")[1])
                    return bytes(datos), ext
            except (aiohttp.ClientError, asyncio.TimeoutError):
                continue
        return None


def cargar_estado() -> dict:
    try:
        return json.loads(ARCHIVO_ESTADO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guardar_estado(estado: dict):
    try:
        ARCHIVO_ESTADO.write_text(json.dumps(estado), encoding="utf-8")
    except OSError:
        log.warning("No pude guardar %s", ARCHIVO_ESTADO.name)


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
