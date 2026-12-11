# 🎨 Bot para el canal de arte

Un bot de Discord que convierte un canal en un canal de **solo imágenes**:

| Si alguien… | El bot… |
|---|---|
| Sube una imagen desde la PC o la galería del celular | La deja tal cual ✅ |
| Comparte un enlace de **X/Twitter**, **Instagram** o **Bluesky** | Borra el enlace y publica **solo las imágenes** de esa publicación, con el nombre y la foto de quien la compartió (sin enlace ni texto) |
| Sube imágenes con texto | Quita el texto y deja las imágenes |
| Escribe texto o manda GIFs, stickers, encuestas, audios o videos | Lo borra y le avisa unos segundos |
| Reacciona a una imagen | Nada: las reacciones funcionan normal 👍 |

Quien compartió una imagen por enlace puede borrarla reaccionando con 🗑️.

---

## Cómo ponerlo (unos 10 minutos, una sola vez)

### Paso 1: crear el bot en Discord

1. Entra a <https://discord.com/developers/applications> e inicia sesión.
2. Pulsa **New Application**, ponle un nombre (por ejemplo `Arte Bot`), acepta las condiciones y pulsa **Create**.
3. En el menú de la izquierda entra a **Bot**.
4. Baja hasta **Privileged Gateway Intents**, activa **MESSAGE CONTENT INTENT** y pulsa **Save Changes**.
5. Más arriba, en la misma página, pulsa **Reset Token**, luego **Yes, do it!** y después **Copy**.
   Ese token es la **contraseña del bot**: no se lo pases a nadie y no lo subas a GitHub.

### Paso 2: descargar el bot

1. Instala Python (solo una vez) desde <https://www.python.org/downloads/>.
   En Windows, en la primera pantalla del instalador **marca la casilla "Add python.exe to PATH"**.
2. Descarga este proyecto: en GitHub, botón verde **Code**, luego **Download ZIP**. Descomprime el ZIP.

### Paso 3: encender el bot

- **Windows:** doble clic en **`iniciar.bat`**.
  Si aparece "Windows protegió su PC", pulsa **Más información** y luego **Ejecutar de todas formas**.
- **Mac / Linux:** abre la Terminal, escribe `bash ` (con un espacio), arrastra el archivo `iniciar.sh` a la ventana y pulsa Enter.

La primera vez tarda un poco porque instala lo necesario. Después **te pedirá el token**: pégalo (en Windows, clic derecho o Ctrl+V) y pulsa Enter.

Cuando veas **✅ Bot encendido**, se abrirá tu navegador con el **enlace para invitarlo**. Si no se abre, cópialo de la ventana. Elige tu servidor y pulsa **Autorizar**. Ese enlace ya trae todos los permisos que el bot necesita.

### Paso 4: activarlo en el canal de arte

En Discord, entra a tu canal de arte y escribe:

```
/arte activar
```

¡Listo! Para comprobar que funciona:
- escribe `hola` en el canal: se borrará;
- sube una imagen: se queda;
- pega el enlace de un tweet con imágenes: se convierte en sus imágenes.

> **Ojo:** el bot también borra los mensajes de los administradores, así puedes probarlo tú mismo. Si prefieres que los moderadores puedan escribir, mira los [Ajustes](#ajustes).

---

## Comandos

Solo los puede usar quien tenga el permiso **Gestionar canales**.

| Comando | Qué hace |
|---|---|
| `/arte activar` | Convierte el canal en canal de solo imágenes. Puedes elegir otro canal con la opción `canal`. |
| `/arte desactivar` | Lo vuelve a dejar como estaba. |
| `/arte estado` | Muestra qué canales están activados y si al bot le falta algún permiso. |

---

## Preguntas frecuentes

**¿Tengo que dejar la ventana abierta?**
Sí. El bot solo funciona mientras esa ventana esté abierta y la computadora encendida y con internet.
Para tenerlo encendido siempre (24/7) puedes:
- dejarlo en una computadora que esté siempre prendida, o
- subirlo a un servicio de *hosting de bots de Discord*. Sube `bot.py`, `extractores.py` y `requirements.txt`, pon como comando de inicio `python bot.py` y crea una variable de entorno `DISCORD_TOKEN` con tu token. El servicio debe conservar el archivo `datos.json`; si lo pierde, tendrás que volver a usar `/arte activar`.

**¿Cómo borro una imagen que compartí con un enlace?**
Reacciona a la imagen con 🗑️. Como el bot la publica a tu nombre, no se puede borrar de la forma normal. Los moderadores sí pueden borrarla de la forma normal.

**Un enlace no se convirtió en imagen.**
Puede que la publicación sea privada, esté borrada o tenga solo video o texto. Instagram es lo que más falla, porque bloquea a quien no inicia sesión. En ese caso descarga la imagen y súbela directamente.

**¿Qué sitios funcionan?**
X/Twitter, Instagram y Bluesky (todas las imágenes de la publicación). De DeviantArt, ArtStation y Tumblr toma la imagen principal.

**Dice "el token no es válido".**
El bot borra el token guardado. Vuelve a abrirlo y pega el token correcto. Si no lo tienes, pulsa otra vez **Reset Token** en el portal de Discord.

**Dice que falta "MESSAGE CONTENT INTENT".**
Te faltó el punto 4 del Paso 1.

**No me aparece `/arte`.**
Espera un minuto o reinicia Discord (Ctrl+R). Necesitas el permiso **Gestionar canales**.

**Un moderador no puede usar `/arte` dentro del canal de arte.**
Es normal: en ese canal se quitan los comandos de apps (así nadie manda GIFs con `/giphy`). Los administradores sí pueden. Los demás pueden escribirlo desde otro canal eligiendo el canal, por ejemplo `/arte desactivar canal:#arte`.

**¿Dónde se guarda el token?**
En el archivo `.env` de la carpeta del bot. No lo compartas. Este proyecto ya está configurado para que ese archivo **nunca se suba a GitHub**. Si crees que alguien lo vio, pulsa **Reset Token** en el portal y vuelve a pegarlo.

---

## Ajustes

Abre `bot.py` con el Bloc de notas. Arriba hay una sección **AJUSTES**:

| Ajuste | Qué hace | Por defecto |
|---|---|---|
| `PERMITIR_GIFS` | `True` deja subir archivos `.gif` (por ejemplo, animaciones propias) | `False` |
| `MOSTRAR_AVISOS` | Avisa unos segundos cuando borra un mensaje | `True` |
| `SEGUNDOS_AVISO` | Cuánto dura ese aviso | `8` |
| `MOSTRAR_FUENTE` | `True` pone un enlace pequeñito "fuente" debajo de las imágenes que vienen de enlaces | `False` |
| `IGNORAR_MODERADORES` | `True` deja escribir libremente a quien puede "Gestionar mensajes" | `False` |

Guarda el archivo, cierra la ventana del bot y vuelve a abrir `iniciar.bat`.

---

## Qué cambia en los permisos del canal

Al usar `/arte activar`, el bot le quita a **@everyone**, solo en ese canal, estos permisos: insertar enlaces (vistas previas), usar comandos de aplicaciones, usar apps externas, usar stickers externos, enviar mensajes de voz, crear encuestas, mensajes de texto a voz, crear hilos y usar actividades.

No toca **Enviar mensajes** ni **Adjuntar archivos** (hacen falta para subir imágenes). Tampoco toca **Añadir reacciones** ni **Usar emojis externos**.

`/arte desactivar` devuelve esos permisos a como estaban. Si el bot no tiene el permiso **Gestionar roles**, no cambia permisos, pero igual borra todo lo que no sea imagen.

---

## Para quien sepa programar

- `bot.py`: el bot de Discord (discord.py), los comandos `/arte` y las reglas del canal.
- `extractores.py`: convierte enlaces en imágenes. Usa la API de [FxTwitter/FxEmbed](https://github.com/FxEmbed/FxEmbed) para X e Instagram, vxTwitter como respaldo, la API pública de Bluesky y, como último recurso para Instagram, la vista previa de kkinstagram.
- Pruebas: `pip install pytest` y luego `python -m pytest`.
