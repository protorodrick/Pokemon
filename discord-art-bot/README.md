# 🎨 Bot "Solo Arte" para Discord

Convierte los canales de arte (ya vienen puestos **#arte** y **#arte-nsfw**) en **galerías de solo arte**:

| Lo que alguien envía al canal | Qué pasa |
|---|---|
| Imágenes subidas desde la PC o la galería del celular | ✅ Se quedan tal cual |
| Link de **X/Twitter**, **Instagram**, **TikTok**, **Bluesky**, **pixiv**, **YouTube** (también **Shorts**), **Vimeo**, **Twitch**, **Reddit**, **Tumblr** o cualquier página con botón "Compartir" | 🔄 Se borra el link y aparecen **solo las imágenes, GIFs y videos** del post, con el nombre y la foto de quien lo compartió. Debajo sale un recuadro con la **foto y el nombre del autor original (OP)** y su cuenta, sin link ni texto del post: al hacer clic en el nombre, Discord pregunta si quieres abrir la publicación original |
| Link para compartir un archivo de **iCloud** (Drive, Fotos, álbumes compartidos, Mail Drop), **Google Drive**, **Google Fotos**, **Dropbox**, **OneDrive**, **MediaFire**, **WeTransfer**, **Box**, **pCloud**, **Pixeldrain**, **Telegram** (canales públicos), o un link directo a un archivo de cualquier página | 🔄 Se baja **el archivo de verdad** (no el ícono de "archivo" de la vista previa) y se publica como imagen, `.gif` o video que se reproduce en Discord. Las fotos **HEIC** del iPhone pasan a `.png`/`.jpg` y los videos `.mov` a `.mp4`. El link tiene que ser público ("cualquiera con el link puede verlo"); si no, se borra con un aviso que explica por qué. MEGA no se puede (cifra sus archivos) |
| Link dentro de `\|\|spoiler\|\|` | 🔄 Igual, pero las imágenes/videos salen ocultos como spoiler |
| Imagen + texto | 🔄 Se queda la imagen, se quita el texto |
| Texto, stickers, encuestas, y GIFs o videos **subidos como archivo** | ❌ Se borra, y el bot avisa a la persona con una mención en el canal (que se borra sola a los 8 segundos) y por mensaje privado. Los GIFs y videos solo se aceptan **por link** |
| GIFs de reacción (botón GIF de Discord, Tenor, Giphy) | ❌ Se borran |
| Reacciones a las imágenes | ✅ Funcionan normal |
| Mensajes que ya estaban en el canal, o enviados mientras el bot estaba apagado | 🧹 Al encender el bot (y luego cada 3 minutos) se revisan y se les aplican las mismas reglas. Los mensajes **fijados** nunca se tocan: fija lo que quieras conservar (reglas, anuncios) |
| Publicaciones que el bot hizo antes con una versión vieja y quedaron mal (p. ej. salió la foto de perfil en vez del video, o un GIF quedó como video) | 🔧 Se corrigen solas **en su mismo lugar** (sin moverse ni perder reacciones), una sola vez después de actualizar |

Cada cosa se sube **en su formato real**, para que al guardarla en cualquier dispositivo (PC, Android, iPhone) quede en su categoría:
- **Imágenes** → `.jpg` / `.png` (las `.webp` / `.avif` / `.heic` se pasan a `.png`; si pesan demasiado, a `.jpg`). Si alguien sube con Nitro una imagen más pesada que el límite del servidor junto con texto, se pasa a `.jpg` para que quepa (nunca se pierde).
- **GIFs** → `.gif` de verdad. Los "GIF" de Twitter, Bluesky e Imgur en realidad son videos: el bot los convierte a `.gif`. Un `.webp` animado también pasa a `.gif`. Si un GIF pesa demasiado, se achica pero **sigue siendo `.gif`** (nunca se sube un GIF como video).
- **Videos** → `.mp4` (H.264 + AAC, el formato que abre cualquier dispositivo). Los `.webm`, `.mov`, HEVC, etc. se convierten, y si pesan más de lo que permite el servidor, se comprimen.

> ¿Por qué hace falta un bot? Discord **no tiene** una opción de "solo imágenes": si das permiso de escribir, se puede escribir texto. El bot borra todo lo que no sea imagen y convierte los links en imágenes.

---

## Paso 1 — Crear el bot (5 minutos)

1. Entra a **https://discord.com/developers/applications** y pulsa **New Application**. Ponle un nombre (ej. *Solo Arte*).
2. En el menú izquierdo entra a **Bot**:
   - Pulsa **Reset Token** → **Copy**. Guarda ese texto: es el **token** (no se lo pases a nadie).
   - Baja hasta **Privileged Gateway Intents** y activa **MESSAGE CONTENT INTENT**. Guarda cambios.
3. En el menú izquierdo entra a **OAuth2** → **URL Generator**:
   - En *Scopes* marca **bot**.
   - En *Bot Permissions* marca: **View Channels**, **Send Messages**, **Attach Files**, **Embed Links**, **Read Message History**, **Manage Messages**, **Manage Webhooks**.
   - Copia la URL de abajo, ábrela en el navegador y elige tu servidor. ¡El bot ya está dentro!
4. (Recomendado) De vuelta en **Bot**, desactiva **Public Bot** y guarda: así solo tú puedes agregar el bot a servidores.

## Paso 2 — Copiar el ID del canal

1. En Discord: **Ajustes de usuario → Avanzado → Modo desarrollador** (actívalo).
2. Clic derecho (o mantener presionado en el celular) sobre el canal de arte → **Copiar ID del canal**.

## Paso 3 — Encender el bot

### En Windows (lo más fácil)
1. Instala **Python** desde https://www.python.org/downloads/ (en el instalador marca ✅ **Add Python to PATH**).
2. Descarga esta carpeta `discord-art-bot` (en GitHub: botón verde **Code → Download ZIP**, y descomprime).
3. Haz doble clic en **`iniciar.bat`**. La primera vez te pedirá el **token**: pégalo con clic derecho (o Ctrl+V) y presiona Enter.
   Los canales **#arte** y **#arte-nsfw** ya vienen puestos en el bot; no hay que configurar nada más.
   La primera vez también descarga lo necesario para convertir GIFs y videos (ffmpeg y yt-dlp); tarda un par de minutos.
4. Si falta algo (invitar al bot, activar MESSAGE CONTENT INTENT, token mal copiado), la ventana te dirá exactamente qué hacer y con qué link.
   Cuando veas `Vigilando #tu-canal — todo listo.` ya funciona.

### El bot funciona solo (en segundo plano)
Desde que abres `iniciar.bat` una vez, el bot funciona **sin ninguna ventana**:
- **Arranca solo** cada vez que prendes la PC (al iniciar sesión en Windows). No tienes que abrir nada.
- Si el bot se cierra o falla por cualquier motivo, **se vuelve a abrir solo** en unos segundos.
- La ventana negra de `iniciar.bat` solo **muestra** lo que hace el bot: **puedes cerrarla** cuando quieras y el bot sigue funcionando. Para volver a verla, abre `iniciar.bat` otra vez (eso también reinicia el bot con lo último).
- **La laptop no se duerme mientras el bot está encendido**: ni por inactividad, ni al **cerrar la tapa**, ni con el **botón de encendido**. En esos casos solo se apaga la pantalla, y el bot sigue funcionando con la laptop cerrada. Consejo: presiona **Windows + L** antes de cerrar la tapa para bloquearla.
  - Funciona también con batería. Si prefieres que con batería se duerma como siempre, pon `EVITAR_SUSPENSION=enchufada` en `.env` (o `no` para no cambiar nada).
  - Al apagar el bot con `detener.bat`, los ajustes de energía de Windows vuelven exactamente a como estaban.
  - ⚠️ No la guardes **encendida** en una mochila cerrada (se calienta y gasta batería): para guardarla, usa **Inicio → Suspender** o apágala.
- Lo que **ningún programa puede evitar**: si la laptop se suspende de verdad (Inicio → Suspender, o batería agotada), se apaga o se queda **sin internet**, el bot no puede recibir nada (los mensajes de Discord llegan por internet). Pero **no se pierde nada**: en cuanto vuelve la conexión, el bot se reconecta solo en segundos y arregla todo lo que se publicó mientras tanto.
- **Para apagar el bot de verdad**: doble clic en **`detener.bat`** (también deja de arrancar solo con Windows). Para encenderlo otra vez, abre `iniciar.bat`.
- Todo lo que hace el bot queda guardado en el archivo `bot.log` de la carpeta.

> ⚠️ La carpeta del bot debe quedarse donde está (si la mueves, abre `iniciar.bat` desde el lugar nuevo). Para que funcione aunque esta PC esté apagada, ver el **Paso 5** (servidor gratis).

### En Mac / Linux
Ejecuta `./iniciar.sh` en la terminal (ahí el bot funciona mientras esa terminal esté abierta).

### Canales de arte (solo el dueño del bot los decide)
El bot **no tiene ningún comando** en Discord: ni los admins ni nadie del servidor pueden activarlo en otros canales ni cambiar cómo funciona. Los canales están escritos dentro del bot (`CANALES_FIJOS` en `bot.py`): **#arte** y **#arte-nsfw**. En cualquier otro canal o servidor el bot no hace nada. Si algún día quieres agregar otro canal, pon su ID en `CANALES_ARTE=` del archivo `.env` de tu PC (varios separados por comas) y reinicia el bot.

**Si el canal es privado** (como #arte-nsfw), el bot necesita acceso: clic derecho en el canal → **Editar canal → Permisos → Añadir miembros o roles** → elige el bot → **Listo**. No hace falta reiniciar: el bot lo nota solo en unos 3 minutos y limpia el canal. Si le falta algo, la ventana de `iniciar.bat` te lo dice.

### Actualizar el bot
**Es automático**: el bot busca la última versión solo (cada 6 horas, y cada vez que abres `iniciar.bat`) y se reinicia con ella. Tu token y tus ajustes se conservan. Si cambias algo en `.env`, el bot se reinicia solo para usarlo. Al conectarse, la ventana muestra la versión (`Bot Solo Arte versión ...`).

Si al abrir `iniciar.bat` el bot sale en una ventana que **no** dice "puedes cerrar esta ventana", tienes un `iniciar.bat` antiguo: cierra esa ventana y abre **`actualizar.bat`** una vez.

## Paso 4 — Permisos del canal (recomendado)

Esto evita que la gente vea siquiera la opción de mandar ciertas cosas. En Discord: **Editar canal → Permisos → @everyone**:

| Permiso | Valor |
|---|---|
| Enviar mensajes | ✅ |
| Adjuntar archivos | ✅ |
| Añadir reacciones | ✅ |
| Leer el historial de mensajes | ✅ |
| Insertar enlaces (Embed Links) | ❌ (así los links no muestran vista previa antes de que el bot los convierta) |
| Usar stickers externos | ❌ |
| Crear hilos públicos / privados | ❌ |
| Enviar mensajes de voz | ❌ |
| Crear encuestas | ❌ |
| Usar comandos de aplicación | ❌ (evita `/giphy`, etc.) |

Y en ese mismo canal, agrega el **rol del bot** con: Ver canal, Enviar mensajes, Adjuntar archivos, Insertar enlaces, Gestionar mensajes, Gestionar webhooks y Leer el historial ✅.

## Paso 5 — Servidor gratis 24/7 (Oracle Cloud)

Con un servidor en internet, el bot funciona **siempre**, aunque tu laptop esté apagada. Usamos **Oracle Cloud "Always Free"**: un servidor de verdad, **gratis para siempre**, con hasta 200 GB de disco y 10 TB de transferencia al mes. Es la opción gratuita más potente que existe hoy.

> El servidor no se descarga: vive en internet (en Oracle). Tú solo haces **3 cosas, una sola vez**; todo lo demás lo hacen solos el script y tu laptop.

**Lo difícil de Oracle:** casi nunca tiene libre un servidor gratis justo cuando lo pides ("Out of host capacity"). Por eso **tu laptop se encarga de esperar**: después del paso 3, sigue intentando crearlo sola cada 3 minutos (horas o días si hace falta) mientras el bot funciona normal en la laptop. Cuando lo consigue, instala el bot ahí, apaga el de la laptop y **te avisa por mensaje privado de Discord**. No tienes que volver a entrar a Oracle.

### 1) Crear la cuenta de Oracle (una sola vez, ~15 minutos)
Esto lo tienes que hacer tú: Oracle verifica que eres una persona.
1. Entra a **[signup.oraclecloud.com](https://signup.oraclecloud.com)** (o en [oracle.com/cloud/free](https://www.oracle.com/cloud/free/) → **Start for free**).
2. Llena tus datos y verifica tu correo y teléfono. Te pedirá una **tarjeta de crédito o débito** solo para verificar: puede aparecer un cobro pequeño **temporal** que se devuelve solo. **No cobra nada** mientras no cambies tu cuenta a "Pay As You Go". No aceptan tarjetas prepagadas, virtuales ni de débito con PIN.
3. **Región de inicio (Home Region):** elige la más cercana a ti. **No se puede cambiar después** (el servidor gratis solo se puede crear ahí).
4. Espera el correo de Oracle que dice que tu cuenta está lista (a veces tarda unos minutos).

Los primeros 30 días Oracle además te regala créditos de prueba; cuando terminan, todo lo que creamos sigue funcionando, porque es **Always Free** (gratis para siempre).

### 2) En la laptop: doble clic en `preparar_servidor.bat`
- **Copia** (como un Ctrl+C) **un comando** que lleva tu token, tus ajustes, hasta dónde ya revisó cada canal y una **llave** para que tu laptop pueda pedirle a Oracle el servidor.
- **Abre** la página de Oracle ([cloud.oracle.com](https://cloud.oracle.com)).
- El bot **sigue funcionando** en la laptop.

⚠️ Ese comando lleva tu token: pégalo **solo** en Cloud Shell (paso 3), en ningún otro lugar.

### 3) En la página de Oracle: pegar el comando en Cloud Shell
1. Inicia sesión.
2. Arriba a la derecha, haz clic en el ícono de **herramientas para desarrolladores** (un cuadrito con `>_` o `</>`) → **Cloud Shell**. Abajo se abre una terminal negra (la primera vez tarda un minuto).
3. Haz clic dentro de la terminal y pega con **Ctrl+V** (si no pega: **Ctrl+Shift+V** o clic derecho → **Pegar**; si el navegador pide permiso, acepta). Presiona **Enter**.
4. En 1 o 2 minutos dice **LISTO**. Cierra la página: ya terminaste.

El script crea, solo con cosas **Always Free**, la red del servidor con salida a internet, le da a tu laptop su llave, y le pasa los datos de tu cuenta (no son secretos) con un mensaje privado de Discord que el bot de la laptop lee y borra solo. El bot te escribe: *"Listo: tu laptop ya está buscando un servidor gratis libre en Oracle"*.

Desde ahí, la laptop intenta primero un servidor **Ampere (ARM) de 1 OCPU y 1 GB**, y si no hay, uno **AMD "Micro" de 1 GB** (también gratis; convierte videos más lento), en todas las zonas de tu región. Cuando lo consigue:
1. Te escribe *"¡Conseguí tu servidor gratis en Oracle!"* y apaga el bot de la laptop (para no publicar todo dos veces).
2. El servidor instala el bot solo con tu `.env` (unos 10 minutos). Mientras tanto, lo que se envíe a los canales se arregla en cuanto el bot del servidor se conecta.
3. Te escribe *"✅ El bot ya funciona en tu servidor de Oracle, las 24 horas"*. Desde ahí **la laptop puede dormirse o apagarse** cuando quieras (deja de evitar la suspensión sola).

Si algo falla en la instalación, el bot vuelve solo a la laptop y te manda el error por mensaje privado.

- **Mensaje "El bot no pudo mandarte un mensaje privado"**: en Discord, clic derecho en tu servidor → **Ajustes de privacidad** → activa **Mensajes directos**, y vuelve a pegar el comando.
- **¿Por qué tan poca memoria?** Oracle apaga los servidores gratis que parecen "sin usar" (procesador, red **y memoria** por debajo del 20 % durante 7 días). Con 1 GB, el bot usa más del 20 % de la memoria, así que nunca parece "sin usar". Le sobra: el instalador además le agrega 2 GB de memoria de intercambio. Y si Oracle llegara a apagarlo, tu laptop lo vuelve a encender sola la próxima vez que esté prendida.
- **Volver a pegar el comando nunca estorba**: si el servidor ya existe, le manda tu `.env` de ahora y reinicia el bot. Sirve, por ejemplo, para cambiar el token.

### 4) (Opcional) Manejar el servidor desde la laptop: `servidor.bat`
Ya sabe la **IP del servidor** y tiene la llave para entrar (los guardó tu laptop al crearlo). Si alguna vez la pide, está en el mensaje privado del bot o en Oracle → menú ☰ → Compute → Instances → `solo-arte` → *Public IP address*. Tiene un menú:
1. **Ver lo último que hizo el bot.**
2. **Enviar los ajustes (.env) de esta laptop al servidor.** Cambias `.env` en la laptop como siempre (por ejemplo, para agregar `X_AUTH_TOKEN` o un canal) y lo envías; el bot del servidor se reinicia solo con lo nuevo.
3. **Reiniciar** el bot del servidor.
4. **Apagar** el bot del servidor, para volver a usar la laptop (el de la laptop se enciende solo).
5. **Encender** el bot del servidor (el de la laptop se apaga solo).
6. **Cambiar la IP** guardada.

### Qué hace el servidor solo
- Enciende el bot al prenderse y lo vuelve a abrir si se cierra.
- Se actualiza solo, igual que en la laptop: el bot cada 6 horas, yt-dlp cada día.
- Si se corta internet o Discord, se reconecta solo y arregla lo pendiente.
- Si abres `iniciar.bat` en la laptop por costumbre, te avisa que el bot está en el servidor (para no tener dos).
- Mientras la laptop siga prendiendo de vez en cuando, revisa que el servidor siga encendido; si Oracle lo apagó, lo vuelve a encender y te avisa. Si el servidor dejara de existir, el bot vuelve solo a la laptop y busca otro.

### Diferencias honestas con la laptop
- **YouTube** (y algunas otras páginas) a veces bloquean los servidores de internet. Si pasa, esos links se borran con el aviso de siempre. **X, Bluesky, TikTok, Instagram y pixiv** usan servicios que funcionan igual desde el servidor.
- Si usas `X_AUTH_TOKEN`, X puede pedirle a esa cuenta que confirme el inicio de sesión al verla desde otro lugar. Si deja de funcionar, repite los pasos de "Tweets +18" y envía el `.env` con `servidor.bat` (opción 2).
- Oracle puede suspender cuentas gratis que nunca se usan: entra a [cloud.oracle.com](https://cloud.oracle.com) de vez en cuando (por ejemplo, una vez al mes).

### Otras opciones
- **Tu PC**: ya funciona sola mientras esté prendida (ver "El bot funciona solo").
- **Otros "gratis"** que revisamos y no convienen: Google Cloud (su servidor gratis ahora cobra unos USD 3.65 al mes por la IP), y las páginas de "hosting gratis para bots" (poca memoria para convertir videos, hay que renovarlas a mano cada pocos días y tendrías que darles tu token).
- **Cualquier servidor Linux** (otro proveedor, una Raspberry Pi, una PC vieja con Ubuntu): `sudo bash instalar_servidor.sh` instala todo igual. Antes, copia ahí tu `.env` en `/opt/solo-arte/.env`.

---

## Preguntas frecuentes

**¿Puedo usarlo en más canales o servidores?** Sí, pero solo tú (el dueño) puedes: pon los IDs en `.env` (`CANALES_ARTE=111,222,333`) y reinicia el bot. Si es otro servidor, primero agrega el bot ahí con el link de invitación del Paso 1.

**¿Y si quiero permitir GIFs subidos como archivo?** Pon `PERMITIR_GIFS=si` en `.env`.

**¿Funciona con otras páginas además de X e Instagram?** Sí. **Bluesky** (imágenes originales, galerías de hasta 10 fotos, videos y GIFs, también de cuentas que se ocultan a quien no inició sesión), **pixiv** (imagen completa), y los videos de **YouTube (y Shorts), Vimeo, Twitch, Reddit, Tumblr, Facebook, Streamable** y cientos de páginas más (con yt-dlp). Para cualquier otra página usa la imagen o el video de su vista previa (lo mismo que mostraría Discord). También funcionan los links cortos (t.co, bit.ly, go.bsky.app…) y los links directos a una imagen o video. Si no quieres convertir páginas que no sean X, Bluesky, TikTok, Instagram o pixiv (ni YouTube), pon `VISTA_PREVIA_OTRAS_PAGINAS=no`. Links de Tenor/Giphy (GIFs de reacción) y de canales o listas de YouTube siempre se borran.

**Tweets +18 de X ("Age-restricted adult content")** — X solo muestra esos tweets a cuentas con sesión iniciada, así que ningún servicio público puede sacarlos y el bot borra el link avisando "X solo muestra ese tweet (+18) a cuentas con sesión iniciada". Si quieres que también funcionen (opcional):
1. Usa una cuenta de X **secundaria** (no la principal), mayor de 18, con **Configuración → Privacidad y seguridad → Contenido que ves → "Mostrar contenido multimedia que pueda incluir material delicado"** activado.
2. En la PC, abre **x.com en Chrome** con esa cuenta → presiona **F12** → pestaña **Application** (Aplicación) → a la izquierda **Cookies → https://x.com** → busca la fila **auth_token** y copia su **Value** (un texto de 40 letras y números).
3. En la carpeta del bot, clic derecho en el archivo **`.env`** → **Abrir con → Bloc de notas**. Agrega al final una línea así (sin espacios) y guarda:
   `X_AUTH_TOKEN=el_texto_que_copiaste`
4. El bot se reinicia solo al guardar. Abre `iniciar.bat`: la ventana debe decir **"cuenta de X para tweets +18: ✓"**.

⚠️ El `auth_token` es como la contraseña de esa cuenta: **nunca se lo mandes a nadie** (tampoco por chat a Claude ni a otra IA). Queda solo en tu PC. Si cierras sesión en X desde ese navegador, el token deja de servir y la ventana te lo dirá: repite el paso 2.

**¿Puedo quitar el recuadro del autor original?** Sí: `MOSTRAR_AUTOR_ORIGINAL=no` en `.env`.

**¿Por qué la imagen aparece con la etiqueta "APP"/"BOT" junto al nombre?** Es como Discord marca los mensajes publicados por webhooks; así es como el bot puede publicar la imagen con tu nombre y foto. Las reacciones funcionan igual.

**Limitaciones conocidas**
- **Instagram** bloquea mucho a los bots: el bot usa servicios públicos (kkinstagram, instagramez, ddinstagram…) y solo toma la **primera** imagen o video de un carrusel. A veces no consigue el nombre del autor y solo muestra "@cuenta · Instagram" o "Instagram". Si un día esos servicios dejan de funcionar, el link simplemente se borra.
- **X/Twitter** usa los servicios públicos FxTwitter y vxTwitter (y yt-dlp si ambos fallan); los tweets +18 necesitan `X_AUTH_TOKEN` (ver arriba). Los GIFs de X se publican como **.gif** de verdad; **TikTok** usa tikwm.com (videos sin marca de agua y carruseles de fotos) y yt-dlp de respaldo. Si un tweet cita a otro que tiene el arte, se usa el arte y el autor del tweet citado.
- Si algo falla al publicar (p. ej. Discord no responde), el mensaje original **no se borra**: el bot lo reintenta en las siguientes revisiones (hasta 3 veces) sin publicar nada repetido.
- Las páginas cambian seguido y a veces bloquean descargas (YouTube en especial). yt-dlp (y Deno, que YouTube necesita) se actualizan solos una vez al día y cada vez que abres `iniciar.bat`. Si de un link no se puede sacar nada, se borra y se avisa a la persona. Los videos de YouTube con restricción de edad piden iniciar sesión y no se pueden bajar.
- **Videos largos**: con el límite normal de Discord (10 MB) caben unos **5 minutos** de video (comprimido). Con más mejoras (boosts) del servidor caben videos más largos. Si no cabe, se avisa a la persona.
- El límite de tamaño es el del servidor (10 MB sin mejoras, 50 MB con nivel 2, 100 MB con nivel 3). Los videos más pesados se comprimen; si son tan largos que no caben ni comprimidos, se omiten.
- Convertir GIFs y comprimir videos usa la PC donde corre el bot, y puede tardar unos segundos.
- A lo que ya se convirtió con versiones anteriores del bot no se le puede agregar el autor original, porque el link ya no existe. Tampoco se pueden recuperar los links de solo video que se borraron antes.
- Los links y las imágenes con texto de mensajes **antiguos** se vuelven a publicar como imágenes **al final del canal** (Discord no permite ponerlas en su lugar original) y pierden las reacciones que tenían.
- Nunca hay dos copias del bot a la vez (publicarían todo dos veces): si ya está funcionando, abrirlo otra vez no crea otra.
- Los moderadores también están sujetos a la regla (si necesitan escribir un anuncio ahí, apaguen el bot un momento con `detener.bat` y vuelvan a abrir `iniciar.bat` después; los mensajes fijados nunca se tocan).
