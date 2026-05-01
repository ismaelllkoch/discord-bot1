import asyncio
import json
import logging
import os
from datetime import datetime, timedelta

import discord
from discord.ext import commands, tasks
from discord import app_commands

import config
from utils.style import embed, C_DEFAULT

log = logging.getLogger("marketing")

USER_DATA_FILE = "user_shop_data.json"
SHOP_FILE = "shop_data.json"
NEWSLETTER_ROLLE_ID = 1497666119866257408  # Wer Newsletter empfängt (Verified)
KUNDEN_ROLLE_ID     = 1497666120893731077  # Wird bei Bestellung vergeben


class Marketing(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.check_sales.start()

    def load_data(self, file, default):
        if not os.path.exists(file):
            return default
        with open(file, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_data(self, file, data):
        with open(file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    marketing_group = app_commands.Group(name="marketing", description="Marketing & Promotion")

    @marketing_group.command(name="newsletter", description="Sendet eine DM an alle Kunden")
    @app_commands.checks.has_permissions(administrator=True)
    async def newsletter(self, interaction: discord.Interaction, nachricht: str):

        await interaction.response.defer(ephemeral=True)

        kunden_rolle = interaction.guild.get_role(NEWSLETTER_ROLLE_ID)
        if not kunden_rolle:
            await interaction.followup.send(
                f"Newsletter-Rolle (ID: {NEWSLETTER_ROLLE_ID}) nicht gefunden.",
                ephemeral=True,
            )
            return

        kunden = kunden_rolle.members
        if not kunden:
            await interaction.followup.send(
                f"Die Rolle **{kunden_rolle.name}** hat aktuell keine Mitglieder.",
                ephemeral=True,
            )
            return

        count = 0
        failed = 0
        e = embed("Shop-Update", description=nachricht)
        e.set_footer(text=interaction.guild.name)

        for kunde in kunden:
            if kunde.bot:
                continue
            try:
                await kunde.send(embed=e)
                count += 1
                await asyncio.sleep(0.5)
            except Exception:
                failed += 1

        await interaction.followup.send(
            f"Newsletter an {count} Empfänger gesendet. ({failed} fehlgeschlagen)",
            ephemeral=True,
        )

    async def product_autocomplete(self, interaction, current):
        data = self.load_data(SHOP_FILE, {"products": {}})
        return [
            app_commands.Choice(name=p, value=p)
            for p in data["products"].keys()
            if current.lower() in p.lower()
        ][:25]

    @marketing_group.command(name="flashsale", description="Startet einen Rabatt")
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.autocomplete(produkt=product_autocomplete)
    async def flashsale(self, interaction, produkt: str, rabatt_prozent: int, stunden: int):
        data = self.load_data(SHOP_FILE, {"products": {}, "sales": {}})
        if "sales" not in data:
            data["sales"] = {}

        if produkt in data["products"]:
            orig   = data["products"][produkt]["preis"]
            rabatt = round(orig * (1 - rabatt_prozent / 100), 2)
            data["sales"][produkt] = {
                "original_preis": orig,
                "ende": (datetime.now() + timedelta(hours=stunden)).isoformat(),
            }
            data["products"][produkt]["preis"] = rabatt
            self.save_data(SHOP_FILE, data)
            msg = f"Flash Sale: **{produkt}** jetzt für **{rabatt:.2f} EUR**"
        else:
            msg = f"Anzeige: **{produkt}** mit **-{rabatt_prozent}% Rabatt**"

        await interaction.response.send_message(embed=embed("Aktion gestartet", description=msg))

    @tasks.loop(minutes=5)
    async def check_sales(self):
        data = self.load_data(SHOP_FILE, {"products": {}, "sales": {}})
        jetzt   = datetime.now()
        updated = False
        to_remove = []
        for prod, sale in data.get("sales", {}).items():
            if jetzt > datetime.fromisoformat(sale["ende"]):
                if prod in data["products"]:
                    data["products"][prod]["preis"] = sale["original_preis"]
                to_remove.append(prod)
                updated = True
        for p in to_remove:
            del data["sales"][p]
        if updated:
            self.save_data(SHOP_FILE, data)


async def setup(bot):
    await bot.add_cog(Marketing(bot))
