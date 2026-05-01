import asyncio
import io
import logging
from datetime import datetime

import discord
from discord.ext import commands
from discord import app_commands

import config
from utils.style import embed, C_DEFAULT
from utils.emojis import ge

log = logging.getLogger("shop")

SHOP_FILE = "shop_data.json"

import json
import os


class Shop(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def load_data(self, file, default):
        if not os.path.exists(file):
            return default
        with open(file, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_data(self, file, data):
        with open(file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    async def create_transcript(self, channel):
        messages = []
        async for msg in channel.history(limit=None, oldest_first=True):
            timestamp = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
            messages.append(f"[{timestamp}] {msg.author}: {msg.content}")
        buffer = io.BytesIO("\n".join(messages).encode("utf-8"))
        return discord.File(buffer, filename=f"transcript-{channel.name}.txt")

    def is_admin(self, interaction: discord.Interaction):
        admin_rolle = interaction.guild.get_role(config.ADMIN_ROLLE_ID)
        return (admin_rolle in interaction.user.roles) or interaction.user.guild_permissions.administrator

    shop_group = app_commands.Group(name="shop", description="Shop System")

    @shop_group.command(name="view", description="Öffnet den Shop")
    async def view(self, interaction: discord.Interaction):
        view = CategoryView(self)
        e = embed("Shop", description="Wähle eine Plattform:")
        await interaction.response.send_message(embed=e, view=view, ephemeral=True)

    @shop_group.command(name="add", description="Produkt hinzufügen")
    @app_commands.choices(kategorie=[
        app_commands.Choice(name="TikTok",     value="TikTok"),
        app_commands.Choice(name="Instagram",  value="Instagram"),
        app_commands.Choice(name="YouTube",    value="YouTube"),
        app_commands.Choice(name="Twitch",     value="Twitch"),
        app_commands.Choice(name="Sonstiges",  value="Sonstiges"),
    ])
    async def add(self, interaction, kategorie: str, name: str, preis: float, beschreibung: str):
        if not self.is_admin(interaction):
            return await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
        data = self.load_data(SHOP_FILE, {"products": {}})
        data["products"][name] = {
            "name": name,
            "preis": preis,
            "beschreibung": beschreibung,
            "kategorie": kategorie,
            "stock": [],
        }
        self.save_data(SHOP_FILE, data)
        await interaction.response.send_message(f"Produkt {name} ({kategorie}) hinzugefügt.", ephemeral=True)

    async def create_order_ticket(self, interaction: discord.Interaction, name: str, kategorie: str):
        guild = interaction.guild
        user = interaction.user
        try:
            await interaction.response.defer(ephemeral=True)
        except Exception:
            pass

        cat_map = {
            "TikTok": config.CAT_TIKTOK,
            "Instagram": config.CAT_INSTAGRAM,
            "YouTube": config.CAT_YOUTUBE,
            "Twitch": config.CAT_TWITCH,
            "Sonstiges": config.CAT_SONSTIGES,
        }
        cat_id = cat_map.get(kategorie)
        category = guild.get_channel(cat_id) if cat_id else guild.get_channel(config.BUY_KATEGORIE_ID)

        admin_role = guild.get_role(config.ADMIN_ROLLE_ID)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
        }
        if admin_role:
            overwrites[admin_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

        try:
            base_name = f"order-{kategorie.lower()}-{user.name[:10]}"
            existing = {ch.name for ch in guild.text_channels}
            kanal_name = base_name
            counter = 2
            while kanal_name in existing:
                kanal_name = f"{base_name}-{counter}"
                counter += 1

            channel = await guild.create_text_channel(
                name=kanal_name,
                category=category,
                overwrites=overwrites,
            )
            plat_emoji = ge(self.bot, _PLATFORM_EMOJIS.get(kategorie, ""))
            plat_label = f"{plat_emoji}  {kategorie}" if plat_emoji else kategorie
            e = embed(f"Neue Bestellung · {plat_label}", color=C_DEFAULT, timestamp=True)
            e.add_field(name="Kunde", value=user.mention, inline=True)
            e.add_field(name="Produkt", value=f"**{name}**", inline=False)

            view = discord.ui.View(timeout=None)
            btn = discord.ui.Button(label="Ticket schließen & archivieren", style=discord.ButtonStyle.danger)

            async def close_callback(it):
                if it.user.guild_permissions.administrator or (admin_role and admin_role in it.user.roles):
                    await it.response.send_message("Ticket wird archiviert...")
                    f = await self.create_transcript(it.channel)
                    lk = self.bot.get_channel(config.ORDER_LOG_KANAL_ID)
                    if lk:
                        archive_embed = embed("Archiviertes Ticket", description=f"Kanal: `{it.channel.name}`")
                        await lk.send(embed=archive_embed, file=f)
                    await asyncio.sleep(2)
                    await it.channel.delete()

            btn.callback = close_callback
            view.add_item(btn)

            await channel.send(content=f"{user.mention} | <@&{config.ADMIN_ROLLE_ID}>", embed=e, view=view)
            await interaction.followup.send(f"Ticket erstellt: {channel.mention}", ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send("Fehlende Berechtigungen zum Erstellen des Kanals.", ephemeral=True)
        except Exception as exc:
            log.error("Order ticket creation failed: %s", exc)
            await interaction.followup.send("Ein Fehler ist aufgetreten.", ephemeral=True)


_PLATFORM_EMOJIS = {
    "TikTok":    "tiktok",
    "Instagram": "instagram",
    "YouTube":   "youtube",
    "Twitch":    "twitch",
}


class CategoryView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=60)
        self.cog = cog
        bot = cog.bot
        options = []
        for label in ["TikTok", "Instagram", "YouTube", "Twitch", "Sonstiges"]:
            emoji_str = ge(bot, _PLATFORM_EMOJIS.get(label, "")) if label in _PLATFORM_EMOJIS else None
            emoji_obj = discord.utils.get(bot.emojis, name=_PLATFORM_EMOJIS.get(label, "")) if label in _PLATFORM_EMOJIS else None
            options.append(discord.SelectOption(label=label, value=label, emoji=emoji_obj))
        select = discord.ui.Select(placeholder="Plattform wählen...", options=options)
        select.callback = self.select_callback
        self.add_item(select)

    async def select_callback(self, interaction: discord.Interaction, select: discord.ui.Select):
        k = select.values[0]
        data = self.cog.load_data(SHOP_FILE, {"products": {}})
        f = [p for p in data["products"].values() if p.get("kategorie") == k]
        if not f:
            return await interaction.response.send_message("Keine Produkte in dieser Kategorie.", ephemeral=True)
        await interaction.response.edit_message(embed=embed(f"Produkte: {k}"), view=ProductView(self.cog, f, k))


class ProductView(discord.ui.View):
    def __init__(self, cog, products, kategorie):
        super().__init__(timeout=60)
        for p in products:
            self.add_item(ProductButton(cog, p["name"], kategorie))


class ProductButton(discord.ui.Button):
    def __init__(self, cog, name, kategorie):
        super().__init__(label=f"{name} bestellen", style=discord.ButtonStyle.secondary)
        self.cog = cog
        self.p_name = name
        self.kat = kategorie

    async def callback(self, interaction):
        await self.cog.create_order_ticket(interaction, self.p_name, self.kat)


async def setup(bot):
    await bot.add_cog(Shop(bot))
