# 🎨 Bot "Solo Arte" para Discord

Convierte uno o varios canales (en uno o varios servidores) en **galerías de solo arte**:

| Lo que alguien envía al canal | Qué pasa |
|---|---|
| Imágenes subidas desde la PC o la galería del celular | ✅ Se quedan tal cual |
| Link de **X/Twitter**, **Instagram**, **TikTok** o cualquier página (botón "Compartir") | 🔄 Se borra el link y aparecen **solo las imágenes, GIFs y videos** del post, con el nombre y la foto de quien lo compartió. Debajo sale un recuadro con la **foto y el nombre del autor original (OP)**: al hacer clic, Discord pregunta si quieres abrir la publicación original |
| Imagen + texto | 🔄 Se queda la imagen, se quita el texto |
| Texto, stickers, encuestas, y GIFs o videos **subidos como archivo** | ❌ Se borra, y el bot avisa a la persona con una mención en el canal (que se borra sola a los 8 segundos) y por mensaje privado. Los GIFs y videos solo se aceptan **por link** |
| GIFs de reacción (botón GIF de Discord, Tenor, Giphy) | ❌ Se borran |
| Reacciones a las imágenes | ✅ Funcionan normal |
| Mensajes que ya estaban en el canal, o enviados mientras el bot estaba apagado | 🧹 Al encender el bot se revisan y se les aplican las mismas reglas (los mensajes **fijados** nunca se tocan) |

Cada cosa se sube **en su formato real**, para que al guardarla en cualquier dispositivo quede en su categoría: imágenes como `.jpg`/`.png`, GIFs como `.gif` de verdad (los "GIF" de Twitter son videos: el bot los convierte a `.gif`) y videos como `.mp4`. Si un video pesa más de lo que permite el servidor, el bot lo comprime.

> ¿Por qué hace falta un bot? Discord **no tiene** una opción de "solo imágenes": si das permiso de escribir, se puede escribir texto. El bot borra todo lo que no sea imagen y convierte los links en imágenes.

---

## Paso 1 — Crear el bot (5 minutos)

1. Entra a **https://discord.com/developers/applications** y pulsa **New Application**. Ponle un nombre (ej. *Solo Arte*).
2. En el menú izquierdo entra a **Bot**:
   - Pulsa **Reset Token** → **Copy**. Guarda ese texto: es el **token** (no se lo pases a nadie).
   - Baja hasta **Privileged Gateway Intents** y activa **MESSAGE CONTENT INTENT**. Guarda cambios.
3. En el menú izquierdo entra a **OAuth2** → **URL Generator**:
   - En *Scopes* marca **bot**.
   - En *Bot Permissions* marca: **View Channels**, **Send Messages**, **Attach Files**, **Read Message History**, **Manage Messages**, **Manage Webhooks**.
   - Copia la URL de abajo, ábrela en el navegador y elige tu servidor. ¡El bot ya está dentro!

## Paso 2 — Copiar el ID del canal

1. En Discord: **Ajustes de usuario → Avanzado → Modo desarrollador** (actívalo).
2. Clic derecho (o mantener presionado en el celular) sobre el canal de arte → **Copiar ID del canal**.

## Paso 3 — Encender el bot

### En Windows (lo más fácil)
1. Instala **Python** desde https://www.python.org/downloads/ (en el instalador marca ✅ **Add Python to PATH**).
2. Descarga esta carpeta `discord-art-bot` (en GitHub: botón verde **Code → Download ZIP**, y descomprime).
3. Haz doble clic en **`iniciar.bat`**. La primera vez te pedirá el **token**: pégalo con clic derecho (o Ctrl+V) y presiona Enter.
   El ID del canal de arte ya viene puesto (`CANALES_ARTE` en `.env.example`); si cambia, edítalo en el archivo `.env`.
4. Si falta algo (invitar al bot, activar MESSAGE CONTENT INTENT, token mal copiado), la ventana te dirá exactamente qué hacer y con qué link.
   Cuando veas `Vigilando #tu-canal — todo listo.` ya funciona.

### En Mac / Linux
Igual, pero ejecuta `./iniciar.sh` en la terminal.

> ⚠️ El bot solo funciona **mientras esa ventana esté abierta**. Si quieren que esté encendido 24/7 sin dejar una PC prendida, ver el **Paso 5**.

### Activar más canales (o en otro servidor)
1. Si el canal está en **otro servidor**, primero agrega el bot ahí con el link de invitación que aparece en la ventana negra al encenderlo.
2. Dentro del canal, escribe **`/solo-arte`**, elige **activar** en la lista que aparece arriba del cuadro de texto y presiona Enter (hay que tener permiso de *Gestionar canales*). Si la lista no aparece y se envía como mensaje normal, también funciona: el bot lo reconoce, lo borra y activa el canal.
   - Por defecto también limpia los mensajes que ya había. Si no quieres eso, elige `limpiar_mensajes_anteriores: False`.
3. Otros comandos: **`/solo-arte estado`** (qué canales están activos y si les falta algún permiso) y **`/solo-arte desactivar`**.

### Actualizar el bot
Cierra la ventana del bot y haz doble clic en **`actualizar.bat`**: descarga la última versión (tu token se conserva) y vuelve a encender el bot.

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

## Paso 5 — Tenerlo encendido 24/7 (opcional)

Cualquier sitio que corra Python sirve. Opciones comunes:
- **Una PC o Raspberry Pi que siempre esté prendida** (gratis): solo deja corriendo `iniciar.bat` / `iniciar.sh`.
- **Hosting de bots** (hay planes gratis o de ~1 USD/mes, ej. servicios de "Discord bot hosting" o un VPS pequeño): subes los archivos de esta carpeta, pones las variables `DISCORD_TOKEN` y `CANALES_ARTE` en su panel, y el comando de inicio es `python bot.py`.

---

## Preguntas frecuentes

**¿Puedo usarlo en varios canales o servidores?** Sí: escribe `/solo-arte activar` dentro de cada canal. (También se pueden poner los IDs en `.env`: `CANALES_ARTE=111,222,333`.)

**¿Y si quiero permitir GIFs subidos como archivo?** Pon `PERMITIR_GIFS=si` en `.env`.

**¿Funciona con otras páginas además de X e Instagram?** Sí: para cualquier link (Bluesky, Pixiv, Tumblr, DeviantArt...) usa la imagen o el video de vista previa de la página. Si no quieres eso, pon `VISTA_PREVIA_OTRAS_PAGINAS=no`. Links de Tenor/Giphy siempre se borran.

**¿Puedo quitar el recuadro del autor original?** Sí: `MOSTRAR_AUTOR_ORIGINAL=no` en `.env`.

**¿Por qué la imagen aparece con la etiqueta "APP"/"BOT" junto al nombre?** Es como Discord marca los mensajes publicados por webhooks; así es como el bot puede publicar la imagen con tu nombre y foto. Las reacciones funcionan igual.

**Limitaciones conocidas**
- **Instagram** bloquea mucho a los bots: el bot usa servicios públicos (kkinstagram, instagramez, ddinstagram…) y solo toma la **primera** imagen o video de un carrusel. A veces no consigue el nombre del autor y solo muestra "@cuenta · Instagram" o "Instagram". Si un día esos servicios dejan de funcionar, el link simplemente se borra.
- **X/Twitter** usa los servicios públicos FxTwitter y vxTwitter; **TikTok** usa tikwm.com (videos sin marca de agua y carruseles de fotos).
- **YouTube** y otras páginas cuyos videos no se pueden descargar: el link se borra.
- El límite de tamaño es el del servidor (10 MB sin mejoras, 50 MB con nivel 2, 100 MB con nivel 3). Los videos más pesados se comprimen; si son tan largos que no caben ni comprimidos, se omiten.
- Convertir GIFs y comprimir videos usa la PC donde corre el bot, y puede tardar unos segundos.
- A lo que ya se convirtió con versiones anteriores del bot no se le puede agregar el autor original, porque el link ya no existe. Tampoco se pueden recuperar los links de solo video que se borraron antes.
- Los links y las imágenes con texto de mensajes **antiguos** se vuelven a publicar como imágenes **al final del canal** (Discord no permite ponerlas en su lugar original) y pierden las reacciones que tenían.
- No abras el bot dos veces a la vez: si lo intentas, la segunda ventana te avisará y no arrancará.
- Los moderadores también están sujetos a la regla (si necesitan escribir un anuncio ahí, apaguen el bot un momento).
