"""
Convierte enlaces de publicaciones (X/Twitter, Instagram, Bluesky y algunos
sitios de arte) en las imágenes que contienen.

No necesitas tocar este archivo para usar el bot. Si algún día un servicio deja
de funcionar, aquí están las direcciones que se usan (arriba del todo).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

import aiohttp

# --------------------------------------------------------------------------- #
# Servicios que se usan para leer las publicaciones (todos gratis, sin cuenta).
# --------------------------------------------------------------------------- #
FXTWITTER_API = "https://api.fxtwitter.com"      # X / Twitter (principal)
VXTWITTER_API = "https://api.vxtwitter.com"      # X / Twitter (respaldo)
ATMOSPHERE_API = "https://api.atmosphere.tools"  # Instagram (de los creadores de FxTwitter)
BSKY_API = "https://public.api.bsky.app"         # Bluesky (API oficial)
FXBSKY_API = "https://api.fxbsky.app"            # Bluesky (respaldo)

# Páginas "espejo" de Instagram que se prueban si lo anterior falla
# ({codigo} se cambia por el código de la publicación).
ESPEJOS_INSTAGRAM = ["https://www.kkinstagram.com/p/{codigo}/"]

# Otros sitios de los que se toma la imagen principal de la página.
OTROS_SITIOS = ["deviantart.com", "artstation.com", "tumblr.com"]

USER_AGENT = "ArteBot/1.0 (bot de Discord para un canal de arte)"
# Algunas páginas solo muestran la imagen de vista previa a los "lectores de
# enlaces" como el de Discord; este bot hace justo ese trabajo.
USER_AGENT_VISTA_PREVIA = "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)"

TIEMPO_MAXIMO = aiohttp.ClientTimeout(total=25, sock_connect=10)
MAX_HTML = 3 * 1024 * 1024

DOMINIOS_TWITTER = {
    "twitter.com", "x.com", "fxtwitter.com", "vxtwitter.com", "fixupx.com",
    "fixvx.com", "twittpr.com", "nitter.net", "xcancel.com",
}
DOMINIOS_INSTAGRAM = {"instagram.com", "ddinstagram.com", "kkinstagram.com", "instagramez.com"}
DOMINIOS_BLUESKY = {"bsky.app", "fxbsky.app", "bskx.app"}

EXTENSIONES = {
    "image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/webp": "webp",
    "image/gif": "gif", "image/avif": "avif", "image/heic": "heic", "image/heif": "heif",
}


# --------------------------------------------------------------------------- #
# Encontrar y reconocer enlaces
# --------------------------------------------------------------------------- #
@dataclass
class Enlace:
    url: str
    tipo: str                # "twitter", "instagram", "bluesky" u "otro"
    id: str = ""             # id del tweet, código de Instagram o rkey de Bluesky
    usuario: str = ""        # usuario/handle cuando aplica
    spoiler: bool = False    # el enlace estaba escrito entre ||barras|| de spoiler


_RE_URL = re.compile(r"https?://[^\s<>|\"']+", re.IGNORECASE)
_RE_SPOILER = re.compile(r"\|\|(.+?)\|\|", re.DOTALL)


def encontrar_enlaces(texto: str) -> list[tuple[str, bool]]:
    """Devuelve [(url, esta_en_spoiler)] en el orden en que aparecen, sin repetir."""
    if not texto:
        return []
    zonas_spoiler = [m.span(1) for m in _RE_SPOILER.finditer(texto)]
    vistos: set[str] = set()
    enlaces = []
    for m in _RE_URL.finditer(texto):
        url = m.group(0).rstrip(".,;:!?)]}*_~`")
        if url in vistos:
            continue
        vistos.add(url)
        spoiler = any(a <= m.start() < b for a, b in zonas_spoiler)
        enlaces.append((url, spoiler))
    return enlaces


def _coincide(host: str, dominios) -> bool:
    """True si host es uno de los dominios o un subdominio suyo (www., mobile., etc.)."""
    return any(host == d or host.endswith("." + d) for d in dominios)


def reconocer(url: str, spoiler: bool = False) -> Enlace | None:
    """Dice de qué sitio es un enlace. Devuelve None si no es un sitio soportado."""
    try:
        partes = urlsplit(url)
        host = (partes.hostname or "").lower()
    except ValueError:
        return None
    ruta = partes.path

    if _coincide(host, DOMINIOS_TWITTER):
        m = re.search(r"/(?:([^/]+)/)?status(?:es)?/(\d+)", ruta)
        if m:
            usuario = m.group(1) or "i"
            if usuario == "web":  # enlaces del tipo /i/web/status/123
                usuario = "i"
            return Enlace(url, "twitter", m.group(2), usuario, spoiler)
        return None

    if _coincide(host, DOMINIOS_INSTAGRAM):
        if ruta.startswith("/share/"):
            return Enlace(url, "instagram", "", "", spoiler)  # se resuelve después
        m = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", ruta)
        if m:
            return Enlace(url, "instagram", m.group(1), "", spoiler)
        return None

    if _coincide(host, DOMINIOS_BLUESKY):
        m = re.search(r"/profile/([^/]+)/post/([A-Za-z0-9]+)", ruta)
        if m:
            return Enlace(url, "bluesky", m.group(2), m.group(1), spoiler)
        return None

    if _coincide(host, OTROS_SITIOS):
        return Enlace(url, "otro", spoiler=spoiler)

    return None


# --------------------------------------------------------------------------- #
# Leer las respuestas de cada servicio (funciones simples, fáciles de probar)
# --------------------------------------------------------------------------- #
def fotos_fxembed(datos: dict) -> list[str]:
    """Fotos de una respuesta de FxTwitter/FxEmbed (sirve para v1 y v2)."""
    publicacion = (datos or {}).get("status") or (datos or {}).get("tweet") or {}
    media = publicacion.get("media") or {}
    fotos = media.get("photos")
    if fotos is None:
        fotos = [m for m in media.get("all") or [] if m.get("type") == "photo"]
    return [f["url"] for f in fotos if f.get("url") and f.get("type", "photo") == "photo"]


def fotos_vxtwitter(datos: dict) -> list[str]:
    datos = datos or {}
    extendidos = datos.get("media_extended")
    if extendidos is not None:
        return [m["url"] for m in extendidos if m.get("type") == "image" and m.get("url")]
    return [u for u in datos.get("mediaURLs") or [] if "pbs.twimg.com/media/" in u]


def fotos_bluesky(datos: dict) -> list[str]:
    publicacion = ((datos or {}).get("thread") or {}).get("post") or {}
    embed = publicacion.get("embed") or {}
    if "recordWithMedia" in (embed.get("$type") or ""):
        embed = embed.get("media") or {}
    imagenes = embed.get("images") or []
    return [i.get("fullsize") or i.get("thumb") for i in imagenes if i.get("fullsize") or i.get("thumb")]


_RE_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_RE_ATRIBUTO = re.compile(r"""([a-zA-Z:_-]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")


def imagenes_de_vista_previa(pagina: str) -> list[str]:
    """Busca la imagen de vista previa (og:image / twitter:image) en una página web."""
    og, tw = [], []
    for etiqueta in _RE_META.findall(pagina or ""):
        attrs = {k.lower(): v.strip("\"'") for k, v in _RE_ATRIBUTO.findall(etiqueta)}
        clave = (attrs.get("property") or attrs.get("name") or "").lower()
        valor = html.unescape(attrs.get("content", "")).strip()
        if not valor.startswith("http"):
            continue
        if clave in ("og:image", "og:image:url", "og:image:secure_url") and valor not in og:
            og.append(valor)
        elif clave in ("twitter:image", "twitter:image:src") and valor not in tw:
            tw.append(valor)
    return og or tw


def codigo_instagram_en(urls) -> str:
    """Busca un código de publicación de Instagram dentro de una lista de direcciones."""
    for url in urls:
        texto = unquote(str(url))
        m = re.search(r"(?<!/share)/(?:p|reel|reels|tv)/([A-Za-z0-9_-]{5,})", texto)
        if m:
            return m.group(1)
    return ""


def variantes_de_calidad(url: str) -> list[str]:
    """Para imágenes de Twitter, prueba primero la original y luego tamaños menores."""
    partes = urlsplit(url)
    if partes.hostname != "pbs.twimg.com":
        return [url]
    ruta = re.sub(r":\w+$", "", partes.path)
    variantes = []
    for nombre in ("orig", "4096x4096", "large"):
        consulta = dict(parse_qsl(partes.query))
        consulta["name"] = nombre
        variantes.append(urlunsplit((partes.scheme, partes.netloc, ruta, urlencode(consulta), "")))
    return variantes


# --------------------------------------------------------------------------- #
# Descargar
# --------------------------------------------------------------------------- #
@dataclass
class Imagen:
    datos: bytes
    nombre: str


class _Grande(Exception):
    pass


class Extractor:
    def __init__(self, sesion: aiohttp.ClientSession, permitir_gif: bool = False):
        self.sesion = sesion
        self.permitir_gif = permitir_gif

    # ---- utilidades de red ----
    async def _json(self, url: str, **params) -> dict | None:
        try:
            async with self.sesion.get(url, params=params or None, timeout=TIEMPO_MAXIMO,
                                       headers={"User-Agent": USER_AGENT, "Accept": "application/json"}) as r:
                if r.status != 200:
                    return None
                return await r.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None

    async def _pagina(self, url: str, user_agent: str = USER_AGENT_VISTA_PREVIA) -> tuple[str, list[str]]:
        """Devuelve (html, [direcciones por las que pasó al redirigir])."""
        try:
            async with self.sesion.get(url, timeout=TIEMPO_MAXIMO, headers={"User-Agent": user_agent}) as r:
                recorrido = [str(h.url) for h in r.history] + [str(r.url)]
                recorrido += [h.headers.get("Location", "") for h in r.history]
                if r.status != 200:
                    return "", recorrido
                datos = bytearray()
                async for trozo in r.content.iter_chunked(64 * 1024):
                    datos += trozo
                    # las imágenes de vista previa están en <head>: no hace falta leer más
                    if len(datos) >= MAX_HTML or datos.find(b"</head>", max(0, len(datos) - len(trozo) - 8)) != -1:
                        break
                return bytes(datos).decode(r.charset or "utf-8", errors="replace"), recorrido
        except (aiohttp.ClientError, TimeoutError, ValueError, LookupError):
            return "", []

    async def _bajar(self, url: str, maximo: int) -> Imagen | None:
        """Descarga una imagen. Lanza _Grande si pesa más de `maximo` bytes."""
        try:
            async with self.sesion.get(url, timeout=TIEMPO_MAXIMO, headers={"User-Agent": USER_AGENT}) as r:
                if r.status != 200:
                    return None
                tipo = (r.content_type or "").lower()
                if not tipo.startswith("image/"):
                    return None
                if tipo == "image/gif" and not self.permitir_gif:
                    return None
                if r.content_length and r.content_length > maximo:
                    raise _Grande()
                datos = bytearray()
                async for trozo in r.content.iter_chunked(64 * 1024):
                    datos += trozo
                    if len(datos) > maximo:
                        raise _Grande()
                if not datos:
                    return None
                return Imagen(bytes(datos), "imagen." + EXTENSIONES.get(tipo, tipo.split("/")[-1] or "jpg"))
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None

    async def descargar(self, urls: list[str], limite: int) -> tuple[list[Imagen], int]:
        """
        Descarga varias imágenes intentando que todas quepan en un solo mensaje.
        Devuelve (imagenes, cuantas_eran_demasiado_grandes).
        """
        imagenes, grandes = [], 0
        presupuesto = max(limite // max(len(urls), 1), 1)
        for url in urls:
            variantes = variantes_de_calidad(url)
            # 1) la mejor calidad que quepa en su parte del mensaje;
            # 2) si no cupo, la más pequeña que quepa en un mensaje (irá aparte).
            intentos = [(v, presupuesto) for v in variantes]
            if presupuesto < limite:
                intentos.append((variantes[-1], limite))
            imagen, era_grande = None, False
            for variante, maximo in intentos:
                try:
                    imagen = await self._bajar(variante, maximo)
                except _Grande:
                    era_grande = True
                    continue
                if imagen:
                    break
            if imagen:
                imagenes.append(imagen)
            elif era_grande:
                grandes += 1
        return imagenes, grandes

    # ---- cada sitio ----
    async def _urls_twitter(self, e: Enlace) -> list[str]:
        for url in (f"{FXTWITTER_API}/2/status/{e.id}", f"{FXTWITTER_API}/{e.usuario}/status/{e.id}"):
            datos = await self._json(url)
            if datos is not None and (datos.get("status") or datos.get("tweet")):
                return fotos_fxembed(datos)
        datos = await self._json(f"{VXTWITTER_API}/{e.usuario}/status/{e.id}")
        return fotos_vxtwitter(datos) if datos else []

    async def _urls_instagram(self, e: Enlace) -> list[str]:
        codigo = e.id
        if not codigo:  # enlace /share/..., hay que seguir la redirección
            _, recorrido = await self._pagina(e.url, USER_AGENT)
            codigo = codigo_instagram_en(recorrido)
            if not codigo:
                return []
        datos = await self._json(f"{ATMOSPHERE_API}/2/instagram/status/{codigo}")
        if datos and datos.get("status"):
            return fotos_fxembed(datos)
        for espejo in ESPEJOS_INSTAGRAM:
            pagina, _ = await self._pagina(espejo.format(codigo=codigo))
            urls = imagenes_de_vista_previa(pagina)
            if urls:
                return urls
        return []

    async def _urls_bluesky(self, e: Enlace) -> list[str]:
        did = e.usuario
        if not did.startswith("did:"):
            datos = await self._json(f"{BSKY_API}/xrpc/com.atproto.identity.resolveHandle", handle=did)
            did = (datos or {}).get("did", "")
        if did:
            datos = await self._json(
                f"{BSKY_API}/xrpc/app.bsky.feed.getPostThread",
                uri=f"at://{did}/app.bsky.feed.post/{e.id}", depth="0", parentHeight="0",
            )
            if datos and (datos.get("thread") or {}).get("post"):
                return fotos_bluesky(datos)
        datos = await self._json(f"{FXBSKY_API}/2/status/{e.usuario}/{e.id}")
        return fotos_fxembed(datos) if datos else []

    async def _urls_otro(self, e: Enlace) -> list[str]:
        pagina, _ = await self._pagina(e.url)
        return imagenes_de_vista_previa(pagina)[:1]

    async def urls_de_imagenes(self, e: Enlace) -> list[str]:
        if e.tipo == "twitter":
            return await self._urls_twitter(e)
        if e.tipo == "instagram":
            return await self._urls_instagram(e)
        if e.tipo == "bluesky":
            return await self._urls_bluesky(e)
        return await self._urls_otro(e)

    async def imagenes_de(self, e: Enlace, limite: int) -> tuple[list[Imagen], int]:
        """Devuelve (imagenes, cuantas_no_cupieron). Nunca lanza errores."""
        try:
            urls = await self.urls_de_imagenes(e)
            if not urls:
                return [], 0
            imagenes, grandes = await self.descargar(urls[:20], limite)
        except Exception:  # un enlace raro nunca debe tumbar el bot
            return [], 0
        prefijo = "SPOILER_" if e.spoiler else ""
        for n, imagen in enumerate(imagenes, 1):
            extension = imagen.nombre.rsplit(".", 1)[-1]
            imagen.nombre = f"{prefijo}{e.tipo}_{e.id or 'imagen'}_{n}.{extension}"
        return imagenes, grandes
