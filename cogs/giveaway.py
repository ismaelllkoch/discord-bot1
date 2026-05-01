import json
import logging
import os
import random
import re
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands, tasks

from config import ADMIN_ROLLE_ID
from utils.style import embed, C_DEFAULT, C_SUCCESS

log = logging.getLogger("giveaway")

GIVEAWAY_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "giveaways.json")


def parse_duration(s: str) -> timedelta | None:
    total = timedelta()
    for val, unit in re.findall(r'(\d+)([dhm])', s.lower()):
        v = int(val)
        if unit == 'd': total += timedelta(days=v)
        elif unit == 'h': total += timedelta(hours=v)
        elif unit == 'm': total += timedelta(minutes=v)
    return total if total.total_seconds() > 0 else None


class GiveawayView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Teilnehmen", style=discord.ButtonStyle.secondary, custom_id="giveaway_enter", emoji="🎉")
    async def enter(self, interaction: discord.Interaction, button: discord.ui.Button):
        cog = interaction.client.get_cog("Giveaway")
        if cog:
            await cog.toggle_participation(interaction)


class Giveaway(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.check_giveaways.start()

    def load(self) -> dict:
        if not os.path.exists(GIVEAWAY_FILE):
            return {}
        with open(GIVEAWAY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    def save(self, data: dict):
        os.makedirs(os.path.dirname(GIVEAWAY_FILE), exist_ok=True)
        with open(GIVEAWAY_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def _build_embed(self, gw: dict, ends_at: datetime, ended: bool = False) -> discord.Embed:
        count = len(gw["participants"])
        e = embed(
            "🎉 Giveaway" if not ended else "Giveaway beendet",
            timestamp=True,
        )
        e.add_field(name="Preis", value=f"**{gw['prize']}**", inline=True)
        e.add_field(name="Gewinner", value=str(gw["winner_count"]), inline=True)
        e.add_field(name="Teilnehmer", value=str(count), inline=True)
        if not ended:
            e.add_field(name="Endet", value=f"<t:{int(ends_at.timestamp())}:R>", inline=False)
        e.set_footer(text=f"Veranstaltet von {gw['host_name']} · Professional Marketplace")
        return e

    async def toggle_participation(self, interaction: discord.Interaction):
        data = self.load()
        msg_id = str(interaction.message.id)

        if msg_id not in data or data[msg_id].get("ended"):
            await interaction.response.send_message("Dieses Giveaway ist bereits beendet.", ephemeral=True)
            return

        gw = data[msg_id]
        user_id = str(interaction.user.id)

        if user_id in gw["participants"]:
            gw["participants"].remove(user_id)
            self.save(data)
            await interaction.response.send_message("Du hast das Giveaway verlassen.", ephemeral=True)
        else:
            gw["participants"].append(user_id)
            self.save(data)
            count = len(gw["participants"])
            await interaction.response.send_message(
                f"Du nimmst teil. Aktuell {count} Teilnehmer.", ephemeral=True
            )

        try:
            e = self._build_embed(gw, datetime.fromisoformat(gw["ends_at"]))
            await interaction.message.edit(embed=e)
        except Exception:
            pass

    async def draw_winners(self, msg_id: str, data: dict = None):
        if data is None:
            data = self.load()
        if msg_id not in data:
            return
        gw = data[msg_id]
        if gw.get("ended"):
            return

        gw["ended"] = True
        channel = self.bot.get_channel(gw["channel_id"])

        participants = gw["participants"]
        winner_count = gw["winner_count"]
        ends_at = datetime.fromisoformat(gw["ends_at"])

        if not participants:
            gw["winners"] = []
            self.save(data)
            if channel:
                try:
                    msg = await channel.fetch_message(int(msg_id))
                    e = self._build_embed(gw, ends_at, ended=True)
                    e.add_field(name="Ergebnis", value="Keine Teilnehmer.", inline=False)
                    await msg.edit(embed=e, view=None)
                except Exception:
                    pass
            return

        winners = random.sample(participants, min(winner_count, len(participants)))
        gw["winners"] = winners
        self.save(data)

        winner_mentions = ", ".join(f"<@{w}>" for w in winners)

        if channel:
            try:
                msg = await channel.fetch_message(int(msg_id))
                e = self._build_embed(gw, ends_at, ended=True)
                e.add_field(name="Gewinner", value=winner_mentions, inline=False)
                await msg.edit(embed=e, view=None)
            except Exception as ex:
                log.error("Could not update giveaway message: %s", ex)

            announce = embed(
                "Gewinner gezogen",
                description=(
                    f"{winner_mentions} "
                    f"{'hat' if len(winners) == 1 else 'haben'} **{gw['prize']}** gewonnen!"
                ),
                color=C_SUCCESS,
            )
            await channel.send(embed=announce)

    @tasks.loop(seconds=30)
    async def check_giveaways(self):
        data = self.load()
        now = datetime.now()
        for msg_id, gw in list(data.items()):
            if gw.get("ended"):
                continue
            if datetime.fromisoformat(gw["ends_at"]) <= now:
                await self.draw_winners(msg_id, data)

    @check_giveaways.before_loop
    async def before_check(self):
        await self.bot.wait_until_ready()

    giveaway_group = app_commands.Group(name="giveaway", description="Giveaway System")

    @giveaway_group.command(name="start", description="Startet ein Giveaway")
    @app_commands.describe(
        kanal="Kanal für das Giveaway",
        preis="Was wird verlost?",
        dauer="Dauer z.B. 1d, 12h, 30m oder kombiniert: 1d12h",
        gewinner="Anzahl der Gewinner (Standard: 1)",
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def start(
        self,
        interaction: discord.Interaction,
        kanal: discord.TextChannel,
        preis: str,
        dauer: str,
        gewinner: int = 1,
    ):
        delta = parse_duration(dauer)
        if not delta:
            return await interaction.response.send_message(
                "Ungültige Dauer. Beispiele: `1d`, `12h`, `30m`, `1d12h30m`.", ephemeral=True
            )

        ends_at = datetime.now() + delta
        gw = {
            "prize": preis,
            "host_id": interaction.user.id,
            "host_name": interaction.user.display_name,
            "winner_count": gewinner,
            "ends_at": ends_at.isoformat(),
            "channel_id": kanal.id,
            "guild_id": interaction.guild.id,
            "participants": [],
            "ended": False,
            "winners": [],
        }

        e = self._build_embed(gw, ends_at)
        msg = await kanal.send(embed=e, view=GiveawayView())

        gw["message_id"] = msg.id
        data = self.load()
        data[str(msg.id)] = gw
        self.save(data)

        await interaction.response.send_message(f"Giveaway gestartet in {kanal.mention}.", ephemeral=True)

    @giveaway_group.command(name="end", description="Beendet ein Giveaway vorzeitig und lost aus")
    @app_commands.describe(nachrichten_id="ID der Giveaway-Nachricht")
    @app_commands.checks.has_permissions(administrator=True)
    async def end(self, interaction: discord.Interaction, nachrichten_id: str):
        data = self.load()
        if nachrichten_id not in data:
            return await interaction.response.send_message("Giveaway nicht gefunden.", ephemeral=True)
        if data[nachrichten_id].get("ended"):
            return await interaction.response.send_message("Dieses Giveaway ist bereits beendet.", ephemeral=True)
        await self.draw_winners(nachrichten_id)
        await interaction.response.send_message("Giveaway beendet und Gewinner gezogen.", ephemeral=True)

    @giveaway_group.command(name="reroll", description="Zieht einen neuen Gewinner")
    @app_commands.describe(nachrichten_id="ID der Giveaway-Nachricht")
    @app_commands.checks.has_permissions(administrator=True)
    async def reroll(self, interaction: discord.Interaction, nachrichten_id: str):
        data = self.load()
        if nachrichten_id not in data:
            return await interaction.response.send_message("Giveaway nicht gefunden.", ephemeral=True)

        gw = data[nachrichten_id]
        bereits_gewonnen = set(gw.get("winners", []))
        verbleibend = [p for p in gw["participants"] if p not in bereits_gewonnen]

        if not verbleibend:
            return await interaction.response.send_message(
                "Keine weiteren Teilnehmer verfügbar.", ephemeral=True
            )

        new_winner = random.choice(verbleibend)
        e = embed(
            "Neuer Gewinner",
            description=f"<@{new_winner}> hat **{gw['prize']}** gewonnen!",
            color=C_SUCCESS,
        )
        await interaction.response.send_message(embed=e)


async def setup(bot):
    await bot.add_cog(Giveaway(bot))
