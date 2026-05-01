"""
Discord Bot – Verify, Ticket, Boost, Moderation & Utility
Alle Commands als Slash Commands (/command)
"""

import os
import certifi
os.environ["SSL_CERT_FILE"]      = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

import asyncio
import json
import logging
import re
import secrets
import tempfile
import time
from collections import defaultdict
from datetime import datetime

import aiohttp
from aiohttp import web
import discord
from discord.ext import commands
from discord import app_commands

from config import (
    TOKEN, VERIFIED_ROLLE_ID, ADMIN_ROLLE_ID, VERIFY_KANAL_ID,
    TICKET_KANAL_ID, TICKET_SUPPORT_KATEGORIE_ID, TICKET_KAUF_KATEGORIE_ID,
    LOG_KANAL_ID, MOD_LOG_KANAL_ID, CONFIG_DATEI, TICKET_LOG_KATEGORIE_ID,
    CLIENT_ID, CLIENT_SECRET, REDIRECT_URI, WEB_PORT, TOKENS_DATEI,
    UNVERIFIED_ROLLE_ID
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("bot")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


@bot.event
async def on_member_join(member):
    unverified_role = member.guild.get_role(UNVERIFIED_ROLLE_ID)
    if unverified_role:
        try:
            await member.add_roles(unverified_role)
            log.info("Unverified role assigned to %s", member.name)
        except Exception as e:
            log.error("Could not assign unverified role: %s", e)


# ============================================================
#  HILFSFUNKTIONEN
# ============================================================

def json_laden(pfad: str, standard=None):
    if standard is None:
        standard = {}
    if not os.path.exists(pfad):
        return standard
    with open(pfad, "r", encoding="utf-8") as f:
        return json.load(f)


def json_speichern(pfad: str, daten):
    os.makedirs(os.path.dirname(pfad), exist_ok=True)
    with open(pfad, "w", encoding="utf-8") as f:
        json.dump(daten, f, indent=2, ensure_ascii=False)


# ============================================================
#  VERIFY SYSTEM
# ============================================================

_STATES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pending_states.json")
_STATE_TTL   = 2_592_000    # State läuft nach 30 Tagen ab
_STATE_RE    = re.compile(r'^[A-Za-z0-9_\-]{20,60}$')
_CODE_RE     = re.compile(r'^[A-Za-z0-9_\-\.~]{10,150}$')

# Security-Header für alle HTTP-Responses
_SEC_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options":        "DENY",
    "X-XSS-Protection":       "1; mode=block",
    "Referrer-Policy":        "no-referrer",
    "Cache-Control":          "no-store, no-cache, must-revalidate",
    "Pragma":                 "no-cache",
}

def _load_states() -> dict:
    """Gibt {state: expiry_timestamp} zurück."""
    if not os.path.exists(_STATES_FILE):
        return {}
    try:
        with open(_STATES_FILE, "r") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}

def _save_states(states: dict):
    """Schreibt atomar (temp → rename, kein korruptes JSON bei Absturz)."""
    os.makedirs(os.path.dirname(_STATES_FILE), exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", dir=os.path.dirname(_STATES_FILE), delete=False, suffix=".tmp"
    ) as f:
        json.dump(states, f)
        tmp = f.name
    os.replace(tmp, _STATES_FILE)

def _purge_expired(states: dict) -> dict:
    now = time.time()
    return {s: exp for s, exp in states.items() if exp > now}

def _add_state(state: str):
    states = _purge_expired(_load_states())
    states[state] = time.time() + _STATE_TTL
    _save_states(states)

def _check_state(state: str) -> bool:
    """Prüft ob der State gültig ist – löscht ihn NICHT (mehrere Nutzer, ein State)."""
    states = _purge_expired(_load_states())
    valid = state in states
    _save_states(states)   # Expired States wegschreiben
    return valid


class VerifyView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        state = secrets.token_urlsafe(32)   # 32 Bytes = kryptografisch sicher
        _add_state(state)
        auth_url = (
            f"https://discord.com/api/oauth2/authorize"
            f"?client_id={CLIENT_ID}"
            f"&redirect_uri={aiohttp.helpers.quote(REDIRECT_URI)}"
            f"&response_type=code"
            f"&scope=identify"              # Minimal-Scope: nur identify
            f"&state={state}"
            f"&prompt=none"                 # Kein erneuter Consent wenn schon autorisiert
        )
        self.add_item(discord.ui.Button(label="Verifizieren", url=auth_url))


@bot.tree.command(name="verify-setup", description="Sendet die Verify-Nachricht in den konfigurierten Kanal")
@app_commands.checks.has_permissions(administrator=True)
async def setup_verify(interaction: discord.Interaction):
    kanal = bot.get_channel(VERIFY_KANAL_ID)
    if not kanal:
        await interaction.response.send_message("Verify-Kanal nicht gefunden. VERIFY_KANAL_ID prüfen.", ephemeral=True)
        return

    e = discord.Embed(
        title="Verifizierung",
        description=(
            "Klicke auf den Button unten, um dich zu verifizieren und Zugriff auf den Server zu erhalten.\n\n"
            "Du wirst auf unsere Verifizierungsseite weitergeleitet — der Vorgang dauert nur wenige Sekunden."
        ),
        color=0x2b2d31,
    )
    e.set_footer(text="Einmalige Bestätigung erforderlich · Professional Marketplace")
    await kanal.send(embed=e, view=VerifyView())

    host = REDIRECT_URI.rsplit("/callback", 1)[0]
    await interaction.response.send_message(
        f"Verify-Nachricht wurde in {kanal.mention} gesendet.\n"
        f"Verify-Website: `{host}/`",
        ephemeral=True
    )


# ============================================================
#  TICKET SYSTEM
# ============================================================

TICKET_TYPEN = {
    "support": {
        "label": "Support",
        "beschreibung": "Allgemeine Anfragen und Hilfe",
        "emoji": None,
        "prefix": "support",
        "titel": "Support",
        "farbe": 0x2b2d31
    },
    "kaufen": {
        "label": "Kaufanfrage",
        "beschreibung": "Interesse an Produkten",
        "emoji": None,
        "prefix": "kauf",
        "titel": "Kaufanfrage",
        "farbe": 0x2b2d31
    },
}

class TicketSchliessen(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    def _is_admin(self, interaction: discord.Interaction) -> bool:
        admin_rolle = interaction.guild.get_role(ADMIN_ROLLE_ID)
        return (admin_rolle in interaction.user.roles) or interaction.user.guild_permissions.administrator

    @discord.ui.button(label="Ticket schließen", style=discord.ButtonStyle.secondary, custom_id="ticket_close_button")
    async def ticket_close(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_admin(interaction):
            await interaction.response.send_message("Nur Teammitglieder können Tickets schließen.", ephemeral=True)
            return
        guild = interaction.guild
        overwrites = interaction.channel.overwrites
        # Alle Non-Admin Overwrites entfernen, sodass nur Admins sehen können
        new_overwrites = {
            target: overwrite
            for target, overwrite in overwrites.items()
            if isinstance(target, discord.Role) and (target.permissions.administrator or target.id == ADMIN_ROLLE_ID)
        }
        new_overwrites[guild.default_role] = discord.PermissionOverwrite(view_channel=False)
        admin_rolle = guild.get_role(ADMIN_ROLLE_ID)
        if admin_rolle:
            new_overwrites[admin_rolle] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        new_overwrites[guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)

        await interaction.channel.edit(overwrites=new_overwrites)
        e = discord.Embed(
            title="Ticket geschlossen",
            description="Dieses Ticket ist geschlossen und nur noch für das Team sichtbar.",
            color=0x2b2d31,
        )
        e.set_footer(text="Professional Marketplace")
        await interaction.response.send_message(embed=e)

    @discord.ui.button(label="Ticket löschen", style=discord.ButtonStyle.danger, custom_id="ticket_delete_button")
    async def ticket_delete(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self._is_admin(interaction):
            await interaction.response.send_message("Nur Teammitglieder können Tickets löschen.", ephemeral=True)
            return
        await interaction.response.send_message("Ticket wird gelöscht...")
        await asyncio.sleep(2)
        try:
            await interaction.channel.delete()
        except Exception:
            pass

class TicketModal(discord.ui.Modal):
    def __init__(self, typ: str, ticket_cfg: dict):
        super().__init__(title=ticket_cfg['label'], timeout=None)
        self.typ = typ
        self.config = ticket_cfg
        self.thema = discord.ui.TextInput(
            label="Dein Anliegen",
            placeholder="Beschreibe kurz, was du brauchst...",
            style=discord.TextStyle.paragraph,
            min_length=5, required=True
        )
        self.add_item(self.thema)

    async def on_submit(self, interaction: discord.Interaction):
        await ticket_erstellen_intern(interaction, self.typ, self.thema.value)

class TicketSelect(discord.ui.Select):
    def __init__(self):
        optionen = [
            discord.SelectOption(label=cfg["label"], description=cfg["beschreibung"], value=key, emoji=cfg["emoji"])
            for key, cfg in TICKET_TYPEN.items()
        ]
        super().__init__(placeholder="Kategorie wählen...", options=optionen, custom_id="ticket_select")

    async def callback(self, interaction: discord.Interaction):
        v_role = interaction.guild.get_role(VERIFIED_ROLLE_ID)
        if v_role not in interaction.user.roles and not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("Du musst dich erst verifizieren, um ein Ticket zu öffnen.", ephemeral=True)
            return
        typ = self.values[0]
        await interaction.response.send_modal(TicketModal(typ, TICKET_TYPEN[typ]))

class TicketErstellen(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketSelect())

async def ticket_erstellen_intern(interaction: discord.Interaction, typ: str, thema: str):
    await interaction.response.defer(ephemeral=True)
    ticket_cfg = TICKET_TYPEN[typ]
    guild, user = interaction.guild, interaction.user
    clean_name = "".join(c for c in user.name.lower() if c.isalnum() or c == "-")
    base_name = f"{ticket_cfg['prefix']}-{clean_name}"

    # Find next available number suffix
    existing = {ch.name for ch in guild.text_channels}
    kanal_name = base_name
    counter = 2
    while kanal_name in existing:
        kanal_name = f"{base_name}-{counter}"
        counter += 1

    kat_id = TICKET_SUPPORT_KATEGORIE_ID if typ == "support" else TICKET_KAUF_KATEGORIE_ID
    kategorie = guild.get_channel(kat_id)

    admin_rolle = guild.get_role(ADMIN_ROLLE_ID)
    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        user:               discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True, read_message_history=True),
        guild.me:           discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, read_message_history=True)
    }
    if admin_rolle:
        overwrites[admin_rolle] = discord.PermissionOverwrite(read_messages=True, send_messages=True)

    ticket_kanal = await guild.create_text_channel(name=kanal_name, category=kategorie, overwrites=overwrites)

    e = discord.Embed(title=ticket_cfg["titel"], color=ticket_cfg["farbe"], timestamp=datetime.now())
    e.add_field(name="Nutzer", value=user.mention, inline=True)
    e.add_field(name="Kategorie", value=ticket_cfg['label'], inline=True)
    e.add_field(name="Anliegen", value=f"```\n{thema}\n```", inline=False)
    e.set_footer(text="Professional Marketplace")

    await ticket_kanal.send(content=f"{user.mention} | {admin_rolle.mention if admin_rolle else ''}", embed=e, view=TicketSchliessen())
    await interaction.followup.send(f"Ticket erstellt: {ticket_kanal.mention}", ephemeral=True)

@bot.tree.command(name="setup_tickets", description="Sendet die Ticket-Nachricht")
@app_commands.checks.has_permissions(administrator=True)
async def setup_tickets(interaction: discord.Interaction):
    kanal = bot.get_channel(TICKET_KANAL_ID)
    if not kanal:
        return
    e = discord.Embed(title="Support", description="Wähle eine Kategorie aus, um ein Ticket zu öffnen.", color=0x2b2d31)
    e.set_footer(text="Professional Marketplace")
    await kanal.send(embed=e, view=TicketErstellen())
    await interaction.response.send_message("Ticket-System wurde eingerichtet.", ephemeral=True)


# ============================================================
#  BOOST DETECTION
# ============================================================

@bot.event
async def on_member_update(before: discord.Member, after: discord.Member):
    if before.premium_since is None and after.premium_since is not None:
        await handle_neuer_boost(after)


async def handle_neuer_boost(member: discord.Member):
    try:
        await member.send(
            f"Hey **{member.display_name}**, danke fürs Boosten!\n\n"
            "Welche Social-Media-Plattform nutzt du? (z.B. Instagram, TikTok, YouTube...)"
        )
    except discord.Forbidden:
        log.warning("Could not send DM to booster %s", member.name)
        return

    def check(m):
        return m.author == member and isinstance(m.channel, discord.DMChannel)

    try:
        antwort = await bot.wait_for("message", check=check, timeout=300)
        plattform = antwort.content.strip()
    except asyncio.TimeoutError:
        await member.send("Zeit abgelaufen – kein Problem, meld dich einfach.")
        return

    from config import BOOST_DATEI
    daten = json_laden(BOOST_DATEI)
    daten[str(member.id)] = {"name": str(member), "plattform": plattform, "datum": datetime.now().isoformat()}
    json_speichern(BOOST_DATEI, daten)
    await member.send(f"Danke! Wir haben **{plattform}** notiert.")

    if LOG_KANAL_ID:
        log_kanal = bot.get_channel(LOG_KANAL_ID)
        if log_kanal:
            e = discord.Embed(title="🚀 Neuer Boost", color=0x2b2d31, timestamp=datetime.now())
            e.set_thumbnail(url=member.display_avatar.url)
            e.add_field(name="Nutzer", value=str(member), inline=True)
            e.add_field(name="Plattform", value=plattform, inline=True)
            e.set_footer(text="Professional Marketplace")
            await log_kanal.send(embed=e)


# ============================================================
#  BOT-EVENTS
# ============================================================

@bot.event
async def on_ready():
    synced = await bot.tree.sync()
    log.info("Bot ready: %s (ID: %s)", bot.user, bot.user.id)
    log.info("Guilds: %d | Commands synced: %d", len(bot.guilds), len(synced))


@bot.tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, app_commands.MissingPermissions):
        msg = "Keine Berechtigung für diesen Command."
    elif isinstance(error, app_commands.TransformerError):
        msg = "Ungültiger Nutzer. Bitte @mention oder ID verwenden."
    elif isinstance(error, app_commands.CommandNotFound):
        return
    else:
        log.error("Slash command error: %s", error)
        msg = "Ein Fehler ist aufgetreten."

    try:
        if interaction.response.is_done():
            await interaction.followup.send(msg, ephemeral=True)
        else:
            await interaction.response.send_message(msg, ephemeral=True)
    except Exception:
        pass


# ============================================================
#  COGS LADEN & BOT STARTEN
# ============================================================

def tokens_laden():
    if not os.path.exists(TOKENS_DATEI):
        return {}
    with open(TOKENS_DATEI, "r") as f:
        return json.load(f)

def tokens_speichern(data):
    with open(TOKENS_DATEI, "w") as f:
        json.dump(data, f, indent=4)


# ── Rate-Limiter für OAuth2-Callback ────────────────────────

# ── Rate-Limiter ─────────────────────────────────────────────
_cb_attempts:  dict[str, list[float]] = defaultdict(list)
_cb_blocked:   dict[str, float]       = {}   # IP → block-until timestamp
_CB_WINDOW     = 60    # Sekunden
_CB_MAX        = 3     # Max. Versuche pro Fenster
_CB_BLOCK_TIME = 300   # 5 Minuten Block nach Überschreitung

def _rate_limit_exceeded(ip: str) -> bool:
    now = time.time()
    # Permanenter Block noch aktiv?
    if _cb_blocked.get(ip, 0) > now:
        return True
    # Fenster bereinigen
    attempts = [t for t in _cb_attempts[ip] if now - t < _CB_WINDOW]
    _cb_attempts[ip] = attempts
    if len(attempts) >= _CB_MAX:
        _cb_blocked[ip] = now + _CB_BLOCK_TIME
        _cb_attempts[ip] = []
        log.warning("IP %s blocked for %ds after repeated attempts", ip, _CB_BLOCK_TIME)
        return True
    _cb_attempts[ip].append(now)
    return False


# ── Webserver für OAuth2 ─────────────────────────────────────

_STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "verify.html")

def _page(status: str, msg: str = "", user: str = "", avatar: str = "") -> None:
    import urllib.parse
    qs = f"?status={status}"
    if msg:    qs += f"&msg={urllib.parse.quote(msg)}"
    if user:   qs += f"&user={urllib.parse.quote(user)}"
    if avatar: qs += f"&avatar={urllib.parse.quote(avatar)}"
    raise web.HTTPFound(location=f"/{qs}", headers=_SEC_HEADERS)

async def handle_index(request):
    with open(_STATIC, "r", encoding="utf-8") as f:
        content = f.read()
    return web.Response(text=content, content_type="text/html", headers=_SEC_HEADERS)

async def handle_callback(request):
    client_ip = request.headers.get("X-Forwarded-For", request.remote).split(",")[0].strip()

    # 1. Rate-Limit
    if _rate_limit_exceeded(client_ip):
        _page("limit")

    # 2. Input-Validierung (verhindert extrem lange / malformte Inputs)
    state = request.query.get("state", "")
    code  = request.query.get("code",  "")
    if not _STATE_RE.match(state):
        log.warning("Malformed state from %s", client_ip)
        _page("error")
    if not _CODE_RE.match(code):
        log.warning("Malformed code from %s", client_ip)
        _page("error")

    # 3. VPN/Proxy-Check VOR State-Verbrauch (State bleibt gültig bei VPN-Block)
    try:
        async with aiohttp.ClientSession() as vpn_session:
            async with vpn_session.get(
                f"https://proxycheck.io/v2/{client_ip}?vpn=1",
                timeout=aiohttp.ClientTimeout(total=5),
            ) as vpn_resp:
                vpn_data = await vpn_resp.json()
                if vpn_data.get(client_ip, {}).get("proxy") == "yes":
                    log.info("VPN/Proxy blocked: %s", client_ip)
                    _page("vpn")
    except Exception as e:
        log.warning("VPN check failed: %s – proceeding", e)

    # 4. State validieren (mehrere Nutzer nutzen denselben State – nicht löschen)
    if not _check_state(state):
        log.warning("Invalid/expired OAuth2 state from %s", client_ip)
        _page("error")

    # 5. OAuth2 Code-Exchange
    try:
        async with asyncio.timeout(20):
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "https://discord.com/api/oauth2/token",
                    data={
                        "client_id":     CLIENT_ID,
                        "client_secret": CLIENT_SECRET,
                        "grant_type":    "authorization_code",
                        "code":          code,
                        "redirect_uri":  REDIRECT_URI,
                    },
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                ) as resp:
                    if resp.status != 200:
                        log.error("Token exchange failed: HTTP %s", resp.status)
                        _page("error")
                    token_data = await resp.json()

                # 6. User-Info abrufen
                async with session.get(
                    "https://discord.com/api/users/@me",
                    headers={"Authorization": f"Bearer {token_data['access_token']}"},
                ) as user_resp:
                    if user_resp.status != 200:
                        log.error("User fetch failed: HTTP %s", user_resp.status)
                        _page("error")
                    user_info = await user_resp.json()

    except asyncio.TimeoutError:
        log.error("OAuth2 timeout for %s", client_ip)
        _page("error")

    # 7. User-ID validieren
    user_id_raw = user_info.get("id", "")
    if not user_id_raw.isdigit():
        log.error("Invalid user_id from Discord API: %r", user_id_raw)
        _page("error")
    user_id  = int(user_id_raw)
    username = user_info.get("global_name") or user_info.get("username", "")
    avatar_hash = user_info.get("avatar", "")
    avatar_url  = (
        f"https://cdn.discordapp.com/avatars/{user_id_raw}/{avatar_hash}.png?size=128"
        if avatar_hash else
        f"https://cdn.discordapp.com/embed/avatars/{int(user_id_raw) % 5}.png"
    )

    # 8. Token sichern
    tokens = tokens_laden()
    tokens[str(user_id)] = {
        "refresh_token": token_data.get("refresh_token", ""),
        "username":      username,
        "verified_at":   datetime.now().isoformat(),
    }
    tokens_speichern(tokens)

    # 9. Rolle vergeben
    try:
        if bot.guilds:
            guild  = bot.guilds[0]
            member = await guild.fetch_member(user_id)
            v_role = guild.get_role(VERIFIED_ROLLE_ID)
            u_role = guild.get_role(UNVERIFIED_ROLLE_ID)

            if member and v_role:
                if v_role in member.roles:
                    log.info("Already verified: %s (%s)", username, user_id)
                    _page("ok", user=username, avatar=avatar_url)
                await member.add_roles(v_role, reason="OAuth2 Verifizierung")
                if u_role and u_role in member.roles:
                    await member.remove_roles(u_role, reason="OAuth2 Verifizierung")
                log.info("Verified: %s (%s) from %s", username, user_id, client_ip)
    except discord.NotFound:
        log.warning("Member %s not found in guild", user_id)
        _page("error")
    except discord.Forbidden:
        log.error("Missing permissions to assign roles for %s", user_id)
        _page("error")
    except Exception as e:
        log.error("Role assignment failed for %s: %s", user_id, e)
        _page("error")

    _page("ok", user=username, avatar=avatar_url)


@bot.tree.command(name="setup", description="Automatisches Setup des Servers")
@app_commands.describe(typ="Was soll eingerichtet werden?")
@app_commands.choices(typ=[
    app_commands.Choice(name="Rollen erstellen", value="roles"),
    app_commands.Choice(name="Rollen löschen", value="delete_roles")
])
async def setup(interaction: discord.Interaction, typ: str):
    if not interaction.user.guild_permissions.administrator:
        await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
        return

    if typ == "roles":
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild

        admin_perms  = discord.Permissions(administrator=True)
        support_perms = discord.Permissions(manage_messages=True, read_message_history=True, mute_members=True, move_members=True, manage_threads=True)

        roles_to_create = [
            ("Admin",    discord.Color.red(),     admin_perms),
            ("Support",  discord.Color.blue(),    support_perms),
            ("Verified", discord.Color.green(),   discord.Permissions.none()),
            ("Kunde",    discord.Color.gold(),    discord.Permissions.none()),
            ("Booster",  discord.Color.fuchsia(), discord.Permissions.none())
        ]

        new_ids = {}
        for name, color, perms in roles_to_create:
            role = discord.utils.get(guild.roles, name=name)
            if not role:
                role = await guild.create_role(name=name, color=color, permissions=perms, reason="Setup")
            else:
                await role.edit(permissions=perms)
            new_ids[name] = role.id

        ids_path = os.path.join(os.path.dirname(__file__), "data", "ids.json")
        os.makedirs(os.path.dirname(ids_path), exist_ok=True)
        try:
            with open(ids_path, "w") as f:
                json.dump(new_ids, f, indent=2)
            await interaction.followup.send(
                "Rollen eingerichtet. Starte den Bot neu, damit die IDs geladen werden.",
                ephemeral=True,
            )
        except Exception as e:
            await interaction.followup.send(f"Fehler beim Speichern der IDs: {e}", ephemeral=True)

    elif typ == "delete_roles":
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        names = ["Admin", "Support", "Verified", "Kunde", "Booster"]
        count = 0
        for name in names:
            role = discord.utils.get(guild.roles, name=name)
            if role:
                await role.delete(reason="Setup Cleanup")
                count += 1

        ids_path = os.path.join(os.path.dirname(__file__), "data", "ids.json")
        if os.path.exists(ids_path):
            os.remove(ids_path)

        await interaction.followup.send(f"{count} Rollen gelöscht.", ephemeral=True)


async def start_webserver():
    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/callback", handle_callback)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", WEB_PORT)
    await site.start()
    log.info("Webserver running on port %d", WEB_PORT)


# ── Views ───────────────────────────────────────────────────

async def main():
    asyncio.create_task(start_webserver())

    async with bot:
        bot.add_view(TicketErstellen())
        bot.add_view(TicketSchliessen())

        from cogs.socials import SocialView
        from cogs.giveaway import GiveawayView
        from cogs.economy import BalanceTopupView
        from cogs.packages import KaufTicketView
        bot.add_view(SocialView())
        bot.add_view(GiveawayView())
        bot.add_view(BalanceTopupView())
        bot.add_view(KaufTicketView())

        await bot.load_extension("cogs.moderation")
        await bot.load_extension("cogs.utility")
        await bot.load_extension("cogs.socials")
        await bot.load_extension("cogs.security")
        await bot.load_extension("cogs.features")
        await bot.load_extension("cogs.marketing")
        await bot.load_extension("cogs.giveaway")
        await bot.load_extension("cogs.pricelist")
        await bot.load_extension("cogs.packages")
        await bot.load_extension("cogs.placeorder")
        await bot.load_extension("cogs.economy")
        await bot.start(TOKEN)


if __name__ == "__main__":
    if not TOKEN:
        log.critical("Kein Bot-Token gefunden. DISCORD_TOKEN in .env setzen.")
    else:
        asyncio.run(main())
