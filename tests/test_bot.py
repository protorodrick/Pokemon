"""Pruebas de las decisiones del bot y del manejo de mensajes (con objetos de Discord simulados)."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402
import extractores as ex  # noqa: E402


def adjunto(nombre, tipo, datos=b"img", tamano=None):
    return SimpleNamespace(filename=nombre, content_type=tipo, size=tamano or len(datos),
                           read=AsyncMock(return_value=datos))


# ------------------------------------------------------------------ decisiones
def test_es_imagen():
    assert bot.es_imagen("dibujo.png", "image/png")
    assert bot.es_imagen("foto.HEIC", None)
    assert bot.es_imagen("SPOILER_x.jpg", "image/jpeg; charset=binary")
    assert not bot.es_imagen("anim.gif", "image/gif", permitir_gif=False)
    assert bot.es_imagen("anim.gif", "image/gif", permitir_gif=True)
    assert not bot.es_imagen("video.mp4", "video/mp4")
    assert not bot.es_imagen("voz.ogg", "audio/ogg")
    assert not bot.es_imagen("logo.svg", "image/svg+xml")
    assert not bot.es_imagen("doc.pdf", None)


def test_revisar():
    solo_imagenes = bot.revisar("", [adjunto("a.png", "image/png"), adjunto("b.jpg", "image/jpeg")])
    assert solo_imagenes.permitido

    con_texto = bot.revisar("¡miren!", [adjunto("a.png", "image/png")])
    assert not con_texto.permitido and len(con_texto.imagenes) == 1

    assert not bot.revisar("hola", []).permitido
    assert not bot.revisar("", []).permitido                       # sticker o encuesta sin nada más
    assert not bot.revisar("", [adjunto("a.png", "image/png")], hay_stickers=True).permitido
    assert not bot.revisar("", [adjunto("v.mp4", "video/mp4")]).permitido
    mixto = bot.revisar("", [adjunto("a.png", "image/png"), adjunto("x.zip", "application/zip")])
    assert not mixto.permitido and len(mixto.imagenes) == 1
    assert not bot.revisar("", [adjunto("a.png", "image/png")], es_reenvio=True).permitido

    enlace = bot.revisar("https://x.com/a/status/1", [])
    assert not enlace.permitido and enlace.enlaces == [("https://x.com/a/status/1", False)]


def test_texto_aviso():
    assert bot.texto_aviso(2, [], 0, 0, 0) is None
    assert "1 enlace" in bot.texto_aviso(2, ["u"], 2, 1, 0)
    assert "pesa demasiado" in bot.texto_aviso(0, [], 0, 0, 1)
    assert "No encontré imágenes" in bot.texto_aviso(0, ["https://x.com/a/status/1"], 1, 1, 0)
    assert "GIFs" in bot.texto_aviso(0, ["https://tenor.com/view/x-gif-1"], 0, 0, 0)
    assert "No puedo sacar" in bot.texto_aviso(0, ["https://youtube.com/watch?v=1"], 0, 0, 0)
    assert "solo para imágenes" in bot.texto_aviso(0, [], 0, 0, 0)


def test_agrupar():
    imgs = [ex.Imagen(b"x" * 4, f"{n}.png") for n in range(12)]
    assert [len(lote) for lote in bot.agrupar(imgs, limite=1000)] == [10, 2]
    assert [len(lote) for lote in bot.agrupar(imgs[:5], limite=9)] == [2, 2, 1]
    assert bot.agrupar([], 100) == []


def test_mismo_emoji():
    assert bot.mismo_emoji("🗑", "🗑️") and bot.mismo_emoji("🗑️", "🗑️") and not bot.mismo_emoji("❤️", "🗑️")


def test_datos_se_guardan(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "MAX_PUBLICACIONES_GUARDADAS", 3)
    datos = bot.Datos(tmp_path / "datos.json")
    datos.canales["1"] = {"permisos_previos": {"embed_links": None}}
    for n in range(5):
        datos.publicaciones[str(n)] = 99
    datos.guardar()
    otra = bot.Datos(tmp_path / "datos.json")
    assert otra.activo(1) and not otra.activo(2)
    assert list(otra.publicaciones) == ["2", "3", "4"]


# ------------------------------------------------------------------ flujo completo simulado
class Escribiendo:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def preparar(tmp_path, texto="", adjuntos=(), stickers=()):
    b = bot.ArteBot()
    b.datos = bot.Datos(tmp_path / "datos.json")
    b.datos.canales["10"] = {}
    webhook = MagicMock()
    webhook.send = AsyncMock(return_value=SimpleNamespace(id=555))
    b.webhook_de = AsyncMock(return_value=webhook)
    b.extractor = MagicMock()
    b.extractor.imagenes_de = AsyncMock(return_value=([ex.Imagen(b"tw", "twitter_1_1.jpg")], 0))

    canal = MagicMock()
    canal.id = 10
    canal.guild.filesize_limit = 10 * 1024 * 1024
    canal.typing = lambda: Escribiendo()
    canal.send = AsyncMock(return_value=SimpleNamespace(id=777))
    autor = SimpleNamespace(id=42, bot=False, mention="<@42>", display_name="Pika Artista",
                            display_avatar=SimpleNamespace(url="https://cdn/avatar.png"))
    mensaje = SimpleNamespace(
        id=1, guild=canal.guild, channel=canal, author=autor, webhook_id=None,
        type=discord.MessageType.default, content=texto, attachments=list(adjuntos),
        stickers=list(stickers), message_snapshots=[], poll=None, delete=AsyncMock())
    return b, mensaje, webhook


def test_solo_imagen_no_se_toca(tmp_path):
    b, mensaje, webhook = preparar(tmp_path, adjuntos=[adjunto("a.png", "image/png")])
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_not_awaited()
    webhook.send.assert_not_awaited()


def test_canal_no_activado_no_se_toca(tmp_path):
    b, mensaje, _ = preparar(tmp_path, texto="hola")
    mensaje.channel.id = 999
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_not_awaited()


def test_enlace_se_convierte_en_imagen(tmp_path):
    b, mensaje, webhook = preparar(tmp_path, texto="miren https://x.com/a/status/1?s=46")
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_awaited_once()
    webhook.send.assert_awaited_once()
    kwargs = webhook.send.await_args.kwargs
    assert kwargs["username"] == "Pika Artista" and kwargs["avatar_url"] == "https://cdn/avatar.png"
    assert [f.filename for f in kwargs["files"]] == ["twitter_1_1.jpg"]
    assert "content" not in kwargs                     # sin enlace ni texto
    mensaje.channel.send.assert_not_awaited()          # sin aviso
    assert b.datos.publicaciones == {"555": 42}         # el autor puede borrarla con 🗑️


def test_imagen_con_texto_queda_solo_imagen(tmp_path):
    b, mensaje, webhook = preparar(tmp_path, texto="mi dibujo :D", adjuntos=[adjunto("SPOILER_a.png", "image/png")])
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_awaited_once()
    archivos = webhook.send.await_args.kwargs["files"]
    assert [f.filename for f in archivos] == ["SPOILER_a.png"]
    b.extractor.imagenes_de.assert_not_awaited()


def test_texto_se_borra_y_avisa(tmp_path):
    b, mensaje, webhook = preparar(tmp_path, texto="holaaa")
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_awaited_once()
    webhook.send.assert_not_awaited()
    aviso = mensaje.channel.send.await_args
    assert aviso.args[0].startswith("<@42> Este canal es solo para imágenes")
    assert aviso.kwargs["delete_after"] == bot.SEGUNDOS_AVISO


def test_sticker_se_borra(tmp_path):
    b, mensaje, _ = preparar(tmp_path, stickers=[object()])
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_awaited_once()


def test_enlace_sin_imagenes_avisa(tmp_path):
    b, mensaje, webhook = preparar(tmp_path, texto="https://www.instagram.com/reel/ABCDE/")
    b.extractor.imagenes_de = AsyncMock(return_value=([], 0))
    asyncio.run(b.procesar(mensaje))
    mensaje.delete.assert_awaited_once()
    webhook.send.assert_not_awaited()
    assert "No encontré imágenes" in mensaje.channel.send.await_args.args[0]


def test_si_falla_el_webhook_publica_el_bot(tmp_path):
    b, mensaje, webhook = preparar(tmp_path, texto="https://x.com/a/status/1")
    webhook.send = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=400), "nombre no válido"))
    asyncio.run(b.procesar(mensaje))
    envio = mensaje.channel.send.await_args_list[0]
    assert envio.args[0] == "-# 🎨 <@42>"
    assert [f.filename for f in envio.kwargs["files"]] == ["twitter_1_1.jpg"]
    assert b.datos.publicaciones == {"777": 42}


def test_reaccion_borrar_solo_autor(tmp_path):
    b, mensaje, _ = preparar(tmp_path)
    b.datos.publicaciones["555"] = 42
    canal = MagicMock()
    canal.get_partial_message.return_value.delete = AsyncMock()
    canal.permissions_for.return_value = SimpleNamespace(manage_messages=False)
    b.get_channel = lambda _id: canal

    def evento(usuario):
        return SimpleNamespace(guild_id=1, emoji="🗑️", message_id=555, channel_id=10,
                               user_id=usuario, member=object())

    asyncio.run(b.on_raw_reaction_add(evento(usuario=7)))     # otra persona: no pasa nada
    canal.get_partial_message.return_value.delete.assert_not_awaited()
    asyncio.run(b.on_raw_reaction_add(evento(usuario=42)))    # el autor: se borra
    canal.get_partial_message.return_value.delete.assert_awaited_once()
    assert "555" not in b.datos.publicaciones
