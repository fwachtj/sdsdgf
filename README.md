# Bot de fotos para Discord en Vercel

Publica fotos en un canal específico de Discord.

- `/enviar_foto` muestra un embed que te pide las fotos: pulsas el botón, las adjuntas en un
  formulario (hasta 10, con un mensaje opcional) y el bot las publica en el canal
- `/foto` publica una foto al azar de la carpeta `fotos/`
- `/foto_url` publica una imagen a partir de un enlace directo
- Una foto automática al día (Vercel Cron, ver `vercel.json`)

## Cómo funciona `/enviar_foto`

1. Escribes `/enviar_foto`. El bot responde con un embed (solo lo ves tú) que indica en qué canal
   se publicarán las fotos y trae el botón **Subir fotos**.
2. Al pulsarlo se abre un formulario de Discord: adjuntas hasta 10 imágenes y, si quieres, escribes
   un mensaje que las acompañe.
3. Al enviarlo, el bot publica todas las fotos juntas, en un solo mensaje, en el canal configurado
   (`CHANNEL_ID`). El embed pasa a mostrar **✅ ¡Listo!** (o el motivo del error, con un botón para
   reintentar) y el botón sigue ahí por si quieres subir más.

Un bot en Vercel no puede quedarse "escuchando" el chat esperando que mandes las fotos, por eso se
piden con un botón y un formulario en vez de pedirte que las escribas en el canal.

**Límites:** hasta 10 fotos por envío (PNG, JPG, GIF o WEBP), máximo 20 MB por foto y 24 MB en total.
Discord da solo 3 segundos para responder y en ese tiempo el bot descarga y vuelve a publicar las
fotos; con muchas fotos muy pesadas puede no alcanzar y Discord mostrará un error aunque las fotos
lleguen al canal. Si te pasa, súbelas en tandas más pequeñas.

El mensaje opcional nunca menciona a nadie: `@everyone`, roles y usuarios se ven como texto sin avisar.

## Si ya tenías el bot desplegado

Sube estos cambios a Vercel (nuevo despliegue) y vuelve a ejecutar `python register_commands.py`:
`/enviar_foto` cambió y Discord solo se entera al registrar los comandos otra vez. No hay que tocar
las variables de entorno ni la Interactions Endpoint URL.

## Despliegue

1. Sube esta carpeta a un repositorio de GitHub e impórtalo en https://vercel.com/new
   (o ejecuta `vercel --prod` dentro de la carpeta si usas la CLI de Vercel).
2. En Vercel → Settings → Environment Variables agrega:

   | Variable | Dónde obtenerla |
   |---|---|
   | `DISCORD_PUBLIC_KEY` | Developer Portal → tu aplicación → General Information → Public Key |
   | `DISCORD_TOKEN` | Developer Portal → Bot → Reset Token |
   | `CHANNEL_ID` | Discord (Modo desarrollador) → clic derecho en el canal → Copiar ID del canal |
   | `CRON_SECRET` | Un texto aleatorio de 16+ caracteres (solo letras y números) |

   Después haz un nuevo despliegue (Deployments → Redeploy) para que las variables se apliquen.
3. En el Developer Portal → General Information → **Interactions Endpoint URL** pega
   `https://TU-PROYECTO.vercel.app/api/interactions` y guarda (Discord comprueba que responde).
4. En tu computador: `pip install requests` y luego `python register_commands.py`
   (te pide el Application ID y el token del bot).
5. Si aún no lo hiciste, invita el bot al servidor: scopes `bot` y `applications.commands`;
   permisos View Channels, Send Messages, Attach Files y Embed Links.
6. Prueba `/foto` en Discord. El bot se verá "desconectado" en la lista de miembros: es normal.

## Fotos

Pon tus imágenes en `fotos/` (png, jpg, jpeg, gif, webp) y vuelve a desplegar. Puedes borrar `ejemplo.png`.

## Foto automática

`vercel.json` programa `/api/cron` con `0 12 * * *` (todos los días a las 12:00 UTC).
En el plan gratuito (Hobby) Vercel solo permite una ejecución al día y puede lanzarla en cualquier
momento dentro de esa hora; con Pro puedes programarla con más frecuencia. Los crons solo corren
en el despliegue de producción.

Prueba manual:

    curl -H "Authorization: Bearer TU_CRON_SECRET" https://TU-PROYECTO.vercel.app/api/cron

## Comandos y permisos

Por defecto solo los usa quien tenga el permiso "Gestionar mensajes" (Ajustes del servidor →
Integraciones). Si cambias los comandos en `register_commands.py`, vuelve a ejecutarlo.
