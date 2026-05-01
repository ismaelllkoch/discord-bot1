import json
import logging
import os
import re
from datetime import datetime, timedelta

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from config import SOCIALS_ROLLE_ID, SOCIALS_DATEI
from utils.style import embed, C_DEFAULT
from utils.emojis import ge

log = logging.getLogger("socials")

COOLDOWN_STUNDEN = 12
MENGE            = 100

# service_key → url_template  (IDs werden zur Laufzeit aus der API geholt)
SERVICE_URLS: dict[str, str] = {
    "tiktok_views":        "https://tiktok.com/@{username}",
    "tiktok_likes":        "https://tiktok.com/@{username}",
    "tiktok_followers":    "https://tiktok.com/@{username}",
    "instagram_views":     "https://instagram.com/{username}",
    "instagram_likes":     "https://instagram.com/{username}",
    "instagram_followers": "https://instagram.com/{username}",
    "youtube_views":       "https://youtube.com/@{username}",
    "youtube_likes":       "https://youtube.com/@{username}",
    "youtube_subscribers": "https://youtube.com/@{username}",
    "twitter_views":       "https://twitter.com/{username}",
    "twitter_likes":       "https://twitter.com/{username}",
    "twitter_followers":   "https://twitter.com/{username}",
    "twitch_followers":    "https://twitch.tv/{username}",
}

# API-Kategorien pro service_key (günstigstes das min<=100 erfüllt wird genommen)
SERVICE_CATEGORIES: dict[str, list[str]] = {
    "tiktok_views":        ["Tiktok Views"],
    "tiktok_likes":        ["Tiktok Likes"],
    "tiktok_followers":    ["Tiktok Followers"],
    "instagram_views":     ["Instagram Views"],
    "instagram_likes":     ["Instagram Likes", "Instagram Likes [BOTS]"],
    "instagram_followers": ["Instagram Followers [Not Guaranteed]", "Instagram Followers [Guaranteed]"],
    "youtube_views":       ["Youtube Views"],
    "youtube_likes":       ["Youtube Likes | Dislikes | Shares"],
    "youtube_subscribers": ["Youtube Subscribers"],
    "twitter_views":       ["X - Twitter Views | Live | Comments"],
    "twitter_likes":       ["X - Twitter Likes"],
    "twitter_followers":   ["X - Twitter Followers"],
    "twitch_followers":    ["Twitch"],
}

# Wird beim ersten Aufruf befüllt: service_key → service_id
_resolved_ids: dict[str, str] = {}


async def resolve_service_ids() -> dict[str, str]:
    """Holt einmalig alle Services aus der API und wählt die günstigsten mit min<=100."""
    global _resolved_ids
    if _resolved_ids:
        return _resolved_ids

    api_url = os.getenv("SOCIALS_API_URL", "https://smmzed.com/api/v2")
    api_key = os.getenv("SOCIALS_API_KEY", "")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                api_url,
                params={"key": api_key, "action": "services"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                all_svcs = await resp.json(content_type=None)
    except Exception as e:
        log.error("API resolve error: %s", e)
        return {}

    by_cat: dict[str, list] = {}
    for svc in all_svcs:
        cat = svc.get("category", "")
        if cat != "RETIRED":
            by_cat.setdefault(cat, []).append(svc)

    result: dict[str, str] = {}
    for svc_key, cats in SERVICE_CATEGORIES.items():
        candidates = []
        for cat in cats:
            candidates.extend(by_cat.get(cat, []))
        # Günstigstes bei dem min <= MENGE
        valid = [s for s in candidates if int(s.get("min", 9999)) <= MENGE]
        if not valid:
            valid = candidates
        if valid:
            best = min(valid, key=lambda s: float(s.get("rate", 999)))
            result[svc_key] = str(best["service"])
            log.info("Resolved %s → service %s (rate %s)", svc_key, best["service"], best.get("rate"))

    _resolved_ids = result
    return result

PLATFORMS = {
    "tiktok": {
        "label":     "TikTok",
        "emoji_key": "tiktok",
        "custom_id": "socials_plat_tiktok",
        "services":  [
            ("Views",     "tiktok_views"),
            ("Likes",     "tiktok_likes"),
            ("Followers", "tiktok_followers"),
        ],
    },
    "instagram": {
        "label":     "Instagram",
        "emoji_key": "instagram",
        "custom_id": "socials_plat_instagram",
        "services":  [
            ("Views",     "instagram_views"),
            ("Likes",     "instagram_likes"),
            ("Followers", "instagram_followers"),
        ],
    },
    "youtube": {
        "label":     "YouTube",
        "emoji_key": "youtube",
        "custom_id": "socials_plat_youtube",
        "services":  [
            ("Views",       "youtube_views"),
            ("Likes",       "youtube_likes"),
            ("Abonnenten",  "youtube_subscribers"),
        ],
    },
    "twitter": {
        "label":     "Twitter / X",
        "emoji_key": "twitter",
        "custom_id": "socials_plat_twitter",
        "services":  [
            ("Tweet Views", "twitter_views"),
            ("Likes",       "twitter_likes"),
            ("Followers",   "twitter_followers"),
        ],
    },
    "twitch": {
        "label":     "Twitch",
        "emoji_key": "twitch",
        "custom_id": "socials_plat_twitch",
        "services":  [
            ("Followers", "twitch_followers"),
        ],
    },
}


# ── Cooldown ───────────────────────────────────────────────────

def _load_cd() -> dict:
    if not os.path.exists(SOCIALS_DATEI):
        return {}
    with open(SOCIALS_DATEI, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_cd(data: dict):
    os.makedirs(os.path.dirname(SOCIALS_DATEI), exist_ok=True)
    with open(SOCIALS_DATEI, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def check_cooldown(user_id: int, service_key: str) -> timedelta | None:
    data   = _load_cd()
    entry  = data.get(str(user_id), {}).get(service_key)
    if not entry:
        return None
    letzte = datetime.fromisoformat(entry)
    rest   = letzte + timedelta(hours=COOLDOWN_STUNDEN) - datetime.now()
    return rest if rest.total_seconds() > 0 else None


def set_cooldown(user_id: int, service_key: str):
    data = _load_cd()
    uid  = str(user_id)
    if uid not in data:
        data[uid] = {}
    data[uid][service_key] = datetime.now().isoformat()
    _save_cd(data)


# ── API ────────────────────────────────────────────────────────

async def api_order(svc_key: str, link: str) -> bool:
    ids     = await resolve_service_ids()
    svc_id  = ids.get(svc_key, "")
    api_url = os.getenv("SOCIALS_API_URL")
    api_key = os.getenv("SOCIALS_API_KEY")
    if not svc_id or not api_key:
        log.warning("No service_id for %s", svc_key)
        return False
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                api_url,
                params={"key": api_key, "action": "add", "service": svc_id,
                        "link": link, "quantity": MENGE},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                data = await resp.json(content_type=None)
                ok   = data.get("status") == "success" or "order" in data
                if ok:
                    log.info("Order placed: %s service=%s qty=%d", svc_key, svc_id, MENGE)
                else:
                    log.warning("Order failed: %s → %s", svc_key, data)
                return ok
    except Exception as e:
        log.error("API error: %s", e)
        return False


# ── Modal ──────────────────────────────────────────────────────

class UsernameModal(discord.ui.Modal):
    username = discord.ui.TextInput(
        label="Dein Benutzername",
        placeholder="",  # wird in __init__ gesetzt
        min_length=1,
        max_length=60,
    )

    def __init__(self, service_key: str, service_label: str, plat_label: str):
        super().__init__(title=f"{plat_label} · {service_label}")
        self.service_key   = service_key
        self.service_label = service_label
        url_tpl = SERVICE_URLS.get(service_key, "{username}")
        self.username.placeholder = url_tpl.replace("{username}", "deinname")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        raw = self.username.value.strip()

        # Falls eine URL eingegeben wurde, Nutzernamen extrahieren
        if "://" in raw or raw.startswith("www."):
            raw = raw.rstrip("/").split("/")[-1]
        username = raw.lstrip("@").strip()

        if not username or len(username) > 60:
            return await interaction.followup.send(
                "Ungültiger Benutzername.", ephemeral=True,
            )

        url_tpl = SERVICE_URLS.get(self.service_key, "")
        link    = url_tpl.format(username=username)

        erfolg = await api_order(self.service_key, link)
        if erfolg:
            set_cooldown(interaction.user.id, self.service_key)
            await interaction.followup.send(
                f"Dein Auftrag für **{MENGE} {self.service_label}** wurde übermittelt. "
                f"Warte kurz — es dauert wenige Minuten.",
                ephemeral=True,
            )
        else:
            await interaction.followup.send(
                "Ein Fehler ist aufgetreten. Versuche es später erneut.",
                ephemeral=True,
            )


# ── Service-Select nach Plattform-Klick ───────────────────────

class ServiceSelect(discord.ui.Select):
    def __init__(self, plat_key: str):
        plat     = PLATFORMS[plat_key]
        self.plat_label = plat["label"]
        options  = [
            discord.SelectOption(label=f"{label}  (+{MENGE})", value=svc_key)
            for label, svc_key in plat["services"]
        ]
        super().__init__(placeholder="Was möchtest du haben?", options=options)

    async def callback(self, interaction: discord.Interaction):
        svc_key   = self.values[0]
        svc_label = next(
            (lbl for lbl, key in
             sum((p["services"] for p in PLATFORMS.values()), [])
             if key == svc_key),
            svc_key,
        )

        rest = check_cooldown(interaction.user.id, svc_key)
        if rest:
            h = int(rest.total_seconds() // 3600)
            m = int((rest.total_seconds() % 3600) // 60)
            return await interaction.response.send_message(
                f"**{svc_label}** ist erst in **{h}h {m}m** wieder verfügbar.",
                ephemeral=True,
            )

        await interaction.response.send_modal(
            UsernameModal(svc_key, svc_label, self.plat_label)
        )


class ServiceSelectView(discord.ui.View):
    def __init__(self, plat_key: str):
        super().__init__(timeout=60)
        self.add_item(ServiceSelect(plat_key))


# ── Platform-Buttons ───────────────────────────────────────────

class PlatformButton(discord.ui.Button):
    def __init__(self, plat_key: str, bot: discord.Client = None):
        plat  = PLATFORMS[plat_key]
        emoji = ge(bot, plat["emoji_key"]) if bot else None
        super().__init__(
            label=plat["label"],
            emoji=emoji,
            custom_id=plat["custom_id"],
            style=discord.ButtonStyle.secondary,
        )
        self.plat_key = plat_key

    async def callback(self, interaction: discord.Interaction):
        if SOCIALS_ROLLE_ID and not any(r.id == SOCIALS_ROLLE_ID for r in interaction.user.roles):
            return await interaction.response.send_message(
                "Du hast nicht die erforderliche Rolle für dieses Feature.",
                ephemeral=True,
            )
        await interaction.response.send_message(
            f"Wähle aus, was du für **{PLATFORMS[self.plat_key]['label']}** haben möchtest:",
            view=ServiceSelectView(self.plat_key),
            ephemeral=True,
        )


class SocialView(discord.ui.View):
    def __init__(self, bot: discord.Client = None):
        super().__init__(timeout=None)
        for plat_key in PLATFORMS:
            self.add_item(PlatformButton(plat_key, bot))


# ── Cog ────────────────────────────────────────────────────────

class Socials(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="setup_socials", description="Sendet das Free-Follower-Embed in den gewählten Kanal")
    @app_commands.describe(kanal="Zielkanal")
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_socials(self, interaction: discord.Interaction, kanal: discord.TextChannel):
        e = discord.Embed(
            title="Free Social Boost",
            color=0x2b2d31,
        )
        e.description = (
            "Erhalte kostenlos **100 Interaktionen** für deine Social-Media-Profile.\n"
            "Wähle einfach deine Plattform und die gewünschte Aktivität.\n​"
        )
        e.add_field(
            name="Verfügbare Plattformen",
            value=(
                f"{ge(self.bot, 'tiktok') or '🎵'}  TikTok  ·  "
                f"{ge(self.bot, 'instagram') or '📸'}  Instagram  ·  "
                f"{ge(self.bot, 'youtube') or '▶️'}  YouTube  ·  "
                f"{ge(self.bot, 'twitter') or '𝕏'}  Twitter / X  ·  "
                f"{ge(self.bot, 'twitch') or '🟣'}  Twitch"
            ),
            inline=False,
        )
        e.add_field(
            name="Pro Aktivität erhältst du",
            value=(
                "**100 Views**  ·  **100 Likes**  ·  **100 Followers**\n"
                "*(je nach gewählter Option)*"
            ),
            inline=False,
        )
        e.add_field(
            name="So funktioniert es",
            value=(
                "**1.** Klicke auf deine Plattform\n"
                "**2.** Wähle die Aktivität aus dem Menü\n"
                "**3.** Gib deinen Benutzernamen ein\n"
                "**4.** Fertig — Lieferung innerhalb weniger Minuten"
            ),
            inline=False,
        )
        e.add_field(
            name="Hinweise",
            value=(
                "Dein Profil muss **öffentlich** sein\n"
                "Cooldown: **12 Stunden** pro Aktivität"
            ),
            inline=False,
        )
        e.set_footer(text="Professional Marketplace")

        try:
            await kanal.purge(limit=5, check=lambda m: m.author.bot)
        except discord.Forbidden:
            pass

        await kanal.send(embed=e, view=SocialView(bot=self.bot))
        await interaction.response.send_message(f"Eingerichtet in {kanal.mention}.", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Socials(bot))
