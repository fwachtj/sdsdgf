"""
Registra (una sola vez) los slash commands del bot en Discord.

Ejecútalo en tu computador, no en Vercel:   python register_commands.py
Te pedirá el Application ID y el token del bot (el token no se guarda en ningún archivo).
Vuelve a ejecutarlo solo si cambias los comandos de abajo.

Requisito: pip install requests
"""

import os
from getpass import getpass

import requests

STRING = 3

# Solo se pueden usar dentro de servidores y, por defecto, solo con el permiso "Gestionar
# mensajes" (8192). Se puede cambiar en Ajustes del servidor -> Integraciones.
COMMON = {"contexts": [0], "default_member_permissions": str(1 << 13)}

# Todos los comandos piden el canal donde se publicará. Es texto y no un número porque un ID de Discord
# es más grande de lo que admite una opción numérica. Un ID tiene 17-20 dígitos; el máximo de 23 deja
# pasar también una mención <#ID>.
CANAL_ID = {
    "type": STRING,
    "name": "canal_id",
    "description": "ID del canal donde se publicará (Modo desarrollador → Copiar ID del canal)",
    "required": True,
    "min_length": 17,
    "max_length": 23,
}

COMMANDS = [
    {
        "name": "foto",
        "description": "Publica una foto de la carpeta en el canal que indiques",
        "options": [CANAL_ID],
        **COMMON,
    },
    {
        "name": "enviar_foto",
        "description": "Te pide las fotos y las publica en el canal que indiques",
        "options": [CANAL_ID],
        **COMMON,
    },
    {
        "name": "foto_url",
        "description": "Publica en el canal que indiques una imagen desde un enlace",
        "options": [
            CANAL_ID,
            {"type": STRING, "name": "url", "description": "Enlace directo a la imagen (https://...)", "required": True},
            {"type": STRING, "name": "mensaje", "description": "Texto opcional para acompañarla"},
        ],
        **COMMON,
    },
]


def main() -> None:
    app_id = os.environ.get("DISCORD_APPLICATION_ID") or input("Application ID: ").strip()
    token = os.environ.get("DISCORD_TOKEN") or getpass("Token del bot (no se ve al escribir): ").strip()

    r = requests.put(
        f"https://discord.com/api/v10/applications/{app_id}/commands",
        headers={"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (https://vercel.com, 1.0)"},
        json=COMMANDS,
        timeout=15,
    )
    if r.ok:
        print("✅ Comandos registrados:", ", ".join("/" + c["name"] for c in r.json()))
    else:
        raise SystemExit(f"❌ Error {r.status_code}: {r.text}")


if __name__ == "__main__":
    main()
