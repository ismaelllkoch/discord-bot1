import asyncio
import logging
import os
import re

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

import config
from utils.style import C_DEFAULT
from utils.emojis import platform_label

log = logging.getLogger("pricelist")

PROFIT = 1.36  # 36 % Aufschlag

PLATFORMS = {
    "tiktok": {
        "label":       "TikTok",
        "category_id": 1497888534466662481,
        "channels": [
            ("tiktok-preise-views",     "tiktok",    "TikTok · Views",          ["Tiktok Views"]),
            ("tiktok-preise-likes",     "tiktok",    "TikTok · Likes",          ["Tiktok Likes"]),
            ("tiktok-preise-followers", "tiktok",    "TikTok · Followers",      ["Tiktok Followers", "Tiktok Followers [COUNTRY TARGETED]"]),
            ("tiktok-preise-saves",     "tiktok",    "TikTok · Saves & Shares", ["Tiktok Shares | Saves | Downloads"]),
            ("tiktok-preise-live",      "tiktok",    "TikTok · Live Views",     ["TikTok Live Views"]),
        ],
    },
    "instagram": {
        "label":       "Instagram",
        "category_id": 1497888598542909602,
        "channels": [
            ("instagram-preise-views",       "instagram", "Instagram · Views",       ["Instagram Views"]),
            ("instagram-preise-likes",       "instagram", "Instagram · Likes",       ["Instagram Likes", "Instagram Likes [BOTS]"]),
            ("instagram-preise-followers",   "instagram", "Instagram · Followers",   ["Instagram Followers [Guaranteed]", "Instagram Followers [Not Guaranteed]"]),
            ("instagram-preise-saves",       "instagram", "Instagram · Saves",       ["Instagram Saves"]),
            ("instagram-preise-impressions", "instagram", "Instagram · Impressions", ["Instagram Impressions"]),
        ],
    },
    "youtube": {
        "label":       "YouTube",
        "category_id": 1497888713034829925,
        "channels": [
            ("youtube-preise-views",       "youtube", "YouTube · Views",       ["Youtube Views"]),
            ("youtube-preise-likes",       "youtube", "YouTube · Likes",       ["Youtube Likes | Dislikes | Shares"]),
            ("youtube-preise-subscribers", "youtube", "YouTube · Abonnenten",  ["Youtube Subscribers"]),
            ("youtube-preise-live",        "youtube", "YouTube · Live Views",  ["Youtube Live Stream | Premiere"]),
            ("youtube-preise-shorts",      "youtube", "YouTube · Shorts",      ["Youtube Shorts"]),
        ],
    },
    "x": {
        "label":       "X / Twitter",
        "category_id": 1497888638317625437,
        "channels": [
            ("x-preise-views",     "twitter", "X · Tweet Views", ["X - Twitter Views | Live | Comments"]),
            ("x-preise-likes",     "twitter", "X · Likes",       ["X - Twitter Likes"]),
            ("x-preise-followers", "twitter", "X · Followers",   ["X - Twitter Followers"]),
            ("x-preise-retweets",  "twitter", "X · Retweets",    ["X - Twitter Retweets"]),
        ],
    },
}

# Staffelmengen für Preisübersicht
TIERS = [1_000, 5_000, 10_000, 50_000, 100_000, 500_000, 1_000_000]


# ── Hilfsfunktionen ────────────────────────────────────────────

def strip_emojis(text: str) -> str:
    return re.sub(r"[^\x00-\x7F]+", "", text).strip()


def extract_tags(raw: str) -> list[str]:
    tags = []
    brackets = re.findall(r"\[([^\]]+)\]", raw)
    for b in brackets:
        if "HQ" in b:
            tags.append("HQ")
        if "Real" in b or "REAL" in b:
            tags.append("Real")
        if "USA" in b:
            tags.append("🇺🇸 USA")
        if "No Drop" in b or "NO DROP" in b:
            tags.append("Kein Drop")
        if "Refill:" in b:
            m = re.search(r"Refill:\s*(\S+)", b)
            if m:
                val = m.group(1).rstrip("]").rstrip("D").rstrip("d")
                if m.group(1).lower() == "no":
                    tags.append("Kein Refill")
                else:
                    tags.append(f"Refill {m.group(1)}")
    seen, out = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:3]


def service_label(raw: str) -> str:
    s = strip_emojis(raw)
    base = re.sub(r"\[.*", "", s).strip()
    base = re.sub(r"\s+", " ", base)
    return base[:30] or "Standard"


def fmt_eur(val: float) -> str:
    if val >= 10:
        return f"**€ {val:,.2f}**".replace(",", ".")
    if val >= 1:
        return f"**€ {val:.2f}**"
    if val >= 0.01:
        return f"**€ {val:.3f}**"
    return f"**€ {val:.5f}**"


def fmt_qty(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n/1_000_000_000:.0f} Mrd"
    if n >= 1_000_000:
        return f"{n/1_000_000:.0f} Mio"
    if n >= 1_000:
        return f"{n/1_000:.0f}k"
    return str(n)


def tier_prices(rate: float, min_qty: int) -> str:
    sell_per_1k = rate * PROFIT
    tiers = [t for t in TIERS if t >= min_qty][:5]
    if not tiers:
        tiers = [min_qty]
    lines = []
    for qty in tiers:
        price = sell_per_1k * (qty / 1000)
        qty_str = f"{qty:,}".replace(",", ".") + " Stk"
        lines.append(f"`{qty_str:<12}` → {fmt_eur(price)}")
    return "\n".join(lines)


def select_best(services: list) -> list:
    """Pick up to 4 best-value services: cheapest, cheapest HQ/Real, cheapest with Refill, and one more."""
    if not services:
        return []

    sorted_svcs = sorted(services, key=lambda s: float(s.get("rate", 999)))
    picked, seen_ids = [], set()

    def add(svc):
        sid = svc.get("service")
        if sid not in seen_ids:
            seen_ids.add(sid)
            picked.append(svc)

    # 1. Günstigstes Angebot
    add(sorted_svcs[0])

    # 2. Günstigstes HQ oder Real
    for s in sorted_svcs:
        tags = " ".join(re.findall(r"\[([^\]]+)\]", strip_emojis(s.get("name", ""))))
        if ("HQ" in tags or "Real" in tags or "REAL" in tags) and s not in picked:
            add(s)
            break

    # 3. Günstigstes mit echtem Refill
    for s in sorted_svcs:
        name = strip_emojis(s.get("name", ""))
        m = re.search(r"Refill:\s*(\S+)", name)
        if m and m.group(1).lower() not in ("no", "no]"):
            add(s)
            break

    # 4. Rest auffüllen bis 8
    for s in sorted_svcs:
        if len(picked) >= 8:
            break
        add(s)

    return picked[:8]


async def fetch_services() -> dict[str, list]:
    api_url = os.getenv("SOCIALS_API_URL", "https://smmzed.com/api/v2")
    api_key = os.getenv("SOCIALS_API_KEY", "")
    async with aiohttp.ClientSession() as session:
        async with session.get(
            api_url,
            params={"key": api_key, "action": "services"},
            timeout=aiohttp.ClientTimeout(total=20),
        ) as resp:
            data = await resp.json(content_type=None)

    by_cat: dict[str, list] = {}
    for svc in data:
        cat = svc.get("category", "")
        if cat == "RETIRED":
            continue
        by_cat.setdefault(cat, []).append(svc)
    return by_cat


def get_channel_services(by_cat: dict, api_cats: list[str]) -> list:
    out = []
    for cat in api_cats:
        out.extend(by_cat.get(cat, []))
    return out


def pick_tiers(min_qty: int) -> list[int]:
    tiers = [t for t in TIERS if t >= min_qty]
    if not tiers:
        tiers = [min_qty * k for k in (1, 10, 100)]
    return tiers[:3]


def build_channel_embed(bot: discord.Client, emoji_key: str, ch_title: str, services: list) -> discord.Embed:
    best = select_best(services)

    suffix = ch_title.split("·", 1)[-1].strip() if "·" in ch_title else ch_title
    title  = platform_label(bot, emoji_key, suffix)
    e = discord.Embed(title=title, color=C_DEFAULT)
    e.description = "Bestelle via **Ticket** und nenne die **ID** des gewünschten Pakets."
    e.set_footer(text="Professional Marketplace")

    for svc in best:
        sid         = str(svc.get("service", ""))
        rate        = float(svc.get("rate", 0))
        min_        = int(svc.get("min", 0))
        max_        = int(svc.get("max", 0))
        label       = service_label(svc.get("name", ""))
        tags        = extract_tags(svc.get("name", ""))
        sell_per_1k = rate * PROFIT
        tiers       = pick_tiers(min_)

        price_lines = "\n".join(
            f"`{fmt_qty(qty):<10}` → {fmt_eur(sell_per_1k * qty / 1000)}"
            for qty in tiers
        )
        tag_str = "  ·  ".join(tags) if tags else "Standard"

        e.add_field(
            name=f"ID {sid}  ·  {label}",
            value=f"{price_lines}\nMin: **{fmt_qty(min_)}** · Max: **{fmt_qty(max_)}** · *{tag_str}*",
            inline=False,
        )

    return e


# ── Berechtigungen ─────────────────────────────────────────────

def _preis_overwrites(guild: discord.Guild) -> dict:
    """Nur Admins + Bot sehen Preiskanäle."""
    admin_role = guild.get_role(config.ADMIN_ROLLE_ID)
    ow = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_messages=True),
    }
    if admin_role:
        ow[admin_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
    return ow


# ── Cog ────────────────────────────────────────────────────────

class Pricelist(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    price_group = app_commands.Group(name="pricelist", description="Preislisten-Verwaltung")

    @price_group.command(name="setup", description="Erstellt Preislisten-Channels und befüllt sie")
    @app_commands.checks.has_permissions(administrator=True)
    async def setup(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        try:
            by_cat = await fetch_services()
        except Exception as exc:
            log.error("API fetch failed: %s", exc)
            return await interaction.followup.send("API-Fehler.", ephemeral=True)

        guild = interaction.guild
        created = 0

        for plat in PLATFORMS.values():
            category = guild.get_channel(plat["category_id"])
            if not category or not isinstance(category, discord.CategoryChannel):
                log.warning("Category %s not found", plat["category_id"])
                continue

            for ch_name, emoji_key, ch_title, api_cats in plat["channels"]:
                services = get_channel_services(by_cat, api_cats)
                if not services:
                    continue

                existing = discord.utils.get(category.channels, name=ch_name)
                if existing:
                    channel = existing
                else:
                    overwrites = _preis_overwrites(guild)
                    channel = await guild.create_text_channel(name=ch_name, category=category, overwrites=overwrites)
                    created += 1
                    await asyncio.sleep(0.5)

                try:
                    await channel.purge(limit=20, check=lambda m: m.author.bot)
                except discord.Forbidden:
                    pass

                await channel.send(embed=build_channel_embed(self.bot, emoji_key, ch_title, services))
                await asyncio.sleep(0.4)

        await interaction.followup.send(
            f"Fertig. {created} neue Channels erstellt.", ephemeral=True
        )

    @price_group.command(name="update", description="Aktualisiert die Preise in allen Channels")
    @app_commands.checks.has_permissions(administrator=True)
    async def update(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        try:
            by_cat = await fetch_services()
        except Exception as exc:
            log.error("API fetch failed: %s", exc)
            return await interaction.followup.send("API-Fehler.", ephemeral=True)

        guild = interaction.guild
        count = 0

        for plat in PLATFORMS.values():
            category = guild.get_channel(plat["category_id"])
            if not category:
                continue
            for ch_name, emoji_key, ch_title, api_cats in plat["channels"]:
                channel = discord.utils.get(category.channels, name=ch_name)
                if not channel:
                    continue
                services = get_channel_services(by_cat, api_cats)
                if not services:
                    continue
                try:
                    await channel.purge(limit=20, check=lambda m: m.author.bot)
                except discord.Forbidden:
                    pass
                await channel.send(embed=build_channel_embed(self.bot, emoji_key, ch_title, services))
                count += 1
                await asyncio.sleep(0.4)

        await interaction.followup.send(f"{count} Channels aktualisiert.", ephemeral=True)

    @price_group.command(name="delete", description="Löscht alle Preislisten-Channels")
    @app_commands.checks.has_permissions(administrator=True)
    async def delete(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        guild = interaction.guild
        deleted = 0

        for plat in PLATFORMS.values():
            category = guild.get_channel(plat["category_id"])
            if not category or not isinstance(category, discord.CategoryChannel):
                continue
            for ch_name, _, _ in plat["channels"]:
                channel = discord.utils.get(category.channels, name=ch_name)
                if channel:
                    await channel.delete(reason="Preisliste zurückgesetzt")
                    deleted += 1
                    await asyncio.sleep(0.3)

        await interaction.followup.send(
            f"{deleted} Channels gelöscht. Mit `/pricelist setup` neu erstellen.", ephemeral=True
        )

    @price_group.command(name="berechtigungen", description="Setzt Berechtigungen aller Preiskanäle + Economy auf Kunde-Only")
    @app_commands.checks.has_permissions(administrator=True)
    async def berechtigungen(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        ow = _preis_overwrites(guild)
        updated = 0
        skipped = 0

        # 1. Alle Preiskanäle
        for plat in PLATFORMS.values():
            category = guild.get_channel(plat["category_id"])
            if not category:
                continue
            # Auch die Kategorie selbst sperren
            try:
                await category.edit(overwrites=ow)
            except Exception:
                pass
            for ch_name, _, _, _ in plat["channels"]:
                channel = discord.utils.get(category.channels, name=ch_name)
                if channel:
                    try:
                        await channel.edit(overwrites=ow)
                        updated += 1
                    except discord.Forbidden:
                        skipped += 1
                    await asyncio.sleep(0.3)

        # 2. Economy-Info Kanal (Balance aufladen)
        economy_channels = [
            config.CHANNEL_ECONOMY_INFO,
            config.CHANNEL_SHOP_BUY,
        ]
        admin_role = guild.get_role(config.ADMIN_ROLLE_ID)
        eco_ow = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True),
        }
        if admin_role:
            eco_ow[admin_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)

        for ch_id in economy_channels:
            ch = guild.get_channel(ch_id)
            if ch:
                try:
                    await ch.edit(overwrites=eco_ow)
                    updated += 1
                except discord.Forbidden:
                    skipped += 1
                await asyncio.sleep(0.3)

        await interaction.followup.send(
            f"✅ **Berechtigungen aktualisiert**\n"
            f"• {updated} Kanäle gesperrt (nur Admins)\n"
            f"• {skipped} Kanäle übersprungen (fehlende Rechte)\n\n"
            f"Preise & Balance-Kanal sind jetzt nur noch für Admins sichtbar.",
            ephemeral=True
        )


async def setup(bot):
    await bot.add_cog(Pricelist(bot))
