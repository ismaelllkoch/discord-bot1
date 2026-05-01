import json
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from utils.style import embed, C_DEFAULT, C_WARNING, C_ERROR

ORDERS_FILE  = "orders.json"
WARNS_FILE   = "warns.json"
VOUCHES_FILE = "vouches.json"


def _load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class Utility(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    util_group = app_commands.Group(name="util", description="Hilfreiche Befehle")

    @util_group.command(name="botstats", description="Bot-Statistiken")
    async def botstats(self, interaction: discord.Interaction):
        e = embed("Bot-Statistiken")
        e.add_field(name="Server", value=str(len(self.bot.guilds)), inline=True)
        e.add_field(name="Latenz", value=f"{round(self.bot.latency * 1000)} ms", inline=True)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @util_group.command(name="faq", description="FAQ System")
    async def faq(self, interaction: discord.Interaction, suche: str = None):
        await interaction.response.send_message("FAQ wird geladen...", ephemeral=True)

    @util_group.command(name="stats", description="Vollständige Nutzer-Statistiken")
    @app_commands.describe(member="Nutzer (leer = du selbst)")
    async def stats(self, interaction: discord.Interaction, member: discord.Member = None):
        await interaction.response.defer(ephemeral=True)
        member = member or interaction.user

        # ── Daten laden ──────────────────────────────────────────
        orders_data = _load(ORDERS_FILE, {"orders": {}})
        warns_data  = _load(WARNS_FILE, {})
        vouch_data  = _load(VOUCHES_FILE, {})

        # Bestellungen
        user_orders = [
            o for o in orders_data["orders"].values()
            if o.get("user_id") == member.id
        ]
        total_spent    = sum(o.get("preis", 0) for o in user_orders)
        order_count    = len(user_orders)
        active_orders  = [o for o in user_orders if o["status"] not in ("Abgeschlossen", "Storniert")]
        done_orders    = [o for o in user_orders if o["status"] == "Abgeschlossen"]

        # Verwarnungen
        warns = warns_data.get(str(member.id), [])
        warn_count = len(warns)

        # Vouches erhalten
        vouches = vouch_data.get(str(member.id), [])
        vouch_count = len(vouches)
        vouch_avg   = round(sum(v["sterne"] for v in vouches) / vouch_count, 1) if vouches else 0

        # Account-Alter
        now = datetime.now(timezone.utc)
        account_age = (now - member.created_at).days
        server_days = (now - member.joined_at.replace(tzinfo=timezone.utc)).days if member.joined_at else 0

        # Timeout-Status
        timed_out = member.timed_out_until is not None and member.timed_out_until.replace(tzinfo=timezone.utc) > now

        # Rollen (ohne @everyone)
        rollen = [r.mention for r in reversed(member.roles) if r.name != "@everyone"]

        # ── Embed bauen ───────────────────────────────────────────
        color = C_ERROR if warn_count >= 3 else (C_WARNING if warn_count > 0 else C_DEFAULT)
        e = embed(f"Profil · {member.display_name}", color=color)
        e.set_thumbnail(url=member.display_avatar.url)

        # Basis-Info
        e.add_field(name="Account erstellt", value=f"{member.created_at.strftime('%d.%m.%Y')} ({account_age} Tage)", inline=True)
        e.add_field(name="Server beigetreten", value=f"{member.joined_at.strftime('%d.%m.%Y')} ({server_days} Tage)" if member.joined_at else "—", inline=True)
        e.add_field(name="Status", value="Stummgeschaltet" if timed_out else "Aktiv", inline=True)

        # Finanzen
        e.add_field(name="Bestellungen gesamt", value=str(order_count), inline=True)
        e.add_field(name="Davon abgeschlossen", value=str(len(done_orders)), inline=True)
        e.add_field(name="Ausgegeben", value=f"{total_spent:.2f} EUR", inline=True)

        if active_orders:
            aktiv_text = "\n".join(f"`{o.get('produkt', '—')[:30]}` · {o['status']}" for o in active_orders[:3])
            if len(active_orders) > 3:
                aktiv_text += f"\n+{len(active_orders) - 3} weitere"
            e.add_field(name="Aktive Bestellungen", value=aktiv_text, inline=False)

        # Sicherheit
        e.add_field(name="Verwarnungen", value=f"{warn_count}/5", inline=True)
        e.add_field(name="Bewertungen erhalten", value=f"{vouch_count} ({vouch_avg}/5)" if vouch_count else "Keine", inline=True)
        e.add_field(name="​", value="​", inline=True)

        if warns:
            warn_text = "\n".join(f"`{w['datum']}` {w['grund'][:40]}" for w in warns[-3:])
            if warn_count > 3:
                warn_text += f"\n+{warn_count - 3} weitere"
            e.add_field(name="Letzte Verwarnungen", value=warn_text, inline=False)

        # Rollen
        if rollen:
            rollen_text = " ".join(rollen[:10])
            if len(rollen) > 10:
                rollen_text += f" +{len(rollen) - 10}"
            e.add_field(name="Rollen", value=rollen_text, inline=False)

        e.set_footer(text=f"ID: {member.id} · Professional Marketplace")
        await interaction.followup.send(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Utility(bot))
