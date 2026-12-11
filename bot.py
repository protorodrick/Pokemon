"""
🎨 Bot del canal de arte
========================

En los canales donde lo actives con  /arte activar :

  • Deja pasar los mensajes que solo traen imágenes subidas (desde la PC o la
    galería del celular).
  • Si alguien comparte un enlace de X/Twitter, Instagram o Bluesky, borra el
    mensaje y vuelve a publicar SOLO las imágenes de esa publicación, con el
    nombre y la foto de perfil de quien la compartió (sin enlace ni texto).
  • Si alguien sube imágenes con texto, quita el texto y deja las imágenes.
  • Borra todo lo demás: texto, GIFs, stickers, encuestas, audios, videos...
  • Las reacciones siguen funcionando normal.
  • Quien compartió una imagen puede borrarla reaccionando con 🗑️.

Para encenderlo: doble clic en  iniciar.bat  (Windows) o  ./iniciar.sh  (Mac/Linux).
"""

from __future__ import annotations

import io
import json
import logging
import os
import sys
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

try:
    import aiohttp
    import discord
    from discord import app_commands
except ImportError:
    print("Falta instalar discord.py. Abre el bot con iniciar.bat / iniciar.sh,")
    print("o ejecuta:  pip install -r requirements.txt")
    sys.exit(1)

import extractores

# ============================ AJUSTES ================================== #
# Puedes cambiar estos valores (True = sí, False = no) y reiniciar el bot.

PERMITIR_GIFS = False        # True = deja subir archivos .gif (animaciones propias)
MOSTRAR_AVISOS = True        # Avisa unos segundos cuando borra un mensaje
SEGUNDOS_AVISO = 8           # Cuánto dura ese aviso antes de borrarse solo
MOSTRAR_FUENTE = False       # True = pone un enlace pequeñito "fuente" bajo las imágenes de enlaces
IGNORAR_MODERADORES = False  # True = quien puede "Gestionar mensajes" puede escribir libremente
EMOJI_BORRAR = "🗑️"          # Reacción para que el autor borre su publicación
MAX_ENLACES_POR_MENSAJE = 5

# ======================================================================= #

CARPETA = Path(__file__).resolve().parent
ARCHIVO_TOKEN = CARPETA / ".env"
ARCHIVO_DATOS = CARPETA / "datos.json"
MAX_PUBLICACIONES_GUARDADAS = 5000

# Lo que se le quita a @everyone en el canal al activarlo.
PERMISOS_A_QUITAR = (
    "embed_links",               # vistas previas de enlaces
    "use_application_commands",  # /giphy, /tenor y comandos de otros bots
    "use_external_apps",
    "use_external_stickers",
    "send_voice_messages",
    "send_polls",
    "send_tts_messages",
    "create_public_threads",
    "create_private_threads",
    "use_embedded_activities",
)

# Lo que el bot necesita en el canal de arte para funcionar.
PERMISOS_DEL_BOT = {
    "view_channel": "Ver canal",
    "send_messages": "Enviar mensajes",
    "read_message_history": "Leer el historial de mensajes",
    "attach_files": "Adjuntar archivos",
    "manage_messages": "Gestionar mensajes",
    "manage_webhooks": "Gestionar webhooks",
}

PERMISOS_INVITACION = discord.Permissions(
    view_channel=True, send_messages=True, read_message_history=True, attach_files=True,
    manage_messages=True, manage_webhooks=True, manage_roles=True,
)

EXTENSIONES_IMAGEN = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".heic", ".heif", ".bmp"}
SITIOS_DE_GIFS = ("tenor.com", "giphy.com", "klipy.com", "gfycat.com")

log = logging.getLogger("arte")


# --------------------------------------------------------------------------- #
# Decisiones (funciones simples, sin Discord, fáciles de probar)
# --------------------------------------------------------------------------- #
def es_imagen(nombre: str, tipo: str | None, permitir_gif: bool = PERMITIR_GIFS) -> bool:
    nombre = (nombre or "").lower()
    tipo = (tipo or "").lower().split(";")[0].strip()
    if tipo == "image/gif" or nombre.endswith(".gif"):
        return permitir_gif
    if tipo:
        return tipo.startswith("image/") and "svg" not in tipo
    return Path(nombre).suffix in EXTENSIONES_IMAGEN


@dataclass
class Revision:
    permitido: bool       # el mensaje está bien tal cual
    imagenes: list        # adjuntos que son imágenes (para volver a publicarlos)
    enlaces: list         # [(url, en_spoiler)]


def revisar(texto: str, adjuntos: list, *, hay_stickers=False, hay_encuesta=False,
            es_reenvio=False, permitir_gif: bool = PERMITIR_GIFS) -> Revision:
    imagenes = [a for a in adjuntos if es_imagen(a.filename, a.content_type, permitir_gif)]
    permitido = (
        not (texto or "").strip()
        and bool(adjuntos)
        and len(imagenes) == len(adjuntos)
        and not hay_stickers
        and not hay_encuesta
        and not es_reenvio
    )
    return Revision(permitido, imagenes, extractores.encontrar_enlaces(texto))


def es_enlace_de_gif(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host == s or host.endswith("." + s) for s in SITIOS_DE_GIFS)


def texto_aviso(publicadas: int, enlaces: list[str], soportados: int, fallidos: int, grandes: int) -> str | None:
    """Qué decirle a la persona después de limpiar su mensaje (None = nada)."""
    if publicadas:
        problemas = []
        if fallidos:
            problemas.append(f"no encontré imágenes en {fallidos} enlace(s)")
        if grandes:
            problemas.append(f"{grandes} imagen(es) pesaban demasiado para Discord")
        return "Listo, pero " + " y ".join(problemas) + "." if problemas else None
    if grandes:
        return "Esa imagen pesa demasiado para este servidor de Discord 😕"
    if soportados:
        return ("No encontré imágenes en esa publicación 😕 "
                "(puede ser privada, estar borrada o tener solo video o texto).")
    if any(es_enlace_de_gif(u) for u in enlaces):
        return "Aquí no se permiten GIFs 🙅 Este canal es solo para imágenes."
    if enlaces:
        return ("No puedo sacar imágenes de ese enlace. Funciona con X/Twitter, Instagram y "
                "Bluesky; si es de otro sitio, descarga la imagen y súbela 📎")
    return "Este canal es solo para imágenes 🎨 Puedes reaccionar, pero para platicar usa otro canal."


def agrupar(imagenes: list[extractores.Imagen], limite: int, maximo: int = 10) -> list[list]:
    """Reparte las imágenes en mensajes de hasta 10 archivos sin pasar el peso permitido."""
    lotes, actual, peso = [], [], 0
    for imagen in imagenes:
        n = len(imagen.datos)
        if actual and (len(actual) >= maximo or peso + n > limite):
            lotes.append(actual)
            actual, peso = [], 0
        actual.append(imagen)
        peso += n
    if actual:
        lotes.append(actual)
    return lotes


def mismo_emoji(a: str, b: str) -> bool:
    return a.replace("️", "") == b.replace("️", "")


# --------------------------------------------------------------------------- #
# Datos guardados (canales activados y quién publicó cada imagen)
# --------------------------------------------------------------------------- #
class Datos:
    def __init__(self, archivo: Path):
        self.archivo = archivo
        self.canales: dict[str, dict] = {}
        self.publicaciones: dict[str, int] = {}
        if archivo.exists():
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8"))
                self.canales = datos.get("canales", {})
                self.publicaciones = datos.get("publicaciones", {})
            except (OSError, ValueError):
                log.warning("No pude leer %s; empiezo con datos vacíos.", archivo.name)

    def activo(self, canal_id: int) -> bool:
        return str(canal_id) in self.canales

    def guardar(self) -> None:
        sobran = len(self.publicaciones) - MAX_PUBLICACIONES_GUARDADAS
        for clave in list(self.publicaciones)[:max(sobran, 0)]:
            del self.publicaciones[clave]
        temporal = self.archivo.with_suffix(".tmp")
        temporal.write_text(
            json.dumps({"canales": self.canales, "publicaciones": self.publicaciones}, indent=1),
            encoding="utf-8",
        )
        temporal.replace(self.archivo)


# --------------------------------------------------------------------------- #
# El bot
# --------------------------------------------------------------------------- #
class ArteBot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True  # necesario para ver enlaces e imágenes
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.tree = app_commands.CommandTree(self)
        self.datos = Datos(ARCHIVO_DATOS)
        self.webhooks: dict[int, discord.Webhook] = {}
        self.en_proceso: set[int] = set()
        self.sesion: aiohttp.ClientSession | None = None
        self.extractor: extractores.Extractor | None = None
        self._sincronizado = False

    async def setup_hook(self) -> None:
        self.sesion = aiohttp.ClientSession()
        self.extractor = extractores.Extractor(self.sesion, permitir_gif=PERMITIR_GIFS)
        self.tree.add_command(grupo_arte)
        self.tree.error(error_en_comando)

    async def close(self) -> None:
        if self.sesion:
            await self.sesion.close()
        await super().close()

    # ---- arranque ----
    async def sincronizar(self, servidor: discord.Guild) -> None:
        """Registra /arte en el servidor (así aparece al instante)."""
        self.tree.copy_global_to(guild=servidor)
        try:
            await self.tree.sync(guild=servidor)
        except discord.HTTPException as error:
            log.warning("No pude registrar /arte en %s: %s", servidor.name, error)

    async def on_ready(self) -> None:
        if not self._sincronizado:
            self._sincronizado = True
            for servidor in self.guilds:
                await self.sincronizar(servidor)
        invitacion = discord.utils.oauth_url(
            self.user.id, permissions=PERMISOS_INVITACION, scopes=("bot", "applications.commands"))
        print("\n" + "=" * 64)
        print(f"✅ Bot encendido como: {self.user}")
        if self.guilds:
            print("   Está en: " + ", ".join(s.name for s in self.guilds))
        print("\n👉 Para invitarlo a tu servidor abre este enlace:")
        print("   " + invitacion)
        print("\n👉 Después, en tu canal de arte escribe:  /arte activar")
        print("\n   Deja esta ventana abierta: si la cierras, el bot se apaga.")
        print("=" * 64 + "\n")
        if not self.guilds:  # primera vez: abrir la invitación en el navegador
            try:
                webbrowser.open(invitacion)
            except Exception:
                pass

    async def on_guild_join(self, servidor: discord.Guild) -> None:
        print(f"➕ Me agregaron a: {servidor.name}")
        await self.sincronizar(servidor)

    # ---- mensajes ----
    async def on_message(self, mensaje: discord.Message) -> None:
        await self.procesar(mensaje)

    async def on_message_edit(self, antes: discord.Message, despues: discord.Message) -> None:
        if antes.content != despues.content:
            await self.procesar(despues)

    async def procesar(self, mensaje: discord.Message) -> None:
        if mensaje.guild is None or not self.datos.activo(mensaje.channel.id):
            return
        if mensaje.author.bot or mensaje.webhook_id is not None:
            return
        if mensaje.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        if IGNORAR_MODERADORES and mensaje.channel.permissions_for(mensaje.author).manage_messages:
            return
        if mensaje.id in self.en_proceso:
            return

        texto = mensaje.content or ""
        adjuntos = list(mensaje.attachments)
        hay_stickers = bool(mensaje.stickers)
        reenvios = list(getattr(mensaje, "message_snapshots", None) or [])
        for reenvio in reenvios:  # mensajes reenviados desde otro canal
            texto += "\n" + (reenvio.content or "")
            adjuntos += list(reenvio.attachments)
            hay_stickers = hay_stickers or bool(getattr(reenvio, "stickers", None))

        revision = revisar(texto, adjuntos, hay_stickers=hay_stickers,
                           hay_encuesta=mensaje.poll is not None, es_reenvio=bool(reenvios))
        if revision.permitido:
            return

        self.en_proceso.add(mensaje.id)
        try:
            await self.limpiar(mensaje, revision)
        except Exception:
            log.exception("Error revisando un mensaje")
        finally:
            self.en_proceso.discard(mensaje.id)

    async def limpiar(self, mensaje: discord.Message, revision: Revision) -> None:
        canal, autor = mensaje.channel, mensaje.author
        limite = mensaje.guild.filesize_limit
        imagenes: list[extractores.Imagen] = []
        grandes = 0

        # 1) Copiar las imágenes subidas ANTES de borrar (se pierden con el mensaje).
        for adjunto in revision.imagenes:
            if adjunto.size > limite:
                grandes += 1
                continue
            try:
                imagenes.append(extractores.Imagen(await adjunto.read(), adjunto.filename))
            except discord.HTTPException:
                pass

        # 2) Borrar el mensaje original.
        try:
            await mensaje.delete()
        except discord.NotFound:
            return
        except discord.Forbidden:
            log.warning("No tengo permiso de 'Gestionar mensajes' en #%s", canal)
            return

        # 3) Convertir los enlaces en imágenes.
        enlaces = [url for url, _ in revision.enlaces]
        soportados = [e for e in (extractores.reconocer(u, s) for u, s in revision.enlaces) if e]
        soportados = soportados[:MAX_ENLACES_POR_MENSAJE]
        fallidos, fuentes = 0, []
        if soportados:
            async with canal.typing():
                for enlace in soportados:
                    nuevas, muy_grandes = await self.extractor.imagenes_de(enlace, limite)
                    grandes += muy_grandes
                    if nuevas:
                        imagenes += nuevas
                        fuentes.append(enlace.url)
                    else:
                        fallidos += 1

        # 4) Publicar las imágenes a nombre de quien las mandó.
        if imagenes:
            await self.publicar(canal, autor, imagenes, fuentes)

        # 5) Avisar si hizo falta.
        aviso = texto_aviso(len(imagenes), enlaces, len(soportados), fallidos, grandes)
        if aviso and MOSTRAR_AVISOS:
            try:
                await canal.send(f"{autor.mention} {aviso}", delete_after=SEGUNDOS_AVISO,
                                 allowed_mentions=discord.AllowedMentions(users=True))
            except discord.HTTPException:
                pass

    async def webhook_de(self, canal: discord.TextChannel) -> discord.Webhook | None:
        if canal.id in self.webhooks:
            return self.webhooks[canal.id]
        try:
            for webhook in await canal.webhooks():
                if webhook.user and webhook.user.id == self.user.id and webhook.token:
                    self.webhooks[canal.id] = webhook
                    return webhook
            webhook = await canal.create_webhook(name="Canal de arte", reason="Publicar imágenes")
        except discord.HTTPException:
            return None
        self.webhooks[canal.id] = webhook
        return webhook

    async def publicar(self, canal: discord.TextChannel, autor: discord.Member,
                       imagenes: list[extractores.Imagen], fuentes: list[str]) -> None:
        lotes = agrupar(imagenes, canal.guild.filesize_limit)
        pie = ""
        if MOSTRAR_FUENTE and fuentes:
            pie = "-# " + " · ".join(f"[fuente](<{u}>)" for u in fuentes)

        for numero, lote in enumerate(lotes, 1):
            texto = pie if numero == len(lotes) else ""

            def archivos():
                return [discord.File(io.BytesIO(i.datos), filename=i.nombre) for i in lote]

            enviado = None
            webhook = await self.webhook_de(canal)
            if webhook:
                extra = {"content": texto} if texto else {}
                try:
                    enviado = await webhook.send(
                        username=autor.display_name[:80], avatar_url=autor.display_avatar.url,
                        files=archivos(), wait=True, allowed_mentions=discord.AllowedMentions.none(),
                        **extra)
                except discord.NotFound:  # alguien borró el webhook
                    self.webhooks.pop(canal.id, None)
                except discord.HTTPException as error:
                    log.warning("El webhook no pudo publicar (%s); lo publico yo.", error)
            if enviado is None:  # plan B: lo publica el bot con una mención pequeñita
                try:
                    enviado = await canal.send(
                        f"-# 🎨 {autor.mention}" + (f"\n{texto}" if texto else ""),
                        files=archivos(), allowed_mentions=discord.AllowedMentions.none())
                except discord.HTTPException as error:
                    log.warning("No pude publicar las imágenes: %s", error)
                    continue
            self.datos.publicaciones[str(enviado.id)] = autor.id
        self.datos.guardar()

    # ---- reacción 🗑️ para borrar ----
    async def on_raw_reaction_add(self, evento: discord.RawReactionActionEvent) -> None:
        if evento.guild_id is None or not mismo_emoji(str(evento.emoji), EMOJI_BORRAR):
            return
        autor_id = self.datos.publicaciones.get(str(evento.message_id))
        if autor_id is None:
            return
        canal = self.get_channel(evento.channel_id)
        if canal is None:
            return
        if evento.user_id != autor_id:
            miembro = evento.member
            if miembro is None or not canal.permissions_for(miembro).manage_messages:
                return
        try:
            await canal.get_partial_message(evento.message_id).delete()
        except discord.HTTPException:
            pass
        self.datos.publicaciones.pop(str(evento.message_id), None)
        self.datos.guardar()

    # ---- permisos del canal ----
    def permisos_que_faltan(self, canal: discord.TextChannel) -> list[str]:
        mios = canal.permissions_for(canal.guild.me)
        return [nombre for permiso, nombre in PERMISOS_DEL_BOT.items() if not getattr(mios, permiso)]

    async def restringir(self, canal: discord.TextChannel) -> bool:
        """Quita a @everyone en este canal lo que no sea subir imágenes o reaccionar."""
        todos = canal.guild.default_role
        permisos = canal.overwrites_for(todos)
        mios = canal.guild.me.guild_permissions
        info = self.datos.canales.get(str(canal.id), {})
        previos = dict(info.get("permisos_previos", {}))
        for nombre in PERMISOS_A_QUITAR:
            if nombre not in discord.Permissions.VALID_FLAGS:
                continue
            # Discord solo deja quitar permisos que el propio bot tiene en el servidor.
            if not (mios.administrator or getattr(mios, nombre)):
                continue
            previos.setdefault(nombre, getattr(permisos, nombre))
            setattr(permisos, nombre, False)
        try:
            await canal.set_permissions(todos, overwrite=permisos, reason="/arte activar")
        except discord.HTTPException:
            return False
        info["permisos_previos"] = previos
        self.datos.canales[str(canal.id)] = info
        return True

    async def liberar(self, canal: discord.TextChannel, previos: dict) -> bool:
        """Devuelve los permisos de @everyone a como estaban antes de /arte activar."""
        if not previos:
            return True
        todos = canal.guild.default_role
        permisos = canal.overwrites_for(todos)
        for nombre, valor in previos.items():
            if nombre in discord.Permissions.VALID_FLAGS:
                setattr(permisos, nombre, valor)
        try:
            await canal.set_permissions(
                todos, overwrite=None if permisos.is_empty() else permisos, reason="/arte desactivar")
        except discord.HTTPException:
            return False
        return True


# --------------------------------------------------------------------------- #
# Comandos  /arte activar · /arte desactivar · /arte estado
# --------------------------------------------------------------------------- #
grupo_arte = app_commands.Group(
    name="arte",
    description="Configura los canales de solo imágenes",
    guild_only=True,
    default_permissions=discord.Permissions(manage_channels=True),
)


@grupo_arte.command(name="activar", description="Convierte un canal en canal de solo imágenes")
@app_commands.describe(canal="El canal de arte (si no eliges ninguno, se usa este)")
async def cmd_activar(interaction: discord.Interaction, canal: discord.TextChannel | None = None):
    bot: ArteBot = interaction.client
    canal = canal or interaction.channel
    if not isinstance(canal, discord.TextChannel):
        await interaction.response.send_message("Elige un canal de texto normal.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)

    faltan = bot.permisos_que_faltan(canal)
    permisos_ok = await bot.restringir(canal)
    if not permisos_ok:  # aunque no pueda cambiar permisos, el canal queda activado
        bot.datos.canales.setdefault(str(canal.id), {})
    bot.datos.guardar()

    lineas = [
        f"✅ {canal.mention} ahora es un canal de **solo imágenes**.",
        "• Se pueden subir imágenes (PC o celular) y reaccionar.",
        "• Los enlaces de X/Twitter, Instagram y Bluesky se convierten en sus imágenes.",
        "• Todo lo demás se borra solo. Quien compartió una imagen puede borrarla reaccionando con "
        f"{EMOJI_BORRAR}.",
    ]
    if permisos_ok:
        lineas.append("🔒 En este canal también le quité a @everyone: vistas previas de enlaces, "
                      "comandos de apps (/giphy…), stickers externos, encuestas, mensajes de voz e hilos.")
    else:
        lineas.append("⚠️ No pude cambiar los permisos del canal (me falta **Gestionar roles**). "
                      "No pasa nada: igual borraré todo lo que no sea imagen.")
    if faltan:
        lineas.append("❌ **Me faltan estos permisos en ese canal y sin ellos no puedo trabajar:** "
                      + ", ".join(faltan) + ". Dáselos a mi rol en la configuración del canal.")
    if not IGNORAR_MODERADORES:
        lineas.append("ℹ️ Ojo: también borro los mensajes de administradores y moderadores.")
    await interaction.followup.send("\n".join(lineas), ephemeral=True)


@grupo_arte.command(name="desactivar", description="Vuelve a dejar el canal como estaba")
@app_commands.describe(canal="El canal (si no eliges ninguno, se usa este)")
async def cmd_desactivar(interaction: discord.Interaction, canal: discord.TextChannel | None = None):
    bot: ArteBot = interaction.client
    canal = canal or interaction.channel
    info = bot.datos.canales.get(str(getattr(canal, "id", 0)))
    if info is None or not isinstance(canal, discord.TextChannel):
        await interaction.response.send_message("Ese canal no estaba activado.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True, thinking=True)
    permisos_ok = await bot.liberar(canal, info.get("permisos_previos", {}))
    del bot.datos.canales[str(canal.id)]
    bot.datos.guardar()
    texto = f"👋 {canal.mention} volvió a ser un canal normal."
    if not permisos_ok:
        texto += " (No pude devolver los permisos de @everyone; revísalos a mano.)"
    await interaction.followup.send(texto, ephemeral=True)


@grupo_arte.command(name="estado", description="Muestra qué canales son de solo imágenes")
async def cmd_estado(interaction: discord.Interaction):
    bot: ArteBot = interaction.client
    canales = [c for c in interaction.guild.text_channels if bot.datos.activo(c.id)]
    if not canales:
        texto = "Ningún canal está activado todavía. Usa `/arte activar` en tu canal de arte."
    else:
        texto = "🎨 Canales de solo imágenes: " + ", ".join(c.mention for c in canales)
        for c in canales:
            faltan = bot.permisos_que_faltan(c)
            if faltan:
                texto += f"\n❌ En {c.mention} me falta: " + ", ".join(faltan)
    await interaction.response.send_message(texto, ephemeral=True)


async def error_en_comando(interaction: discord.Interaction, error: app_commands.AppCommandError):
    log.exception("Error en un comando", exc_info=error)
    texto = f"Algo salió mal 😕 ({error})"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(texto, ephemeral=True)
        else:
            await interaction.response.send_message(texto, ephemeral=True)
    except discord.HTTPException:
        pass


# --------------------------------------------------------------------------- #
# Encendido
# --------------------------------------------------------------------------- #
def leer_token() -> str:
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token and ARCHIVO_TOKEN.exists():
        for linea in ARCHIVO_TOKEN.read_text(encoding="utf-8-sig").splitlines():
            clave, _, valor = linea.partition("=")
            if clave.strip() == "DISCORD_TOKEN":
                token = valor.strip().strip("\"'")
    if token:
        return token

    if not sys.stdin or not sys.stdin.isatty():
        print("❌ Falta el token del bot. Ponlo en la variable de entorno DISCORD_TOKEN.")
        sys.exit(1)
    print("\nPrimera vez: necesito el TOKEN de tu bot.")
    print("Lo sacas en https://discord.com/developers/applications → tu aplicación → Bot → Reset Token.")
    print("(Es como una contraseña: no se lo pases a nadie.)\n")
    while not token:
        token = input("Pega aquí el token y pulsa Enter: ").strip().strip("\"'")
    ARCHIVO_TOKEN.write_text(f"DISCORD_TOKEN={token}\n", encoding="utf-8")
    print("Guardado. La próxima vez ya no te lo pediré.\n")
    return token


def main() -> None:
    for flujo in (sys.stdout, sys.stderr):  # que los emojis nunca rompan la consola
        try:
            flujo.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s",
                        datefmt="%H:%M:%S")
    logging.getLogger("discord").setLevel(logging.ERROR)  # oculta avisos técnicos (p. ej. de voz)

    token = leer_token()
    print("Conectando con Discord...")
    try:
        ArteBot().run(token, log_handler=None)
    except discord.LoginFailure:
        print("\n❌ Discord dice que el token no es válido.")
        if ARCHIVO_TOKEN.exists():
            ARCHIVO_TOKEN.unlink()
            print("   Borré el token guardado: vuelve a abrir el bot y pega el token correcto.")
    except discord.PrivilegedIntentsRequired:
        print("\n❌ Falta un paso en el portal de Discord:")
        print("   https://discord.com/developers/applications → tu aplicación → Bot →")
        print("   activa  MESSAGE CONTENT INTENT  y pulsa  Save Changes. Luego vuelve a abrir el bot.")
    except (aiohttp.ClientError, OSError) as error:
        print(f"\n❌ No pude conectarme a Discord ({error}). Revisa tu internet y vuelve a intentarlo.")


if __name__ == "__main__":
    main()
