import asyncio
import json
import logging
import os
from datetime import datetime, timedelta

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

import config
from utils.style import C_DEFAULT, C_WARNING, C_SUCCESS, C_ERROR, embed
from utils.emojis import ge

log = logging.getLogger("packages")

BUNDLES_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "bundles.json")


def load_bundles() -> dict:
    if not os.path.exists(BUNDLES_FILE):
        return {"bundles": {}, "counter": 1}
    with open(BUNDLES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_bundles(data: dict):
    os.makedirs(os.path.dirname(BUNDLES_FILE), exist_ok=True)
    with open(BUNDLES_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

MARGIN_PAKET     = 1.25  # 25 % Aufschlag für Bundles (Angebot)
MARGIN_PREISLISTE = 1.35  # 35 % Aufschlag für Serviceliste

# Welche API-Kategorien pro Plattform ins Bundle kommen
BUNDLE_DEFINITION = {
    "TikTok": [
        ("Views",     ["Tiktok Views"]),
        ("Likes",     ["Tiktok Likes"]),
        ("Followers", ["Tiktok Followers"]),
    ],
    "Instagram": [
        ("Views",     ["Instagram Views"]),
        ("Likes",     ["Instagram Likes"]),
        ("Followers", ["Instagram Followers [Guaranteed]", "Instagram Followers [Not Guaranteed]"]),
    ],
    "YouTube": [
        ("Views",       ["Youtube Views"]),
        ("Likes",       ["Youtube Likes | Dislikes | Shares"]),
        ("Abonnenten",  ["Youtube Subscribers"]),
    ],
    "X / Twitter": [
        ("Tweet Views", ["X - Twitter Views | Live | Comments"]),
        ("Likes",       ["X - Twitter Likes"]),
        ("Followers",   ["X - Twitter Followers"]),
    ],
}

PLATFORM_EMOJI_KEY = {
    "TikTok":      "tiktok",
    "Instagram":   "instagram",
    "YouTube":     "youtube",
    "X / Twitter": "twitter",
}


async def fetch_all_services() -> dict[str, list]:
    """Returns {category: [services]} — RETIRED herausgefiltert."""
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


def best_service(by_cat: dict, api_cats: list[str], menge: int) -> dict | None:
    """Günstigstes Service das min <= menge <= max erfüllt."""
    candidates = []
    for cat in api_cats:
        candidates.extend(by_cat.get(cat, []))
    valid = [
        s for s in candidates
        if int(s.get("min", 0)) <= menge <= int(s.get("max", 999_999_999))
    ]
    if not valid:
        valid = candidates  # Fallback: Mengenbeschränkung ignorieren
    if not valid:
        return None
    return min(valid, key=lambda s: float(s.get("rate", 999)))


def fmt_qty(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.0f} Mio"
    if n >= 1_000:
        return f"{n/1_000:.0f}k"
    return str(n)


class KaufTicketModal(discord.ui.Modal, title="Kaufanfrage"):
    anliegen = discord.ui.TextInput(
        label="Was möchtest du bestellen?",
        placeholder="z.B. 5.000 TikTok Followers für @username",
        style=discord.TextStyle.paragraph,
        min_length=10,
        required=True,
    )

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        user  = interaction.user
        clean = "".join(c for c in user.name.lower() if c.isalnum() or c == "-")
        base  = f"kauf-{clean}"
        existing = {ch.name for ch in guild.text_channels}
        name, n = base, 2
        while name in existing:
            name = f"{base}-{n}"; n += 1

        kat = guild.get_channel(config.TICKET_KAUF_KATEGORIE_ID)
        admin = guild.get_role(config.ADMIN_ROLLE_ID)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            user:               discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
        }
        if admin:
            overwrites[admin] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        from bot import TicketSchliessen
        kanal = await guild.create_text_channel(name=name, category=kat, overwrites=overwrites)
        e = discord.Embed(title="Kaufanfrage", color=0x2b2d31, timestamp=datetime.now())
        e.add_field(name="Nutzer",   value=user.mention,            inline=True)
        e.add_field(name="Anliegen", value=f"```\n{self.anliegen.value}\n```", inline=False)
        e.set_footer(text="Professional Marketplace")
        await kanal.send(
            content=f"{user.mention}{' · ' + admin.mention if admin else ''}",
            embed=e,
            view=TicketSchliessen(),
        )
        await interaction.response.send_message(
            f"Ticket erstellt: {kanal.mention}", ephemeral=True
        )


class KaufTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Kaufticket öffnen",
        style=discord.ButtonStyle.secondary,
        custom_id="kaufticket_open",
    )
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(KaufTicketModal())


class Packages(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(
        name="paket",
        description="Erstellt automatisch ein Bundle-Angebot aus den besten Services (25 % Marge)",
    )
    @app_commands.describe(
        plattform="Plattform für das Bundle",
        menge="Stückzahl pro Service im Bundle",
        stunden="Wie lange sichtbar? (0 = kein Auto-Delete, Standard: 24)",
        kanal="Kanal in dem das Paket gepostet wird",
    )
    @app_commands.choices(plattform=[
        app_commands.Choice(name="TikTok",      value="TikTok"),
        app_commands.Choice(name="Instagram",   value="Instagram"),
        app_commands.Choice(name="YouTube",     value="YouTube"),
        app_commands.Choice(name="X / Twitter", value="X / Twitter"),
    ])
    @app_commands.checks.has_permissions(administrator=True)
    async def paket(
        self,
        interaction: discord.Interaction,
        plattform: str,
        menge: int,
        stunden: int = 24,
        kanal: discord.TextChannel = None,
    ):
        await interaction.response.defer(ephemeral=True)
        ziel = kanal or interaction.channel

        try:
            by_cat = await fetch_all_services()
        except Exception as exc:
            log.error("API error: %s", exc)
            return await interaction.followup.send("API-Fehler.", ephemeral=True)

        bundle_defs = BUNDLE_DEFINITION.get(plattform, [])
        components  = []  # (label, service, einkauf)

        for label, api_cats in bundle_defs:
            svc = best_service(by_cat, api_cats, menge)
            if not svc:
                continue
            rate    = float(svc.get("rate", 0))
            einkauf = rate * (menge / 1000)
            components.append((label, svc, einkauf))

        if not components:
            return await interaction.followup.send(
                "Keine passenden Services gefunden.", ephemeral=True
            )

        total_einkauf = sum(e for _, _, e in components)
        total_verkauf = total_einkauf * MARGIN_PAKET
        total_gewinn  = total_verkauf - total_einkauf
        ablauf        = datetime.now() + timedelta(hours=stunden) if stunden > 0 else None

        # ── Kunden-Embed ──────────────────────────────────────────
        emoji   = ge(self.bot, PLATFORM_EMOJI_KEY.get(plattform, ""))
        e_titel = f"{emoji}  {plattform} Bundle" if emoji else f"{plattform} Bundle"

        e = discord.Embed(title=e_titel, color=C_WARNING, timestamp=datetime.now())
        e.description = f"Das beliebteste Paket für **{plattform}** — alles aus einer Hand."

        # Was ist enthalten
        inhalt = "\n".join(
            f"✓  **{fmt_qty(menge)} {label}**"
            for label, _, _ in components
        )
        e.add_field(name="Enthält", value=inhalt, inline=False)
        e.add_field(name="Gesamtpreis", value=f"**€ {total_verkauf:.2f}**", inline=True)

        if ablauf:
            e.add_field(
                name="Angebot läuft ab",
                value=f"<t:{int(ablauf.timestamp())}:R>",
                inline=True,
            )

        e.set_footer(text="Jetzt via Ticket bestellen · Professional Marketplace")

        msg = await ziel.send(embed=e)

        # ── Bundle speichern ───────────────────────────────────────
        data = load_bundles()
        bundle_id = f"B{data['counter']:04d}"
        data["counter"] += 1
        data["bundles"][bundle_id] = {
            "id":         bundle_id,
            "plattform":  plattform,
            "menge":      menge,
            "preis":      round(total_verkauf, 4),
            "einkauf":    round(total_einkauf, 4),
            "components": [
                {"label": label, "service_id": svc.get("service"), "menge": menge, "rate": float(svc.get("rate", 0))}
                for label, svc, _ in components
            ],
            "created_at": datetime.now().isoformat(),
            "ablauf":     ablauf.isoformat() if ablauf else None,
        }
        save_bundles(data)

        # ── Admin-Info (nur du siehst das) ─────────────────────────
        lines = [f"**Bundle gepostet** in {ziel.mention}", f"**Bundle-ID:** `{bundle_id}`\n"]
        for label, svc, ek in components:
            lines.append(
                f"`{svc.get('service')}` {label} × {fmt_qty(menge)}"
                f"  →  EK € {ek:.4f}"
            )
        lines += [
            f"\n**Gesamt EK:** € {total_einkauf:.4f}",
            f"**Gesamt VK:** € {total_verkauf:.2f}",
            f"**Gewinn:**    € {total_gewinn:.4f}  (+{(total_gewinn/total_einkauf*100):.0f} %)",
            f"\nKunde kauft mit: `/kaufbundle id:{bundle_id} link:<profil>`",
        ]
        if ablauf:
            lines.append(f"Auto-Delete <t:{int(ablauf.timestamp())}:R>")

        await interaction.followup.send("\n".join(lines), ephemeral=True)

        if stunden > 0:
            await asyncio.sleep(stunden * 3600)
            try:
                await msg.delete()
            except discord.NotFound:
                pass


    @app_commands.command(name="kaufbundle", description="Kaufe ein Bundle mit deinem Guthaben")
    @app_commands.describe(
        id="Bundle-ID (z.B. B0001)",
        link="Dein Profil-Link oder Benutzername",
    )
    async def kaufbundle(self, interaction: discord.Interaction, id: str, link: str):
        await interaction.response.defer(ephemeral=True)

        data = load_bundles()
        bundle = data["bundles"].get(id.upper())
        if not bundle:
            return await interaction.followup.send(
                f"❌ Bundle `{id}` nicht gefunden. Bitte die ID prüfen.", ephemeral=True
            )

        # Ablauf prüfen
        if bundle.get("ablauf"):
            ablauf_dt = datetime.fromisoformat(bundle["ablauf"])
            if datetime.now() > ablauf_dt:
                return await interaction.followup.send(
                    "❌ Dieses Bundle-Angebot ist abgelaufen.", ephemeral=True
                )

        preis = bundle["preis"]

        # Balance prüfen
        from cogs.economy import get_balance, update_balance
        user_bal = get_balance(interaction.user.id)
        if user_bal < preis:
            return await interaction.followup.send(
                f"❌ **Nicht genug Guthaben!**\n"
                f"Preis: **{preis:.2f} USD** · Dein Guthaben: **{user_bal:.2f} USD**\n"
                f"Bitte lade dein Guthaben auf.",
                ephemeral=True
            )

        # Link aufbereiten
        raw = link.strip()
        if not ("://" in raw or raw.startswith("www.")):
            raw = raw.lstrip("@")
            plat = bundle["plattform"].lower()
            url_map = {
                "tiktok":    f"https://www.tiktok.com/@{raw}",
                "instagram": f"https://www.instagram.com/{raw}",
                "youtube":   f"https://www.youtube.com/@{raw}",
                "x / twitter": f"https://x.com/{raw}",
            }
            raw = url_map.get(plat, f"https://www.instagram.com/{raw}")

        # API-Orders aufgeben
        from cogs.placeorder import api_get, load_orders, save_orders

        errors = []
        placed = []
        for comp in bundle["components"]:
            resp = await api_get({
                "action":   "add",
                "service":  comp["service_id"],
                "link":     raw,
                "quantity": comp["menge"],
            })
            api_id = str(resp.get("order", ""))
            if api_id:
                placed.append((comp["label"], api_id, comp["service_id"]))
                log.info("Bundle %s: order %s placed for %s", id, api_id, interaction.user.id)
            else:
                errors.append(f"{comp['label']}: {resp.get('error', 'Unbekannter Fehler')}")

        if not placed:
            return await interaction.followup.send(
                f"❌ Alle Bestellungen fehlgeschlagen:\n" + "\n".join(errors), ephemeral=True
            )

        # Guthaben abziehen & Orders speichern
        update_balance(interaction.user.id, -preis)
        new_bal = user_bal - preis

        orders_data = load_orders()
        for label, api_id, service_id in placed:
            discord_id = f"#{orders_data['counter']}"
            orders_data["counter"] += 1
            orders_data["orders"][api_id] = {
                "discord_id": discord_id,
                "buyer_id":   interaction.user.id,
                "plattform":  bundle["plattform"],
                "service":    label,
                "service_id": service_id,
                "menge":      bundle["menge"],
                "profil":     raw,
                "cost":       round(preis / len(bundle["components"]), 4),
                "status":     "Pending",
                "bundle_id":  id.upper(),
                "created_at": datetime.now().isoformat(),
            }
        save_orders(orders_data)

        # Rolle entziehen wenn Guthaben <= 0
        if new_bal <= 0:
            member = interaction.guild.get_member(interaction.user.id)
            if member:
                role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
                if role and role in member.roles:
                    try:
                        await member.remove_roles(role)
                    except Exception:
                        pass

        # Bestätigung
        comps_text = "\n".join(f"• {fmt_qty(bundle['menge'])} {label}" for label, _, _ in placed)
        conf_embed = embed(
            "Bundle Bestätigung ✅",
            description=(
                f"**Bundle:** `{id.upper()}`\n"
                f"**Plattform:** {bundle['plattform']}\n"
                f"**Profil:** {raw}\n\n"
                f"**Enthält:**\n{comps_text}\n\n"
                f"**Kosten:** {preis:.2f} USD\n"
                f"**Neues Guthaben:** {new_bal:.2f} USD\n\n"
                f"Du wirst automatisch benachrichtigt sobald sich der Status ändert."
            ),
            color=C_SUCCESS,
            timestamp=True
        )

        await interaction.followup.send(embed=conf_embed, ephemeral=True)

        try:
            await interaction.user.send(embed=conf_embed)
        except discord.Forbidden:
            pass

        # Admin-Log
        purchase_log = self.bot.get_channel(config.CHANNEL_PURCHASE_LOG)
        if purchase_log:
            log_embed = embed(
                "BUNDLE KAUF",
                description=(
                    f"**Bundle-ID:** `{id.upper()}`\n"
                    f"**Kunde:** {interaction.user.mention} (`{interaction.user.id}`)\n"
                    f"**Plattform:** {bundle['plattform']}\n"
                    f"**Profil:** {raw}\n"
                    f"**Kosten:** {preis:.2f} USD\n"
                    f"**Orders:** {', '.join(api_id for _, api_id, _ in placed)}"
                ),
                color=C_SUCCESS,
                timestamp=True
            )
            await purchase_log.send(embed=log_embed)

        if errors:
            await interaction.followup.send(
                f"⚠️ Einige Teile konnten nicht bestellt werden:\n" + "\n".join(errors),
                ephemeral=True
            )


    @app_commands.command(name="serviceliste", description="Postet die Preisliste aller Services für Kunden")
    @app_commands.describe(kanal="Kanal in dem die Liste gepostet wird")
    @app_commands.checks.has_permissions(administrator=True)
    async def serviceliste(self, interaction: discord.Interaction, kanal: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)

        try:
            by_cat = await fetch_all_services()
        except Exception as exc:
            log.error("API error: %s", exc)
            return await interaction.followup.send("API-Fehler beim Laden der Services.", ephemeral=True)

        PLATFORMS = [
            ("TikTok", "tiktok", [
                ("Followers", ["Tiktok Followers"]),
                ("Views",     ["Tiktok Views"]),
                ("Likes",     ["Tiktok Likes"]),
                ("Shares",    ["Tiktok Shares | Saves | Downloads"]),
            ]),
            ("Instagram", "instagram", [
                ("Followers",    ["Instagram Followers [Guaranteed]", "Instagram Followers [Not Guaranteed]"]),
                ("Views",        ["Instagram Views"]),
                ("Likes",        ["Instagram Likes"]),
                ("Saves",        ["Instagram Saves"]),
                ("Impressions",  ["Instagram Impressions"]),
            ]),
            ("YouTube", "youtube", [
                ("Abonnenten", ["Youtube Subscribers"]),
                ("Views",      ["Youtube Views"]),
                ("Likes",      ["Youtube Likes | Dislikes | Shares"]),
            ]),
            ("X / Twitter", "twitter", [
                ("Followers", ["X - Twitter Followers"]),
                ("Likes",     ["X - Twitter Likes"]),
                ("Views",     ["X - Twitter Views | Live | Comments"]),
                ("Retweets",  ["X - Twitter Retweets"]),
            ]),
        ]

        def best_price(api_cats: list[str]) -> float | None:
            candidates = []
            for cat in api_cats:
                candidates.extend(by_cat.get(cat, []))
            if not candidates:
                return None
            cheapest = min(candidates, key=lambda s: float(s.get("rate", 9999)))
            return float(cheapest.get("rate", 0)) * MARGIN_PREISLISTE

        PLATFORMS_CFG = [
            ("TikTok",      "tiktok",    [
                ("Followers", ["Tiktok Followers"]),
                ("Views",     ["Tiktok Views"]),
                ("Likes",     ["Tiktok Likes"]),
                ("Shares",    ["Tiktok Shares | Saves | Downloads"]),
            ]),
            ("Instagram",   "instagram", [
                ("Followers",   ["Instagram Followers [Guaranteed]", "Instagram Followers [Not Guaranteed]"]),
                ("Views",       ["Instagram Views"]),
                ("Likes",       ["Instagram Likes"]),
                ("Saves",       ["Instagram Saves"]),
                ("Impressions", ["Instagram Impressions"]),
            ]),
            ("YouTube",     "youtube",   [
                ("Abonnenten", ["Youtube Subscribers"]),
                ("Views",      ["Youtube Views"]),
                ("Likes",      ["Youtube Likes | Dislikes | Shares"]),
            ]),
            ("X / Twitter", "twitter",   [
                ("Followers", ["X - Twitter Followers"]),
                ("Likes",     ["X - Twitter Likes"]),
                ("Views",     ["X - Twitter Views | Live | Comments"]),
                ("Retweets",  ["X - Twitter Retweets"]),
            ]),
        ]

        e = discord.Embed(color=0x2b2d31)
        e.description = (
            "### Preisliste\n"
            "Alle Preise gelten pro **1.000 Einheiten**, Mindestbestellung **1.000**."
        )

        for platform_name, emoji_key, services in PLATFORMS_CFG:
            emoji = ge(self.bot, emoji_key)
            header = f"{emoji}  **{platform_name}**" if emoji else f"**{platform_name}**"

            rows = []
            for svc_label, api_cats in services:
                price = best_price(api_cats)
                price_str = f"`{price:.2f} $`" if price else "`–`"
                rows.append(f"> {svc_label:<13} {price_str}")

            e.add_field(
                name=header,
                value="\n".join(rows),
                inline=True,
            )

        e.set_footer(text="Professional Marketplace")
        await kanal.send(embed=e, view=KaufTicketView())
        await interaction.followup.send(f"Serviceliste in {kanal.mention} gepostet.", ephemeral=True)


    @app_commands.command(name="accountshop", description="Postet den Account-Shop in den festgelegten Kanal")
    @app_commands.describe(bild="Banner-Bild hochladen")
    @app_commands.checks.has_permissions(administrator=True)
    async def accountshop(self, interaction: discord.Interaction, bild: discord.Attachment):
        await interaction.response.defer(ephemeral=True)

        kanal = self.bot.get_channel(1499436809183301743)
        if not kanal:
            return await interaction.followup.send("Kanal nicht gefunden.", ephemeral=True)

        e = discord.Embed(color=0x0e0e0e)
        e.description = (
            "**Preise & weitere Informationen werden im Ticket besprochen.**\n\n"
            "Bei Fragen oder Interesse einfach ein Ticket öffnen —\n"
            "wir melden uns schnellstmöglich."
        )
        e.set_image(url=bild.url)
        e.set_footer(text="Professional Marketplace")

        await kanal.send(embed=e, view=KaufTicketView())
        await interaction.followup.send(f"Account-Shop in {kanal.mention} gepostet.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Packages(bot))
