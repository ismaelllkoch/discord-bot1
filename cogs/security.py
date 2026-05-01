import asyncio
import json
import logging
import os
from datetime import datetime, timedelta

import discord
from discord.ext import commands
from discord import app_commands

from config import ADMIN_ROLLE_ID, WARN_LOG_KANAL_ID, SPAM_LOG_KANAL_ID
from utils.style import embed, C_ERROR

log = logging.getLogger("security")

WARNS_FILE     = "warns.json"
WHITELIST_FILE = "whitelist.json"
BAD_WORDS = [
    "hurensohn", "bastard", "nigger", "faggot",
    "wichser", "arschloch", "sohn einer hure", "huren",
]


class Security(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.spam_control = {}  # {user_id: [timestamps]}

    def load_data(self, file):
        if not os.path.exists(file):
            return [] if "whitelist" in file else {}
        with open(file, "r", encoding="utf-8") as f:
            return json.load(f)

    def save_data(self, file, data):
        with open(file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    def is_whitelisted(self, member):
        if member.guild_permissions.administrator:
            return True
        if any(role.id == ADMIN_ROLLE_ID for role in member.roles):
            return True
        whitelist = self.load_data(WHITELIST_FILE)
        if str(member.id) in whitelist:
            return True
        for role in member.roles:
            if str(role.id) in whitelist:
                return True
        return False

    async def log_security(self, title, member, reason, details=None, spam=False):
        kanal_id = SPAM_LOG_KANAL_ID if spam else WARN_LOG_KANAL_ID
        log_kanal = self.bot.get_channel(kanal_id)
        if not log_kanal:
            return
        e = embed("", color=C_ERROR, timestamp=True)
        e.set_author(name=title, icon_url=member.display_avatar.url)
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name="Nutzer", value=f"{member.mention}\n`{member} ({member.id})`", inline=False)
        e.add_field(name="Grund", value=reason, inline=True)

        if not spam:
            data = self.load_data(WARNS_FILE)
            warn_count = len(data.get(str(member.id), []))
            e.add_field(name="Verwarnungsstand", value=f"{warn_count}/5", inline=True)

        if details:
            e.add_field(name="Details", value=f"```\n{details}\n```", inline=False)
        await log_kanal.send(embed=e, delete_after=86400)

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or not message.guild:
            return
        if self.is_whitelisted(message.author):
            return

        content = message.content.lower()
        for word in BAD_WORDS:
            if word in content:
                try:
                    await message.delete()
                except discord.Forbidden:
                    pass
                await self.log_security("Nachricht blockiert", message.author, f"Wort: ||{word}||")
                await self.add_warn_intern(message.author, "Automod: Verwendung verbotener Begriffe", "System")
                return

        u_id = message.author.id
        now = datetime.now()
        if u_id not in self.spam_control:
            self.spam_control[u_id] = []
        self.spam_control[u_id].append(now)
        self.spam_control[u_id] = [t for t in self.spam_control[u_id] if now - t < timedelta(seconds=5)]

        if len(self.spam_control[u_id]) >= 5:
            try:
                await message.delete()
            except discord.Forbidden:
                pass
            try:
                await message.author.timeout(timedelta(minutes=2), reason="Automod: Spam")
            except (discord.Forbidden, discord.HTTPException):
                pass
            await message.channel.send(
                f"{message.author.mention} wurde wegen Spam für 2 Minuten stummgeschaltet.",
                delete_after=8,
            )
            await self.log_security("Spam erkannt", message.author, "Zu hohe Nachrichtenfrequenz", spam=True)
            await self.add_warn_intern(message.author, "Automod: Spam", "System")
            self.spam_control[u_id] = []

    async def add_warn_intern(self, member, grund, admin_name):
        data = self.load_data(WARNS_FILE)
        m_id = str(member.id)
        if m_id not in data:
            data[m_id] = []
        data[m_id].append({
            "grund": grund,
            "admin": admin_name,
            "datum": datetime.now().strftime("%d.%m.%Y %H:%M"),
        })
        self.save_data(WARNS_FILE, data)
        count = len(data[m_id])

        try:
            e = discord.Embed(title="⚠️ Verwarnung", color=0x8b1a1a, timestamp=datetime.now())
            e.description = (
                f"Du wurdest auf **{member.guild.name}** verwarnt.\n\n"
                f"**Grund:** {grund}\n"
                f"**Stand:** {count}/5"
            )
            if count == 3:
                e.add_field(name="Sanktion", value="12 Stunden Timeout.", inline=False)
            if count >= 5:
                e.add_field(name="Sanktion", value="Permanenter Ausschluss.", inline=False)
            e.set_footer(text="Professional Marketplace")
            await member.send(embed=e)
        except discord.Forbidden:
            pass

        if count == 3:
            await member.timeout(timedelta(hours=12), reason="3 Verwarnungen")
            await self.log_security("Automatischer Timeout", member, "3 Verwarnungen erreicht")
        elif count >= 5:
            await member.ban(reason="5 Verwarnungen")
            await self.log_security("Automatischer Ban", member, "5 Verwarnungen erreicht")
        else:
            await self.log_security("Verwarnung erteilt", member, grund, f"Stand: {count}/5")

    whitelist_group = app_commands.Group(name="whitelist", description="Whitelist Verwaltung")

    @whitelist_group.command(name="add", description="Nutzer/Rolle befreien")
    @app_commands.checks.has_permissions(administrator=True)
    async def wl_add(self, interaction: discord.Interaction, target: discord.Role | discord.Member):
        data = self.load_data(WHITELIST_FILE)
        t_id = str(target.id)
        if t_id not in data:
            data.append(t_id)
            self.save_data(WHITELIST_FILE, data)
            await interaction.response.send_message(f"{target.name} zur Whitelist hinzugefügt.", ephemeral=True)
        else:
            await interaction.response.send_message("Bereits vorhanden.", ephemeral=True)

    @whitelist_group.command(name="remove", description="Von Whitelist entfernen")
    @app_commands.checks.has_permissions(administrator=True)
    async def wl_remove(self, interaction: discord.Interaction, target: discord.Role | discord.Member):
        data = self.load_data(WHITELIST_FILE)
        t_id = str(target.id)
        if t_id in data:
            data.remove(t_id)
            self.save_data(WHITELIST_FILE, data)
            await interaction.response.send_message(f"{target.name} von Whitelist entfernt.", ephemeral=True)
        else:
            await interaction.response.send_message("Nicht vorhanden.", ephemeral=True)

    @whitelist_group.command(name="list", description="Zeigt die Whitelist")
    @app_commands.checks.has_permissions(administrator=True)
    async def wl_list(self, interaction: discord.Interaction):
        data = self.load_data(WHITELIST_FILE)
        if not data:
            return await interaction.response.send_message("Whitelist ist leer.", ephemeral=True)
        await interaction.response.send_message(f"**Whitelist IDs:**\n{', '.join(data)}", ephemeral=True)

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if message.author.bot or self.is_whitelisted(message.author):
            return
        if message.mentions or message.role_mentions:
            await asyncio.sleep(1)
            await message.channel.send(
                content=f"{message.author.mention} hat eine Nachricht mit einem Ping gelöscht.",
                delete_after=300,
            )


async def setup(bot):
    await bot.add_cog(Security(bot))
