import json
import logging
import os
import asyncio
import discord
from discord import app_commands
from discord.ext import commands

import config
from utils.style import embed, C_DEFAULT, C_SUCCESS, C_ERROR, C_WARNING

log = logging.getLogger("economy")

BALANCES_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "user_balances.json")

def load_balances():
    if not os.path.exists(BALANCES_FILE):
        return {}
    try:
        with open(BALANCES_FILE, "r") as f:
            return json.load(f)
    except:
        return {}

def save_balances(data):
    os.makedirs(os.path.dirname(BALANCES_FILE), exist_ok=True)
    with open(BALANCES_FILE, "w") as f:
        json.dump(data, f, indent=4)

def get_balance(user_id: int) -> float:
    balances = load_balances()
    return float(balances.get(str(user_id), 0.0))

def update_balance(user_id: int, amount: float):
    balances = load_balances()
    uid = str(user_id)
    balances[uid] = balances.get(uid, 0.0) + amount
    save_balances(balances)

class Economy(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def log_transaction(self, actor: discord.Member, target: discord.User, betrag: float, aktion: str, neuer_stand: float):
        kanal = self.bot.get_channel(config.CHANNEL_ECONOMY_LOG)
        if kanal:
            e = embed(
                "TRANSAKTION: GUTHABEN",
                description=(
                    f"**Aktion:** {aktion}\n"
                    f"**Nutzer:** {target.mention} (`{target.id}`)\n"
                    f"**Betrag:** {betrag:+.2f} USD\n"
                    f"**Neuer Stand:** **{neuer_stand:.2f} USD**\n"
                    f"**Durchgeführt von:** {actor.mention}"
                ),
                color=C_DEFAULT,
                timestamp=True
            )
            await kanal.send(embed=e)

    # ── Admin Befehle ───────────────────────────────────────────

    @app_commands.command(name="addbalance", description="Fügt einem Nutzer Guthaben hinzu")
    @app_commands.describe(nutzer="Der Nutzer", betrag="Menge an Guthaben")
    @app_commands.checks.has_permissions(administrator=True)
    async def addbalance(self, interaction: discord.Interaction, nutzer: discord.User, betrag: float):
        update_balance(nutzer.id, betrag)
        new_bal = get_balance(nutzer.id)
        
        member = interaction.guild.get_member(nutzer.id)
        role_added = False
        if member:
            role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
            if role:
                try:
                    await member.add_roles(role)
                    role_added = True
                except: pass

        msg = f"✅ **{betrag:.2f} USD** zu {nutzer.mention} hinzugefügt.\nNeuer Stand: **{new_bal:.2f} USD**"
        if role_added:
            msg += f"\n✨ Nutzer hat die Rolle <@&{config.CUSTOMER_ROLLE_ID}> erhalten."
            
        await interaction.response.send_message(msg, ephemeral=True)
        await self.log_transaction(interaction.user, nutzer, betrag, "Einzahlung / Bonus", new_bal)
        try:
            await nutzer.send(embed=embed(
                "Guthaben erhalten 💰",
                description=f"Deinem Konto wurden **{betrag:.2f} USD** gutgeschrieben.\nNeuer Stand: **{new_bal:.2f} USD**",
                color=C_SUCCESS
            ))
        except: pass

    @app_commands.command(name="removebalance", description="Zieht einem Nutzer Guthaben ab")
    @app_commands.checks.has_permissions(administrator=True)
    async def removebalance(self, interaction: discord.Interaction, nutzer: discord.User, betrag: float):
        update_balance(nutzer.id, -betrag)
        new_bal = get_balance(nutzer.id)
        
        if new_bal <= 0:
            member = interaction.guild.get_member(nutzer.id)
            if member:
                role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
                if role and role in member.roles:
                    try: await member.remove_roles(role)
                    except: pass

        await interaction.response.send_message(f"✅ **{betrag:.2f} USD** von {nutzer.mention} abgezogen.\nNeuer Stand: **{new_bal:.2f} USD**", ephemeral=True)
        await self.log_transaction(interaction.user, nutzer, -betrag, "Abzug / Korrektur", new_bal)

    @app_commands.command(name="setbalance", description="Setzt das Guthaben eines Nutzers")
    @app_commands.checks.has_permissions(administrator=True)
    async def setbalance(self, interaction: discord.Interaction, nutzer: discord.User, betrag: float):
        old_bal = get_balance(nutzer.id)
        balances = load_balances()
        balances[str(nutzer.id)] = betrag
        save_balances(balances)
        
        member = interaction.guild.get_member(nutzer.id)
        if member:
            role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
            if role:
                if betrag <= 0 and role in member.roles:
                    try: await member.remove_roles(role)
                    except: pass
                elif betrag > 0 and role not in member.roles:
                    try: await member.add_roles(role)
                    except: pass

        await interaction.response.send_message(f"✅ Guthaben von {nutzer.mention} auf **{betrag:.2f} USD** gesetzt.", ephemeral=True)
        await self.log_transaction(interaction.user, nutzer, betrag - old_bal, "Manuelles Setzen", betrag)

    # ── User Befehle ────────────────────────────────────────────

    @app_commands.command(name="balance", description="Zeigt dein aktuelles Guthaben")
    async def balance(self, interaction: discord.Interaction):
        allowed_role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
        if not interaction.user.guild_permissions.administrator and (
            not allowed_role or allowed_role not in interaction.user.roles
        ):
            return await interaction.response.send_message("Du hast keine Berechtigung für diesen Command.", ephemeral=True)
        bal = get_balance(interaction.user.id)
        await interaction.response.send_message(
            embed=embed(
                "Dein Guthaben 💳",
                description=f"Aktueller Stand: **{bal:.2f} USD**",
                color=C_DEFAULT
            ),
            ephemeral=True
        )

    # ── Setup Befehle ───────────────────────────────────────────

    @app_commands.command(name="setup_economy", description="Postet Info & Shop-Interface (Nur Admin)")
    @app_commands.checks.has_permissions(administrator=True)
    async def setup_economy(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        
        # 1. Info Channel
        info_channel = self.bot.get_channel(config.CHANNEL_ECONOMY_INFO)
        if info_channel:
            e = embed(
                "MARKETPLACE · GUTHABEN-SYSTEM",
                description=(
                    "Willkommen im Professional Marketplace. Hier finden Sie alle Informationen zur Verwaltung Ihres Guthabens.\n\n"
                    "**Ablauf der Aufladung**\n"
                    "1. Klicken Sie auf die Schaltfläche unten, um ein Ticket zu eröffnen.\n"
                    "2. Geben Sie den gewünschten Betrag und die Zahlungsmethode an.\n"
                    "3. Nach Verifizierung der Zahlung wird Ihr Guthaben umgehend gutgeschrieben.\n\n"
                    "**Akzeptierte Zahlungsmethoden**\n"
                    "• **Kryptowährungen** (LTC, BTC, USDT): Gebührenfrei\n"
                    "• **Paysafecard**: Zzgl. 20% Bearbeitungsgebühr\n\n"
                    "**Hinweis**\n"
                    "Die Nutzung des automatisierten Shops erfordert ein positives Guthaben. Alle Transaktionen werden verschlüsselt und sicher verarbeitet."
                ),
                color=C_DEFAULT
            )
            view = BalanceTopupView()
            await info_channel.send(embed=e, view=view)

        # 2. Shop Channel
        shop_channel = self.bot.get_channel(config.CHANNEL_SHOP_BUY)
        if shop_channel:
            e = embed(
                "AUTOMATISIERTER SHOP",
                description=(
                    "Verwenden Sie Ihr Guthaben für den Erwerb von Social Media Dienstleistungen.\n\n"
                    "**Bestellvorgang**\n"
                    "Nutzen Sie den Befehl `/buy` direkt in diesem Kanal.\n"
                    "Wählen Sie die gewünschte Plattform sowie die Menge aus.\n\n"
                    "**Sicherheit**\n"
                    "Bestellungen werden sofort nach Aufgabe an das Panel übermittelt. Sie erhalten Status-Updates per Privatnachricht."
                ),
                color=C_SUCCESS
            )
            await shop_channel.send(embed=e)

        await interaction.followup.send("✅ Economy-Setup abgeschlossen.", ephemeral=True)

    # ── Event Listener ──────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        
        if message.channel.id == config.CHANNEL_SHOP_BUY:
            # Wenn es keine Slash-Command Interaktion ist, löschen
            if not message.interaction:
                try:
                    await message.delete()
                except:
                    pass

class BalanceTopupView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Guthaben aufladen", style=discord.ButtonStyle.secondary, custom_id="btn_topup")
    async def topup(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        user = interaction.user
        
        # Ticket erstellen
        category = guild.get_channel(config.CAT_BALANCE_TICKETS)
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            user: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
            guild.get_role(config.ADMIN_ROLLE_ID): discord.PermissionOverwrite(read_messages=True, send_messages=True)
        }
        
        channel = await guild.create_text_channel(
            name=f"balance-{user.name}",
            category=category,
            overwrites=overwrites
        )
        
        e = embed(
            "GUTHABEN-AUFLADUNG",
            description=(
                f"Guten Tag {user.mention},\n\n"
                "Bitte geben Sie den Betrag an, den Sie aufladen möchten.\n\n"
                "**Zahlungsinformationen**\n"
                "• **Kryptowährungen**: LTC, BTC, USDT (Gebührenfrei)\n"
                "• **Paysafecard**: Zzgl. 20% Gebühr\n\n"
                "Ein Administrator wird Ihnen in Kürze die Zahlungsdetails übermitteln."
            ),
            color=C_DEFAULT
        )
        await channel.send(content=f"{user.mention} | <@&{config.ADMIN_ROLLE_ID}>", embed=e)
        await interaction.response.send_message(f"✅ Ticket erstellt: {channel.mention}", ephemeral=True)

async def setup(bot):
    await bot.add_cog(Economy(bot))
