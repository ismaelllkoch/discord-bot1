import asyncio
import logging
from datetime import datetime, timedelta

import discord
from discord.ext import commands
from discord import app_commands

from config import ADMIN_ROLLE_ID, ADMIN_LOG_KANAL_ID
from utils.style import embed, C_WARNING

log = logging.getLogger("mod")


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def send_mod_log(self, action, target, moderator, reason=None, extra=None):
        log_kanal = self.bot.get_channel(ADMIN_LOG_KANAL_ID)
        if not log_kanal:
            return
        e = embed("", color=C_WARNING, timestamp=True)
        e.set_author(name=action)
        target_value = f"{target.mention}\n`{target} ({target.id})`" if hasattr(target, "id") and hasattr(target, "mention") else str(target)
        e.add_field(name="Ziel", value=target_value, inline=True)
        e.add_field(name="Moderator", value=f"{moderator.mention}\n`{moderator}`", inline=True)
        if reason:
            e.add_field(name="Grund", value=reason, inline=False)
        if extra:
            e.add_field(name="Details", value=f"```\n{extra}\n```", inline=False)
        if hasattr(target, "display_avatar"):
            e.set_thumbnail(url=target.display_avatar.url)
        await log_kanal.send(embed=e, delete_after=86400)

    @app_commands.command(name="ban", description="Bannt einen Nutzer")
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban(self, interaction: discord.Interaction, member: discord.Member, grund: str = "Kein Grund"):
        if member.top_role >= interaction.user.top_role:
            return await interaction.response.send_message("Rolle zu hoch.", ephemeral=True)
        await member.ban(reason=grund)
        await self.send_mod_log("Gebannt", member, interaction.user, grund)
        await interaction.response.send_message(f"Gebannt: {member.mention}", ephemeral=True)

    @app_commands.command(name="unban", description="Entbannt einen Nutzer")
    @app_commands.checks.has_permissions(ban_members=True)
    async def unban(self, interaction: discord.Interaction, user_id: str):
        try:
            uid = int(user_id)
        except ValueError:
            return await interaction.response.send_message("Ungültige User-ID.", ephemeral=True)
        try:
            user = await self.bot.fetch_user(uid)
            await interaction.guild.unban(user)
            await self.send_mod_log("Entbannt", user, interaction.user)
            await interaction.response.send_message(f"{user.name} wurde entbannt.", ephemeral=True)
        except discord.NotFound:
            await interaction.response.send_message("Nutzer nicht gefunden oder nicht gebannt.", ephemeral=True)
        except Exception as e:
            log.error("Unban failed: %s", e)
            await interaction.response.send_message("Fehler beim Entbannen.", ephemeral=True)

    @app_commands.command(name="kick", description="Kickt einen Nutzer")
    @app_commands.checks.has_permissions(kick_members=True)
    async def kick(self, interaction: discord.Interaction, member: discord.Member, grund: str = "Kein Grund"):
        if member.top_role >= interaction.user.top_role:
            return await interaction.response.send_message("Rolle zu hoch.", ephemeral=True)
        await member.kick(reason=grund)
        await self.send_mod_log("Gekickt", member, interaction.user, grund)
        await interaction.response.send_message(f"Gekickt: {member.mention}", ephemeral=True)

    @app_commands.command(name="mute", description="Sperrt einen Nutzer (Timeout)")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def mute(self, interaction: discord.Interaction, member: discord.Member, minuten: int, grund: str = "Kein Grund"):
        await member.timeout(timedelta(minutes=minuten), reason=grund)
        await self.send_mod_log("Timeout", member, interaction.user, grund, f"Dauer: {minuten} Min.")
        await interaction.response.send_message(f"{member.mention} wurde für {minuten} Minuten stummgeschaltet.", ephemeral=True)

    @app_commands.command(name="unmute", description="Hebt Timeout auf")
    @app_commands.checks.has_permissions(moderate_members=True)
    async def unmute(self, interaction: discord.Interaction, member: discord.Member):
        await member.timeout(None)
        await self.send_mod_log("Timeout aufgehoben", member, interaction.user)
        await interaction.response.send_message(f"Timeout für {member.mention} aufgehoben.", ephemeral=True)

    @app_commands.command(name="clearchat", description="Löscht den gesamten Chatverlauf")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def clearchat(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        deleted = await interaction.channel.purge(limit=1000)
        await self.send_mod_log("Chat bereinigt", interaction.channel.mention, interaction.user, extra=f"{len(deleted)} Nachrichten gelöscht.")
        await interaction.followup.send(f"Kanal bereinigt. ({len(deleted)} Nachrichten gelöscht)", ephemeral=True)

    @app_commands.command(name="nuke", description="Löscht den Kanal und erstellt ihn neu")
    @app_commands.checks.has_permissions(administrator=True)
    async def nuke(self, interaction: discord.Interaction):
        channel = interaction.channel
        pos = channel.position
        await interaction.response.send_message("Kanal wird zurückgesetzt...", ephemeral=True)
        await asyncio.sleep(1)
        new_channel = await channel.clone(reason="Nuke")
        await new_channel.edit(position=pos)
        await channel.delete()
        e = discord.Embed(title="Kanal zurückgesetzt", description="Dieser Kanal wurde vollständig bereinigt.", color=0x2b2d31)
        await new_channel.send(embed=e, delete_after=10)

    @app_commands.command(name="warn", description="Verwarnt einen Nutzer")
    @app_commands.checks.has_permissions(manage_messages=True)
    async def warn(self, interaction: discord.Interaction, member: discord.Member, grund: str):
        sec = self.bot.get_cog("Security")
        if sec:
            await sec.add_warn_intern(member, grund, interaction.user.name)
            data = sec.load_data("warns.json")
            count = len(data.get(str(member.id), []))
            await self.send_mod_log("Verwarnung", member, interaction.user, grund, f"Warnungen: {count}")
            await interaction.response.send_message(f"{member.mention} verwarnt. (Warnungen: {count})", ephemeral=True)

    @app_commands.command(name="warns", description="Zeigt Warnungen")
    async def warns(self, interaction: discord.Interaction, member: discord.Member):
        sec = self.bot.get_cog("Security")
        if not sec:
            return
        data = sec.load_data("warns.json")
        m_id = str(member.id)
        if m_id not in data or not data[m_id]:
            return await interaction.response.send_message("Keine Warnungen.", ephemeral=True)
        e = discord.Embed(title=f"Warnungen: {member.name}", color=0x2b2d31)
        for i, w in enumerate(data[m_id], 1):
            e.add_field(name=f"Warnung {i}", value=f"Grund: {w['grund']}\nVon: {w['admin']}", inline=False)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="clearallwarns", description="Löscht alle Warnungen eines Nutzers")
    @app_commands.checks.has_permissions(administrator=True)
    async def clearallwarns(self, interaction: discord.Interaction, member: discord.Member):
        sec = self.bot.get_cog("Security")
        if sec:
            data = sec.load_data("warns.json")
            if str(member.id) in data:
                del data[str(member.id)]
                sec.save_data("warns.json", data)
                await self.send_mod_log("Warnungen gelöscht", member, interaction.user)
                await interaction.response.send_message(f"Alle Warnungen für {member.mention} entfernt.", ephemeral=True)

    @app_commands.command(name="clearallbans", description="Entbannt alle Nutzer")
    @app_commands.checks.has_permissions(administrator=True)
    async def clearallbans(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        count = 0
        async for entry in interaction.guild.bans():
            await interaction.guild.unban(entry.user)
            count += 1
        await self.send_mod_log("Alle Bans aufgehoben", f"{count} Nutzer", interaction.user)
        await interaction.followup.send(f"{count} Nutzer entbannt.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Moderation(bot))
