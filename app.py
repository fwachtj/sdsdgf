"""
Bot de Discord para Vercel: publica fotos en un canal específico.

Vercel ejecuta funciones que se encienden y apagan, así que no puede mantener la conexión
permanente que usaba bot.py. Este proyecto usa en su lugar el modelo HTTP de Discord:

  POST /api/interactions  Discord envía aquí cada slash command, botón y formulario
  GET  /api/cron          Vercel Cron la llama para publicar una foto automática (ver vercel.json)

Cómo pide las fotos /enviar_foto: con este modelo el bot no puede quedarse "esperando" mensajes
en el chat, así que usa un formulario de Discord con subida de archivos:
  1. El comando responde con un embed (solo lo ve quien lo usó) que pide las fotos y trae un botón.
  2. El botón abre un formulario donde se adjuntan hasta 10 imágenes y un texto opcional.
  3. Al enviarlo, el bot publica las fotos en CHANNEL_ID y actualiza el mismo embed con el resultado.

Variables de entorno (Vercel -> Settings -> Environment Variables):
  DISCORD_PUBLIC_KEY  Public Key de tu aplicación (Developer Portal -> General Information)
  DISCORD_TOKEN       Token del bot
  CHANNEL_ID          ID del canal donde se publican las fotos
  CRON_SECRET         Texto aleatorio (16+ caracteres, solo letras y números) que protege /api/cron
"""

import hmac
import json
import mimetypes
import os
import random
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from flask import Flask, jsonify, request
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

app = Flask(__name__)

DISCORD_API = "https://discord.com/api/v10"
USER_AGENT = "DiscordBot (https://vercel.com, 1.0)"
PHOTOS_DIR = Path(__file__).resolve().parent / "fotos"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

MB = 1024 * 1024
MAX_PHOTOS = 10  # máximo de archivos por mensaje (y por formulario) en Discord
MAX_IMAGE_BYTES = 20 * MB  # límite de subida por archivo (Discord lo subió de 10 a 20 MiB en sept. 2026)
MAX_TOTAL_BYTES = 24 * MB  # Discord rechaza peticiones de más de 25 MiB en total
TIMEOUT = 2  # segundos: Discord exige responder a cada interacción en menos de 3
EPHEMERAL = 64  # la respuesta solo la ve quien usó el comando

# Tipos de interacción que Discord envía a /api/interactions
PING, APPLICATION_COMMAND, MESSAGE_COMPONENT, MODAL_SUBMIT = 1, 2, 3, 5
# Tipos de respuesta que el bot devuelve
PONG, CHANNEL_MESSAGE, UPDATE_MESSAGE, MODAL = 1, 4, 7, 9
# Tipos de componente
ACTION_ROW, BUTTON, TEXT_INPUT, LABEL, FILE_UPLOAD = 1, 2, 4, 18, 19

UPLOAD_BUTTON = "subir_fotos"  # custom_id del botón del embed
UPLOAD_MODAL = "formulario_fotos"  # custom_id del formulario
BLURPLE, GREEN, RED = 0x5865F2, 0x57F287, 0xED4245  # colores del embed


class BotError(Exception):
    """Error con un mensaje pensado para mostrárselo a quien usó el comando."""


def env(name: str) -> str:
    return os.environ.get(name, "").strip()


def signature_is_valid(body: bytes, signature: str, timestamp: str) -> bool:
    """Comprueba que la petición viene realmente de Discord (firma Ed25519)."""
    try:
        VerifyKey(bytes.fromhex(env("DISCORD_PUBLIC_KEY"))).verify(
            timestamp.encode() + body, bytes.fromhex(signature)
        )
        return True
    except (BadSignatureError, ValueError):
        return False


def random_photo() -> Path:
    photos = [p for p in PHOTOS_DIR.glob("*") if p.suffix.lower() in IMAGE_EXTENSIONS]
    if not photos:
        raise BotError("No hay fotos en la carpeta `fotos/` del proyecto.")
    return random.choice(photos)


def photo_file(path: Path) -> tuple:
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return (path.name, path.read_bytes(), mime)


def discord_error(r: requests.Response) -> BotError:
    """Traduce los errores más comunes de Discord a un mensaje entendible."""
    try:
        body = r.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    # 40005 = petición demasiado grande, 50045 = archivo más grande de lo permitido
    if r.status_code == 413 or body.get("code") in (40005, 50045):
        return BotError("Las fotos pesan demasiado para este servidor. Prueba con menos fotos o más livianas.")
    messages = {
        401: "El token del bot no es válido (revisa DISCORD_TOKEN).",
        403: "El bot no puede publicar en ese canal. Revisa que esté en el servidor y que tenga "
        "permiso para ver el canal, enviar mensajes, adjuntar archivos e insertar enlaces.",
        404: "No encuentro el canal (revisa CHANNEL_ID).",
        429: "Discord está limitando los envíos. Inténtalo de nuevo en unos segundos.",
    }
    return BotError(messages.get(r.status_code, f"Discord respondió {r.status_code}: {body.get('message', '')}"))


def ensure_configured() -> None:
    if not env("DISCORD_TOKEN") or not env("CHANNEL_ID"):
        raise BotError("Faltan las variables DISCORD_TOKEN o CHANNEL_ID en Vercel.")


def post_to_channel(content=None, embed=None, files=None) -> None:
    """Publica un mensaje en el canal destino. `files` es una lista de tuplas (nombre, bytes, tipo)."""
    ensure_configured()

    # allowed_mentions vacío: el texto que escribe quien usa el bot nunca menciona a nadie (@everyone, roles...)
    payload = {"allowed_mentions": {"parse": []}}
    if content:
        payload["content"] = content
    if embed:
        payload["embeds"] = [embed]

    url = f"{DISCORD_API}/channels/{env('CHANNEL_ID')}/messages"
    headers = {"Authorization": f"Bot {env('DISCORD_TOKEN')}", "User-Agent": USER_AGENT}
    try:
        if files:
            r = requests.post(
                url,
                headers=headers,
                data={"payload_json": json.dumps(payload)},
                files={f"files[{i}]": f for i, f in enumerate(files)},
                timeout=TIMEOUT,
            )
        else:
            r = requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
    except requests.RequestException:
        raise BotError("No pude comunicarme con Discord. Inténtalo de nuevo.") from None
    if not r.ok:
        raise discord_error(r)


# --------------------------------------------------------------------------------------
# /enviar_foto: embed -> botón -> formulario -> fotos en el canal
# --------------------------------------------------------------------------------------


def panel(title: str, text: str, color: int, button: str = "Subir fotos", footer: str = "") -> dict:
    """Mensaje con un embed y el botón que abre el formulario de subida."""
    embed = {"title": title, "description": text, "color": color}
    if footer:
        embed["footer"] = {"text": footer}
    return {
        "embeds": [embed],
        "components": [
            {
                "type": ACTION_ROW,
                "components": [
                    {
                        "type": BUTTON,
                        "style": 1,  # azul (primary)
                        "custom_id": UPLOAD_BUTTON,
                        "label": button,
                        "emoji": {"name": "📸"},
                    }
                ],
            }
        ],
    }


def intro_panel() -> dict:
    """El embed que pide las fotos (es lo primero que se ve al usar /enviar_foto)."""
    return panel(
        "📸 Subir fotos",
        "Pulsa **Subir fotos** y adjunta tus imágenes en el formulario que se abre.\n"
        f"Se publicarán en <#{env('CHANNEL_ID')}>.",
        BLURPLE,
        footer=f"Hasta {MAX_PHOTOS} fotos por envío · PNG, JPG, GIF o WEBP · máx. {MAX_IMAGE_BYTES // MB} MB cada una",
    )


def upload_modal() -> dict:
    """El formulario con el campo para adjuntar las fotos y un mensaje opcional."""
    return {
        "type": MODAL,
        "data": {
            "custom_id": UPLOAD_MODAL,
            "title": "Subir fotos",
            "components": [
                {
                    "type": LABEL,
                    "label": "Fotos",
                    "description": f"Hasta {MAX_PHOTOS} imágenes (PNG, JPG, GIF o WEBP)",
                    "component": {
                        "type": FILE_UPLOAD,
                        "custom_id": "fotos",
                        "min_values": 1,
                        "max_values": MAX_PHOTOS,
                        "required": True,
                        "file_types": ["image"],
                    },
                },
                {
                    "type": LABEL,
                    "label": "Mensaje (opcional)",
                    "description": "Texto que acompañará a las fotos en el canal",
                    "component": {
                        "type": TEXT_INPUT,
                        "custom_id": "mensaje",
                        "style": 2,  # párrafo
                        "required": False,
                        "max_length": 1000,
                        "placeholder": "Escribe algo para acompañar las fotos…",
                    },
                },
            ],
        },
    }


def modal_fields(components: list) -> dict:
    """Aplana los componentes de un formulario enviado y devuelve {custom_id: componente}."""
    fields = {}
    for c in components:
        if "custom_id" in c:
            fields[c["custom_id"]] = c
        children = [c["component"]] if "component" in c else c.get("components", [])
        fields.update(modal_fields(children))
    return fields


def collect_photos(fields: dict, resolved: dict) -> list:
    """Saca del formulario las fotos subidas y comprueba que Discord las aceptará."""
    ids = fields.get("fotos", {}).get("values", [])
    uploaded = resolved.get("attachments", {})
    attachments = [uploaded[i] for i in ids if i in uploaded]

    if not attachments:
        raise BotError("No recibí ninguna foto. Inténtalo de nuevo.")
    if len(attachments) > MAX_PHOTOS:
        raise BotError(f"Máximo {MAX_PHOTOS} fotos por envío.")

    photos, total = [], 0
    for a in attachments:
        name = a.get("filename", "foto")
        content_type = a.get("content_type") or mimetypes.guess_type(name)[0] or ""
        if not content_type.startswith("image/"):
            raise BotError(f"`{name}` no es una imagen.")
        size = a.get("size", 0)
        if size > MAX_IMAGE_BYTES:
            raise BotError(f"`{name}` pesa demasiado (máximo {MAX_IMAGE_BYTES // MB} MB por foto).")
        total += size
        photos.append({"name": name, "type": content_type, "url": a["url"]})

    if total > MAX_TOTAL_BYTES:
        raise BotError(
            f"Las fotos pesan demasiado en conjunto (máximo {MAX_TOTAL_BYTES // MB} MB por envío). "
            "Súbelas en dos tandas."
        )
    return photos


def download_photos(photos: list) -> list:
    """Descarga las fotos en paralelo (Discord solo da 3 s para responder) y las deja listas para reenviar."""

    def fetch(photo: dict) -> tuple:
        try:
            r = requests.get(photo["url"], timeout=TIMEOUT)
            r.raise_for_status()
        except requests.RequestException:
            raise BotError(f"No pude descargar `{photo['name']}`.") from None
        return (photo["name"], r.content, photo["type"])

    with ThreadPoolExecutor(max_workers=len(photos)) as pool:
        return list(pool.map(fetch, photos))


def expired_reply() -> dict:
    return {
        "type": CHANNEL_MESSAGE,
        "data": {"content": "❌ Este botón ya no funciona. Vuelve a usar el comando.", "flags": EPHEMERAL},
    }


# --------------------------------------------------------------------------------------
# Interacciones de Discord
# --------------------------------------------------------------------------------------


def run_command(name: str, options: dict) -> None:
    if name == "foto":
        post_to_channel(files=[photo_file(random_photo())])

    elif name == "foto_url":
        url = options["url"]
        if not url.startswith(("http://", "https://")):
            raise BotError("El enlace debe empezar con http:// o https://")
        post_to_channel(content=options.get("mensaje"), embed={"image": {"url": url}})

    else:
        raise BotError("Comando desconocido. Vuelve a ejecutar register_commands.py.")


def on_command(interaction: dict) -> dict:
    """Un slash command: /enviar_foto muestra el embed; los demás publican directamente."""
    data = interaction["data"]
    options = {o["name"]: o["value"] for o in data.get("options", [])}
    try:
        if data["name"] == "enviar_foto":
            ensure_configured()
            return {"type": CHANNEL_MESSAGE, "data": {**intro_panel(), "flags": EPHEMERAL}}
        run_command(data["name"], options)
        text = f"✅ Enviado a <#{env('CHANNEL_ID')}>"
    except BotError as e:
        text = f"❌ {e}"
    return {"type": CHANNEL_MESSAGE, "data": {"content": text, "flags": EPHEMERAL}}


def on_component(interaction: dict) -> dict:
    """El botón del embed: abre el formulario para adjuntar las fotos."""
    if interaction["data"]["custom_id"] != UPLOAD_BUTTON:
        return expired_reply()
    return upload_modal()


def on_modal(interaction: dict) -> dict:
    """El formulario enviado: publica las fotos y actualiza el embed con el resultado."""
    data = interaction["data"]
    if data["custom_id"] != UPLOAD_MODAL:
        return expired_reply()
    try:
        fields = modal_fields(data.get("components", []))
        photos = collect_photos(fields, data.get("resolved", {}))
        message = (fields.get("mensaje", {}).get("value") or "").strip()
        post_to_channel(content=message or None, files=download_photos(photos))
    except BotError as e:
        result = panel("❌ No se pudo enviar", str(e), RED, button="Intentar de nuevo")
    else:
        n = len(photos)
        done = "Se publicó **1** foto" if n == 1 else f"Se publicaron **{n}** fotos"
        result = panel("✅ ¡Listo!", f"{done} en <#{env('CHANNEL_ID')}>.", GREEN, button="Subir más fotos")
    return {"type": UPDATE_MESSAGE, "data": result}


HANDLERS = {APPLICATION_COMMAND: on_command, MESSAGE_COMPONENT: on_component, MODAL_SUBMIT: on_modal}


@app.get("/")
def home():
    return "Bot de fotos activo ✅"


@app.post("/api/interactions")
def interactions():
    body = request.get_data()  # el cuerpo sin modificar: es lo que Discord firma
    if not signature_is_valid(
        body,
        request.headers.get("X-Signature-Ed25519", ""),
        request.headers.get("X-Signature-Timestamp", ""),
    ):
        return "invalid request signature", 401

    interaction = json.loads(body)
    if interaction["type"] == PING:  # así comprueba Discord que la URL funciona
        return jsonify(type=PONG)
    handler = HANDLERS.get(interaction["type"])
    if handler is None:
        return "", 400
    return jsonify(handler(interaction))


@app.get("/api/cron")
def cron():
    """La llama Vercel Cron: Vercel envía `Authorization: Bearer <CRON_SECRET>`."""
    secret = env("CRON_SECRET")
    sent = request.headers.get("Authorization", "")
    if not secret or not hmac.compare_digest(sent.encode(), f"Bearer {secret}".encode()):
        return jsonify(ok=False, error="unauthorized"), 401
    try:
        photo = random_photo()
        post_to_channel(files=[photo_file(photo)])
    except BotError as e:
        return jsonify(ok=False, error=str(e)), 500
    return jsonify(ok=True, photo=photo.name)
