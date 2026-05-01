from datetime import datetime
import discord

# Farbpalette
C_DEFAULT = 0x2b2d31   # Dunkel – Standard
C_SUCCESS = 0x2b9348   # Dezentes Grün
C_ERROR   = 0x8b1a1a   # Dunkelrot
C_WARNING = 0x7d5a00   # Dunkles Gold
C_INFO    = 0x1e3a5f   # Navyblau

FOOTER_DEFAULT = "Professional Marketplace"


def embed(
    title: str,
    description: str = "",
    color: int = C_DEFAULT,
    footer: str = FOOTER_DEFAULT,
    timestamp: bool = False,
) -> discord.Embed:
    e = discord.Embed(title=title, description=description, color=color)
    if footer:
        e.set_footer(text=footer)
    if timestamp:
        e.timestamp = datetime.now()
    return e


def success(title: str, description: str = "") -> discord.Embed:
    return embed(title, description, C_SUCCESS)


def error(title: str, description: str = "") -> discord.Embed:
    return embed(title, description, C_ERROR)


def warning(title: str, description: str = "") -> discord.Embed:
    return embed(title, description, C_WARNING)


def info(title: str, description: str = "") -> discord.Embed:
    return embed(title, description, C_INFO)
