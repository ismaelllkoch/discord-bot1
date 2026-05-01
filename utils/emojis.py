import discord

# Map common names to server emoji names and text fallbacks
# Server-Emoji-Namen → mögliche Varianten (erste gefundene gewinnt)
_EMOJI_CANDIDATES: dict[str, list[str]] = {
    "tiktok":    ["tiktok2", "tiktok", "TikTok"],
    "instagram": ["instagram", "Instagram"],
    "youtube":   ["Youtube", "youtube", "YouTube"],
    "twitter":   ["twitterx", "twitter", "Twitter", "x"],
    "twitch":    ["Twitch", "twitch"],
    "discord":   ["discord", "Discord"],
}


def ge(bot: discord.Client, key: str) -> discord.Emoji | None:
    """Return the custom server emoji object, or None if not found."""
    candidates = _EMOJI_CANDIDATES.get(key.lower(), [key])
    for name in candidates:
        found = discord.utils.get(bot.emojis, name=name)
        if found:
            return found
    return None


def platform_label(bot: discord.Client, key: str, display: str = "") -> str:
    """Return 'emoji  display' (or just display if no emoji found)."""
    label = display or key
    emoji = ge(bot, key.lower().split("/")[0].strip())
    return f"{emoji}  {label}" if emoji else label
