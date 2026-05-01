import json
import os
from datetime import datetime

import discord
from discord.ext import commands
from discord import app_commands

from config import ADMIN_ROLLE_ID
from utils.style import embed, C_DEFAULT

VOUCHES_FILE = "vouches.json"
VOUCH_PUBLIC_LOG_ID = 1497672893402845275


class VouchActionView(discord.ui.View):
    def __init__(self, seller: discord.Member, buyer: discord.Member, cog, produkt: str = ""):
        super().__init__(timeout=300)
        self.seller = seller
        self.buyer = buyer
        self.cog = cog
        self.produkt = produkt

    async def add_vouch(self, interaction: discord.Interaction, sterne: int):
        if interaction.user.id != self.buyer.id:
            await interaction.response.send_message("Nur der Käufer kann eine Bewertung abgeben.", ephemeral=True)
            return

        data = self.cog.load_json(VOUCHES_FILE, {})
        s_id = str(self.seller.id)
        if s_id not in data:
            data[s_id] = []

        data[s_id].append({
            "von_id": self.buyer.id,
            "von_name": str(self.buyer),
            "sterne": sterne,
            "produkt": self.produkt,
            "datum": datetime.now().strftime("%d.%m.%Y %H:%M"),
        })
        self.cog.save_json(VOUCHES_FILE, data)

        log_kanal = self.cog.bot.get_channel(VOUCH_PUBLIC_LOG_ID)
        if log_kanal:
            log_embed = embed("Neue Bewertung", color=C_DEFAULT, timestamp=True)
            log_embed.description = f"{self.buyer.mention} hat {self.seller.mention} bewertet."
            log_embed.add_field(name="Bewertung", value=f"{sterne}/5", inline=True)
            if self.produkt:
                log_embed.add_field(name="Produkt", value=self.produkt, inline=True)
            log_embed.set_thumbnail(url=self.seller.display_avatar.url)
            await log_kanal.send(embed=log_embed)

        success_embed = embed(
            "Bewertung eingegangen",
            description="Vielen Dank für dein Feedback. Deine Bewertung wurde gespeichert.",
        )
        await interaction.response.edit_message(content=None, embed=success_embed, view=None)

    @discord.ui.button(label="1", style=discord.ButtonStyle.secondary)
    async def s1(self, it, bt): await self.add_vouch(it, 1)
    @discord.ui.button(label="2", style=discord.ButtonStyle.secondary)
    async def s2(self, it, bt): await self.add_vouch(it, 2)
    @discord.ui.button(label="3", style=discord.ButtonStyle.secondary)
    async def s3(self, it, bt): await self.add_vouch(it, 3)
    @discord.ui.button(label="4", style=discord.ButtonStyle.secondary)
    async def s4(self, it, bt): await self.add_vouch(it, 4)
    @discord.ui.button(label="5", style=discord.ButtonStyle.secondary)
    async def s5(self, it, bt): await self.add_vouch(it, 5)


class Features(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def load_json(self, file, default):
        if not os.path.exists(file):
            return default
        with open(file, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_json(self, file, data):
        with open(file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    vouch_group = app_commands.Group(name="vouch", description="Vouch System")

    @vouch_group.command(name="add", description="Bewertungsanfrage stellen")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.describe(käufer="Der Käufer", produkt="Was wurde gekauft?")
    async def vouch_add(self, interaction: discord.Interaction, käufer: discord.Member, produkt: str):
        e = embed(
            "Bewertung abgeben",
            description=f"Wie war deine Erfahrung mit **{interaction.user.display_name}**? Wähle eine Bewertung von 1–5.",
        )
        e.add_field(name="Gekauftes Produkt", value=produkt, inline=False)
        try:
            await käufer.send(embed=e, view=VouchActionView(interaction.user, käufer, self, produkt))
            await interaction.response.send_message(
                f"Bewertungsanfrage wurde an {käufer.mention} gesendet.", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                f"{käufer.mention} hat DMs deaktiviert. Bewertung konnte nicht zugestellt werden.", ephemeral=True
            )

    @vouch_group.command(name="list", description="Bewertungen eines Nutzers anzeigen")
    async def vouch_list(self, interaction: discord.Interaction, user: discord.Member = None):
        user = user or interaction.user
        data = self.load_json(VOUCHES_FILE, {})
        u_id = str(user.id)
        if u_id not in data or not data[u_id]:
            return await interaction.response.send_message("Keine Bewertungen vorhanden.", ephemeral=True)

        vouches = data[u_id]
        sterne = [v["sterne"] for v in vouches]
        schnitt = sum(sterne) / len(sterne)
        e = embed(
            f"Bewertungen für {user.display_name}",
            description=f"Durchschnitt: **{round(schnitt, 2)}/5** ({len(vouches)} Bewertungen)",
        )
        for v in vouches[-5:]:
            produkt_info = f" · {v['produkt']}" if v.get("produkt") else ""
            e.add_field(name=f"{v['sterne']}/5 von {v['von_name']}", value=f"{v['datum']}{produkt_info}", inline=False)
        await interaction.response.send_message(embed=e)

    @vouch_group.command(name="team", description="Bewertungen aller Teammitglieder")
    async def vouch_team(self, interaction: discord.Interaction):
        data = self.load_json(VOUCHES_FILE, {})
        admin_rolle = interaction.guild.get_role(ADMIN_ROLLE_ID)
        if not admin_rolle:
            return await interaction.response.send_message("Admin-Rolle nicht konfiguriert.", ephemeral=True)

        e = embed("Team-Bewertungen", description="Übersicht aller Bewertungen im Team.")
        gesamt_sterne = 0
        gesamt_anzahl = 0

        for member in admin_rolle.members:
            u_id = str(member.id)
            if u_id in data and data[u_id]:
                sterne = [v["sterne"] for v in data[u_id]]
                schnitt = sum(sterne) / len(sterne)
                anzahl = len(sterne)
                gesamt_sterne += sum(sterne)
                gesamt_anzahl += anzahl
                e.add_field(name=member.display_name, value=f"{round(schnitt, 1)}/5 ({anzahl})", inline=True)

        if gesamt_anzahl > 0:
            e.set_footer(text=f"Gesamtdurchschnitt: {round(gesamt_sterne / gesamt_anzahl, 2)}/5 | {gesamt_anzahl} Bewertungen")

        await interaction.response.send_message(embed=e)

    @vouch_group.command(name="clear", description="Alle Bewertungen löschen")
    @app_commands.checks.has_permissions(administrator=True)
    async def vouch_clear(self, interaction: discord.Interaction):
        self.save_json(VOUCHES_FILE, {})
        await interaction.response.send_message("Alle Bewertungen gelöscht.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Features(bot))
