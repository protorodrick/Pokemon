"""Pruebas de reconocimiento de enlaces y de lectura de las respuestas de cada servicio.

Para correrlas:  pip install pytest  y luego  python -m pytest
"""

import asyncio
import sys
from pathlib import Path

import aiohttp
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import extractores as ex  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200


# ------------------------------------------------------------------ enlaces
def test_encontrar_enlaces_limpia_y_detecta_spoiler():
    texto = ("mira esto https://x.com/a/status/1?s=46&t=abc. y <https://bsky.app/profile/a/post/3k> "
             "||https://www.instagram.com/p/ABC123/|| otra vez https://x.com/a/status/1?s=46&t=abc")
    assert ex.encontrar_enlaces(texto) == [
        ("https://x.com/a/status/1?s=46&t=abc", False),
        ("https://bsky.app/profile/a/post/3k", False),
        ("https://www.instagram.com/p/ABC123/", True),
    ]
    assert ex.encontrar_enlaces("") == []
    assert ex.encontrar_enlaces("hola sin enlaces") == []


def test_reconocer_twitter():
    for url, usuario in [
        ("https://x.com/artista/status/1790000000000000001?s=46&t=xyz", "artista"),
        ("https://twitter.com/artista/status/1790000000000000001/photo/2", "artista"),
        ("https://mobile.twitter.com/artista/status/1790000000000000001", "artista"),
        ("https://fxtwitter.com/artista/status/1790000000000000001", "artista"),
        ("https://vxtwitter.com/artista/status/1790000000000000001", "artista"),
        ("https://fixupx.com/artista/status/1790000000000000001", "artista"),
        ("https://x.com/i/web/status/1790000000000000001", "i"),
        ("https://x.com/i/status/1790000000000000001", "i"),
    ]:
        e = ex.reconocer(url)
        assert e and e.tipo == "twitter" and e.id == "1790000000000000001" and e.usuario == usuario, url
    assert ex.reconocer("https://x.com/artista") is None
    assert ex.reconocer("https://fox.com/a/status/123") is None


def test_reconocer_instagram_bluesky_y_otros():
    for url in [
        "https://www.instagram.com/p/C8xYz12AbCd/?igsh=MWQ1ZGUxMzBkMA==",
        "https://instagram.com/reel/C8xYz12AbCd/",
        "https://www.instagram.com/artista/p/C8xYz12AbCd/",
        "https://www.kkinstagram.com/p/C8xYz12AbCd/",
    ]:
        e = ex.reconocer(url)
        assert e and e.tipo == "instagram" and e.id == "C8xYz12AbCd", url
    compartido = ex.reconocer("https://www.instagram.com/share/p/BAxyz123")
    assert compartido and compartido.tipo == "instagram" and compartido.id == ""
    assert ex.reconocer("https://www.instagram.com/artista/") is None

    e = ex.reconocer("https://bsky.app/profile/artista.bsky.social/post/3kabc2def")
    assert e and e.tipo == "bluesky" and e.usuario == "artista.bsky.social" and e.id == "3kabc2def"
    e = ex.reconocer("https://bsky.app/profile/did:plc:abc123/post/3kabc2def")
    assert e and e.usuario == "did:plc:abc123"

    assert ex.reconocer("https://www.deviantart.com/artista/art/Dibujo-123").tipo == "otro"
    assert ex.reconocer("https://artista.tumblr.com/post/123").tipo == "otro"
    assert ex.reconocer("https://www.youtube.com/watch?v=abc") is None
    assert ex.reconocer("https://tenor.com/view/gato-gif-123") is None
    assert ex.reconocer("https://[roto") is None


# ------------------------------------------------------------------ respuestas
def test_fotos_fxembed_v1_y_v2():
    v2 = {"code": 200, "status": {"media": {
        "photos": [{"type": "photo", "url": "https://pbs.twimg.com/media/A.jpg?name=orig"},
                   {"type": "gif", "url": "https://pbs.twimg.com/tweet_video_thumb/B.jpg"}],
        "videos": [{"type": "video", "url": "https://video.twimg.com/v.mp4"}]}}}
    assert ex.fotos_fxembed(v2) == ["https://pbs.twimg.com/media/A.jpg?name=orig"]
    v1 = {"code": 200, "tweet": {"media": {"photos": [{"type": "photo", "url": "https://pbs.twimg.com/media/C.png"}]}}}
    assert ex.fotos_fxembed(v1) == ["https://pbs.twimg.com/media/C.png"]
    solo_all = {"status": {"media": {"all": [{"type": "video", "url": "v"}, {"type": "photo", "url": "p"}]}}}
    assert ex.fotos_fxembed(solo_all) == ["p"]
    assert ex.fotos_fxembed({"status": {"media": None}}) == []
    assert ex.fotos_fxembed({}) == []


def test_fotos_vxtwitter():
    datos = {"media_extended": [{"type": "image", "url": "https://pbs.twimg.com/media/A.jpg"},
                                {"type": "video", "url": "https://video.twimg.com/a.mp4"}]}
    assert ex.fotos_vxtwitter(datos) == ["https://pbs.twimg.com/media/A.jpg"]
    assert ex.fotos_vxtwitter({"mediaURLs": ["https://pbs.twimg.com/media/B.jpg",
                                             "https://video.twimg.com/b.mp4"]}) == ["https://pbs.twimg.com/media/B.jpg"]


def test_fotos_bluesky():
    imagenes = {"$type": "app.bsky.embed.images#view",
                "images": [{"thumb": "t1", "fullsize": "f1"}, {"thumb": "t2", "fullsize": "f2"}]}
    assert ex.fotos_bluesky({"thread": {"post": {"embed": imagenes}}}) == ["f1", "f2"]
    con_cita = {"$type": "app.bsky.embed.recordWithMedia#view", "media": imagenes, "record": {}}
    assert ex.fotos_bluesky({"thread": {"post": {"embed": con_cita}}}) == ["f1", "f2"]
    video = {"$type": "app.bsky.embed.video#view", "playlist": "x.m3u8"}
    assert ex.fotos_bluesky({"thread": {"post": {"embed": video}}}) == []
    assert ex.fotos_bluesky({"thread": {"post": {}}}) == []


def test_imagenes_de_vista_previa():
    pagina = """<html><head>
      <meta content="https://img.ejemplo.com/a.jpg?x=1&amp;y=2" property="og:image" />
      <meta property='og:image:width' content='1200'>
      <meta name="twitter:image" content="https://img.ejemplo.com/tw.jpg">
      <META PROPERTY="og:image" CONTENT="https://img.ejemplo.com/b.png">
    </head></html>"""
    assert ex.imagenes_de_vista_previa(pagina) == ["https://img.ejemplo.com/a.jpg?x=1&y=2",
                                                   "https://img.ejemplo.com/b.png"]
    solo_twitter = '<meta name="twitter:image" content="https://img.ejemplo.com/tw.jpg">'
    assert ex.imagenes_de_vista_previa(solo_twitter) == ["https://img.ejemplo.com/tw.jpg"]
    assert ex.imagenes_de_vista_previa("") == []


def test_codigo_instagram_en_redirecciones():
    recorrido = ["https://www.instagram.com/share/p/BAxyz",
                 "https://www.instagram.com/accounts/login/?next=%2Fp%2FC8xYz12AbCd%2F"]
    assert ex.codigo_instagram_en(recorrido) == "C8xYz12AbCd"
    assert ex.codigo_instagram_en(["https://www.instagram.com/"]) == ""


def test_variantes_de_calidad():
    assert ex.variantes_de_calidad("https://pbs.twimg.com/media/A.jpg?name=orig") == [
        "https://pbs.twimg.com/media/A.jpg?name=orig",
        "https://pbs.twimg.com/media/A.jpg?name=4096x4096",
        "https://pbs.twimg.com/media/A.jpg?name=large",
    ]
    assert ex.variantes_de_calidad("https://pbs.twimg.com/media/A?format=png&name=small")[0] == \
        "https://pbs.twimg.com/media/A?format=png&name=orig"
    assert ex.variantes_de_calidad("https://pbs.twimg.com/media/A.jpg:large")[0] == \
        "https://pbs.twimg.com/media/A.jpg?name=orig"
    assert ex.variantes_de_calidad("https://cdn.bsky.app/img/x@jpeg") == ["https://cdn.bsky.app/img/x@jpeg"]


# ------------------------------------------------------------------ red (servidor falso local)
async def _con_servidor(rutas, prueba):
    app = web.Application()
    for ruta, manejador in rutas.items():
        app.router.add_get(ruta, manejador)
    runner = web.AppRunner(app)
    await runner.setup()
    sitio = web.TCPSite(runner, "127.0.0.1", 0)
    await sitio.start()
    base = f"http://127.0.0.1:{runner.addresses[0][1]}"
    try:
        async with aiohttp.ClientSession() as sesion:
            await prueba(base, ex.Extractor(sesion))
    finally:
        await runner.cleanup()


def _imagen(datos=PNG, tipo="image/png"):
    async def manejador(_):
        return web.Response(body=datos, content_type=tipo)
    return manejador


def _json(datos, estado=200):
    async def manejador(_):
        return web.json_response(datos, status=estado)
    return manejador


def test_twitter_usa_respaldo_y_descarga(monkeypatch):
    async def prueba(base, extractor):
        monkeypatch.setattr(ex, "FXTWITTER_API", base + "/fx")
        monkeypatch.setattr(ex, "VXTWITTER_API", base + "/vx")
        e = ex.reconocer("https://x.com/artista/status/123", spoiler=True)
        imagenes, grandes = await extractor.imagenes_de(e, 10_000_000)
        assert grandes == 0
        assert [i.nombre for i in imagenes] == ["SPOILER_twitter_123_1.png", "SPOILER_twitter_123_2.png"]
        assert imagenes[0].datos == PNG

    async def correr():
        base_rutas = {}

        async def vx(request):
            b = f"http://{request.host}"
            return web.json_response({"media_extended": [
                {"type": "image", "url": b + "/img/1.png"},
                {"type": "video", "url": b + "/img/v.mp4"},
                {"type": "image", "url": b + "/img/2.png"}]})

        base_rutas["/fx/2/status/{id}"] = _json({"code": 500, "message": "API_FAIL"}, 500)
        base_rutas["/fx/{user}/status/{id}"] = _json({"code": 500}, 500)
        base_rutas["/vx/{user}/status/{id}"] = vx
        base_rutas["/img/{n}.png"] = _imagen()
        await _con_servidor(base_rutas, prueba)

    asyncio.run(correr())


def test_fxtwitter_v2_y_gif_rechazado(monkeypatch):
    async def fx(request):
        b = f"http://{request.host}"
        return web.json_response({"code": 200, "status": {"media": {"photos": [
            {"type": "photo", "url": b + "/img/a.jpg"}, {"type": "photo", "url": b + "/img/g.gif"}]}}})

    async def prueba(base, extractor):
        monkeypatch.setattr(ex, "FXTWITTER_API", base + "/fx")
        imagenes, _ = await extractor.imagenes_de(ex.reconocer("https://x.com/a/status/9"), 10_000_000)
        assert [i.nombre for i in imagenes] == ["twitter_9_1.jpg"]

    asyncio.run(_con_servidor({
        "/fx/2/status/{id}": fx,
        "/img/a.jpg": _imagen(b"jpgdata", "image/jpeg"),
        "/img/g.gif": _imagen(b"GIF89a", "image/gif"),
    }, prueba))


def test_imagen_grande_usa_variante_menor(monkeypatch):
    async def prueba(base, extractor):
        monkeypatch.setattr(ex, "variantes_de_calidad",
                            lambda url: [base + "/grande.png", base + "/mediana.png", base + "/chica.png"])
        imagenes, grandes = await extractor.descargar(["x", "y"], limite=1000)
        # presupuesto por imagen = 500 bytes -> solo la chica cabe
        assert [len(i.datos) for i in imagenes] == [100, 100] and grandes == 0

        monkeypatch.setattr(ex, "variantes_de_calidad", lambda url: [base + "/grande.png"])
        imagenes, grandes = await extractor.descargar(["x"], limite=1000)
        assert imagenes == [] and grandes == 1

    asyncio.run(_con_servidor({
        "/grande.png": _imagen(b"g" * 5000),
        "/mediana.png": _imagen(b"m" * 800),
        "/chica.png": _imagen(b"c" * 100),
    }, prueba))


def test_instagram_api_y_espejo(monkeypatch):
    async def api(request):
        b = f"http://{request.host}"
        if request.match_info["codigo"] == "BUENO":
            return web.json_response({"code": 200, "status": {"media": {"photos": [
                {"type": "photo", "url": b + "/img/1.jpg"}, {"type": "photo", "url": b + "/img/2.jpg"}]}}})
        return web.json_response({"code": 500, "status": None}, status=500)

    async def espejo(request):
        b = f"http://{request.host}"
        return web.Response(text=f'<meta property="og:image" content="{b}/img/3.jpg">', content_type="text/html")

    async def prueba(base, extractor):
        monkeypatch.setattr(ex, "ATMOSPHERE_API", base + "/atm")
        monkeypatch.setattr(ex, "ESPEJOS_INSTAGRAM", [base + "/espejo/{codigo}/"])
        imagenes, _ = await extractor.imagenes_de(ex.reconocer("https://www.instagram.com/p/BUENO/"), 10**7)
        assert [i.nombre for i in imagenes] == ["instagram_BUENO_1.jpg", "instagram_BUENO_2.jpg"]
        imagenes, _ = await extractor.imagenes_de(ex.reconocer("https://www.instagram.com/p/MALO/"), 10**7)
        assert [i.nombre for i in imagenes] == ["instagram_MALO_1.jpg"]

    asyncio.run(_con_servidor({
        "/atm/2/instagram/status/{codigo}": api,
        "/espejo/{codigo}/": espejo,
        "/img/{n}.jpg": _imagen(b"jpg", "image/jpeg"),
    }, prueba))


def test_bluesky_resuelve_handle(monkeypatch):
    async def resolver(request):
        assert request.query["handle"] == "artista.bsky.social"
        return web.json_response({"did": "did:plc:xyz"})

    async def hilo(request):
        assert request.query["uri"] == "at://did:plc:xyz/app.bsky.feed.post/3kabc"
        b = f"http://{request.host}"
        return web.json_response({"thread": {"post": {"embed": {
            "$type": "app.bsky.embed.images#view", "images": [{"fullsize": b + "/img/1.jpg"}]}}}})

    async def prueba(base, extractor):
        monkeypatch.setattr(ex, "BSKY_API", base)
        e = ex.reconocer("https://bsky.app/profile/artista.bsky.social/post/3kabc")
        imagenes, _ = await extractor.imagenes_de(e, 10**7)
        assert [i.nombre for i in imagenes] == ["bluesky_3kabc_1.jpg"]

    asyncio.run(_con_servidor({
        "/xrpc/com.atproto.identity.resolveHandle": resolver,
        "/xrpc/app.bsky.feed.getPostThread": hilo,
        "/img/{n}.jpg": _imagen(b"jpg", "image/jpeg"),
    }, prueba))


def test_servicio_caido_no_rompe_nada(monkeypatch):
    async def prueba(base, extractor):
        for nombre in ("FXTWITTER_API", "VXTWITTER_API", "ATMOSPHERE_API", "BSKY_API", "FXBSKY_API"):
            monkeypatch.setattr(ex, nombre, "http://127.0.0.1:9")  # puerto cerrado
        monkeypatch.setattr(ex, "ESPEJOS_INSTAGRAM", ["http://127.0.0.1:9/{codigo}"])
        for url in ["https://x.com/a/status/1", "https://www.instagram.com/p/ABCDE/",
                    "https://bsky.app/profile/a.b/post/3k"]:
            assert await extractor.imagenes_de(ex.reconocer(url), 10**7) == ([], 0)

    asyncio.run(_con_servidor({}, prueba))


def test_pagina_larga_y_otros_sitios(monkeypatch):
    async def pagina(request):
        b = f"http://{request.host}"
        relleno = "<script>" + "x" * 300_000 + "</script>"
        texto = f'<html><head>{relleno}<meta property="og:image" content="{b}/img/1.jpg"></head><body>' + "y" * 10
        return web.Response(text=texto, content_type="text/html")

    async def prueba(base, extractor):
        e = ex.Enlace(base + "/arte/123", "otro", spoiler=False)
        imagenes, _ = await extractor.imagenes_de(e, 10**7)
        assert [i.nombre for i in imagenes] == ["otro_imagen_1.jpg"]

    asyncio.run(_con_servidor({"/arte/123": pagina, "/img/{n}.jpg": _imagen(b"jpg", "image/jpeg")}, prueba))
