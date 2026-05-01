import asyncio
import json
import logging
import os
from datetime import datetime

import aiohttp
import discord
import config
from discord import app_commands
from discord.ext import commands, tasks

from utils.style import embed, C_DEFAULT, C_SUCCESS, C_ERROR, C_WARNING
from cogs.economy import get_balance, update_balance

log = logging.getLogger("placeorder")

ORDERS_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "panel_orders.json")

# (platform, service) → API-Kategorien (günstigster passender Service wird gewählt)
SERVICE_MAP: dict[tuple, list[str]] = {
    ("tiktok",     "views"):        ["Tiktok Views"],
    ("tiktok",     "likes"):        ["Tiktok Likes"],
    ("tiktok",     "followers"):    ["Tiktok Followers"],
    ("tiktok",     "saves"):        ["Tiktok Shares | Saves | Downloads"],
    ("instagram",  "views"):        ["Instagram Views"],
    ("instagram",  "likes"):        ["Instagram Likes"],
    ("instagram",  "followers"):    ["Instagram Followers [Guaranteed]", "Instagram Followers [Not Guaranteed]"],
    ("instagram",  "saves"):        ["Instagram Saves"],
    ("instagram",  "impressions"):  ["Instagram Impressions"],
    ("youtube",    "views"):        ["Youtube Views"],
    ("youtube",    "likes"):        ["Youtube Likes | Dislikes | Shares"],
    ("youtube",    "subscribers"):  ["Youtube Subscribers"],
    ("youtube",    "live"):         ["Youtube Live Stream | Premiere"],
    ("twitter",    "views"):        ["X - Twitter Views | Live | Comments"],
    ("twitter",    "likes"):        ["X - Twitter Likes"],
    ("twitter",    "followers"):    ["X - Twitter Followers"],
    ("twitter",    "retweets"):     ["X - Twitter Retweets"],
}

PLATFORM_URL: dict[str, str] = {
    "tiktok":    "https://www.tiktok.com/@{u}",
    "instagram": "https://www.instagram.com/{u}",
    "youtube":   "https://www.youtube.com/@{u}",
    "twitter":   "https://x.com/{u}",
}

STATUS_DE: dict[str, str] = {
    "Pending":     "Ausstehend",
    "Processing":  "In Bearbeitung",
    "In progress": "Wird ausgeführt",
    "Completed":   "Abgeschlossen",
    "Partial":     "Teilweise abgeschlossen",
    "Canceled":    "Storniert",
    "Paused":      "Pausiert",
}

STATUS_COLOR: dict[str, int] = {
    "Pending":     C_WARNING,
    "Processing":  C_WARNING,
    "In progress": C_WARNING,
    "Completed":   C_SUCCESS,
    "Partial":     C_WARNING,
    "Canceled":    C_ERROR,
    "Paused":      C_WARNING,
}

DONE_STATUSES = {"Completed", "Partial", "Canceled"}

STATUS_COLOR = {
    "Pending":  0x2b2d31,
    "In Progress": 0x3498db,
    "Completed": 0x2ecc71,
    "Canceled":  0xe74c3c,
    "Partial":   0xe67e22,
}

# Konfiguration der speziellen Kanäle
FEED_KANAL_ID  = 1497925481641807912  # Öffentlicher Bestellticker (Marketing)
STATS_KANAL_ID = 1497925650844221450  # Wöchentliche Statistiken (Admin)

# ── Datei-Helfer ───────────────────────────────────────────────

HISTORY_FILE = os.path.join(os.path.dirname(__file__), "..", "data", "panel_history.json")

def load_orders() -> dict:
    os.makedirs(os.path.dirname(ORDERS_FILE), exist_ok=True)
    if not os.path.exists(ORDERS_FILE):
        return {"orders": {}, "counter": 1}
    with open(ORDERS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
        if "orders" not in data: # Migration von altem Format
            data = {"orders": data, "counter": len(data) + 1}
        return data


def save_orders(data: dict):
    os.makedirs(os.path.dirname(ORDERS_FILE), exist_ok=True)
    with open(ORDERS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def archive_order(order_data: dict):
    os.makedirs(os.path.dirname(HISTORY_FILE), exist_ok=True)
    history = []
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            try:
                history = json.load(f)
            except:
                history = []
    
    order_data["archived_at"] = datetime.now().isoformat()
    history.append(order_data)
    # Behalte nur die letzten 1000 für Performance
    if len(history) > 1000:
        history = history[-1000:]
        
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


# ── API ────────────────────────────────────────────────────────

async def api_get(params: dict) -> dict:
    api_url = os.getenv("SOCIALS_API_URL", "https://smmzed.com/api/v2")
    api_key = os.getenv("SOCIALS_API_KEY", "")
    params["key"] = api_key
    async with aiohttp.ClientSession() as s:
        async with s.get(api_url, params=params, timeout=aiohttp.ClientTimeout(total=15)) as r:
            return await r.json(content_type=None)


async def fetch_best_service(plattform: str, service: str, menge: int) -> tuple[str | None, float | None]:
    cats = SERVICE_MAP.get((plattform, service))
    if not cats:
        return None, None
    data = await api_get({"action": "services"})
    if not isinstance(data, list):
        log.error("API returned error or invalid data: %s", data)
        return None, None
        
    by_cat: dict[str, list] = {}
    for svc in data:
        cat = svc.get("category", "")
        if cat != "RETIRED":
            by_cat.setdefault(cat, []).append(svc)
    candidates = []
    for cat in cats:
        candidates.extend(by_cat.get(cat, []))
    valid = [s for s in candidates
             if int(s.get("min", 9999)) <= menge <= int(s.get("max", 0))]
    if not valid:
        valid = candidates
    if not valid:
        return None, None
    best = min(valid, key=lambda s: float(s.get("rate", 999)))
    rate = float(best.get("rate", 0))
    log.info("Best service for %s/%s qty=%d → id=%s rate=%s",
             plattform, service, menge, best["service"], rate)
    return str(best["service"]), rate


async def place_api_order(service_id: str, link: str, menge: int) -> tuple[str | None, str | None]:
    """Gibt (order_id, error_msg) zurück."""
    resp = await api_get({"action": "add", "service": service_id, "link": link, "quantity": menge})
    order_id = str(resp.get("order", ""))
    if order_id:
        log.info("Order placed: api_id=%s service=%s qty=%d", order_id, service_id, menge)
        return order_id, None
    
    error = resp.get("error", str(resp))
    log.warning("Order failed: %s", error)
    return None, error


async def check_order_status(api_order_id: str) -> dict | None:
    resp = await api_get({"action": "status", "order": api_order_id})
    return resp if "status" in resp else None


# ── Cog ────────────────────────────────────────────────────────

class PlaceOrder(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.status_check.start()
        self.weekly_stats.start()

    def cog_unload(self):
        self.status_check.cancel()

    @tasks.loop(hours=24)
    async def weekly_stats(self):
        # Jeden Sonntag um 20:00 Uhr
        now = datetime.now()
        if now.weekday() != 6: # 6 = Sonntag
            return
        
        kanal = self.bot.get_channel(STATS_KANAL_ID)
        if not kanal: return

        if not os.path.exists(HISTORY_FILE): return
        with open(HISTORY_FILE, "r") as f:
            history = json.load(f)

        # Letzte 7 Tage filtern
        last_week = []
        seven_days_ago = now.timestamp() - (7 * 24 * 60 * 60)
        for o in history:
            archived_ts = datetime.fromisoformat(o["archived_at"]).timestamp()
            if archived_ts > seven_days_ago:
                last_week.append(o)

        if not last_week: return

        total_orders = len(last_week)
        total_cost = sum(o.get("cost", 0) for o in last_week)
        plats = [o.get("plattform", "Unbekannt") for o in last_week]
        best_plat = max(set(plats), key=plats.count) if plats else "Keine"

        # Balance abrufen
        bal = "???"
        try:
            resp = await api_get({"action": "balance"})
            bal = f"{resp.get('balance')} {resp.get('currency')}"
        except: pass

        e = embed(
            "Wochenbericht: Performance 📊",
            description=(
                f"Zusammenfassung der letzten 7 Tage:\n\n"
                f"📦 **Bestellungen:** {total_orders}\n"
                f"💰 **Ausgaben (Panel):** {total_cost:.4f} USD\n"
                f"🔥 **Top Plattform:** {best_plat.title()}\n"
                f"💳 **Panel-Restguthaben:** {bal}"
            ),
            color=C_DEFAULT,
            timestamp=True
        )
        await kanal.send(embed=e)

    @tasks.loop(minutes=2)
    async def status_check(self):
        data = load_orders()
        orders = data.get("orders", {})
        if not orders:
            return

        changed = False
        for api_id, order in list(orders.items()):
            if order.get("status") in DONE_STATUSES:
                continue
            try:
                info = await check_order_status(api_id)
                if not info:
                    continue
                new_status = info.get("status", "")
                if new_status and new_status != order["status"]:
                    old_status = order["status"]
                    orders[api_id]["status"] = new_status
                    changed = True
                    log.info("Order %s: %s → %s", api_id, old_status, new_status)

                    # DM an Käufer
                    buyer_id = order.get("buyer_id")
                    if not buyer_id:
                        continue

                    # 1. Käufer laden
                    buyer = self.bot.get_user(buyer_id)
                    if not buyer:
                        try:
                            buyer = await self.bot.fetch_user(buyer_id)
                        except:
                            log.warning("Could not find buyer %s", buyer_id)

                    # 2. Embed erstellen (Clean & Professional)
                    status_de = STATUS_DE.get(new_status, new_status)
                    color     = STATUS_COLOR.get(new_status, C_DEFAULT)
                    did       = order.get('discord_id', f"#{api_id}")
                    plat      = order.get('plattform', 'Unbekannt').title()
                    svc       = order.get('service', 'Service').title()
                    qty       = order.get('menge', 0)
                    profile   = order.get('profil', '—')
                    cost      = order.get('cost', 0.0)

                    bundle_id = order.get("bundle_id")
                    titel = f"BUNDLE-UPDATE: {bundle_id} · {did}" if bundle_id else f"BESTELL-UPDATE: {did}"

                    e = embed(titel, color=color, timestamp=True)
                    e.description = (
                        f"Guten Tag {buyer.mention if buyer else 'Kunde'},\n\n"
                        + (f"Ein Teil deines Bundles **{bundle_id}** " if bundle_id else f"Deine Bestellung **{did}** ")
                        + f"wurde auf **{status_de}** aktualisiert.\n"
                    )
                    
                    refund_msg = ""
                    if new_status == "Canceled":
                        # AUTOMATISCHER REFUND
                        if cost > 0:
                            update_balance(buyer_id, cost)
                            refund_msg = f"\n\n**RÜCKERSTATTUNG ERFOLGT**\nDer Betrag von **{cost:.4f} USD** wurde deinem Konto automatisch gutgeschrieben."

                        storno_kontext = (
                            f"Ein Teil deines Bundles **{bundle_id}** wurde storniert."
                            if bundle_id else "Deine Bestellung wurde storniert."
                        )
                        e.description += (
                            f"\n{storno_kontext}{refund_msg}\n\n"
                            "Wir haben bereits ein Support-Ticket für dich eröffnet, um das Problem zu lösen oder eine Alternative anzubieten."
                        )
                    
                    e.add_field(name="Dienstleistung", value=f"{plat} {svc}", inline=True)
                    e.add_field(name="Menge", value=f"{qty:,}", inline=True)
                    e.add_field(name="Status", value=f"**{status_de}**", inline=True)
                    
                    if info.get("start_count") is not None:
                        e.add_field(name="Start-Stand", value=f"`{info['start_count']}`", inline=True)
                    if info.get("remains") is not None:
                        e.add_field(name="Verbleibend", value=f"`{info['remains']}`", inline=True)
                    
                    e.set_footer(text=f"ID: {api_id} · Professional Marketplace")

                    # 3. Benachrichtigung senden
                    if buyer:
                        try:
                            await buyer.send(embed=e)
                        except discord.Forbidden:
                            log.warning("Could not send DM to %s (DMs closed)", buyer.name)
                        except Exception as e_dm:
                            log.error("DM Error: %s", e_dm)

                    # 4. Marketing Feed (wenn abgeschlossen)
                    if new_status == "Completed":
                        feed_kanal = self.bot.get_channel(FEED_KANAL_ID)
                        if feed_kanal:
                            fe = embed(
                                "ERFOLGREICHE AUSLIEFERUNG",
                                description=f"Die Auslieferung von **{qty:,} {plat} {svc}** wurde erfolgreich abgeschlossen.",
                                color=0x2ecc71
                            )
                            fe.set_footer(text="Professional Marketplace · Qualität & Vertrauen")
                            await feed_kanal.send(embed=fe)

                    # 5. Spezielle Admin-Benachrichtigung & Auto-Ticket bei Abbruch
                    if new_status in ["Canceled", "Refunded", "Partial"]:
                        from config import ORDER_LOG_KANAL_ID, TICKET_SUPPORT_KATEGORIE_ID
                        admin_log = self.bot.get_channel(ORDER_LOG_KANAL_ID)
                        if admin_log:
                            ae = embed(
                                f"STORNORIERUNG: {did}",
                                description=(
                                    f"Die Bestellung von {buyer.mention if buyer else 'Kunde'} wurde abgebrochen.\n"
                                    f"**Status:** {status_de}\n"
                                    f"**Rückerstattet:** {'Ja' if cost > 0 else 'Nein'} ({cost:.4f} USD)\n"
                                    f"**API-ID:** `{api_id}`"
                                ),
                                color=C_ERROR,
                                timestamp=True
                            )
                            await admin_log.send(embed=ae)
                        
                        # Auto-Ticket Erstellung
                        if buyer:
                            # Wir suchen die Guild des Käufers (Bot muss dort sein)
                            guild = buyer.mutual_guilds[0] if buyer.mutual_guilds else None
                            if guild:
                                category = guild.get_channel(TICKET_SUPPORT_KATEGORIE_ID)
                                overwrites = {
                                    guild.default_role: discord.PermissionOverwrite(read_messages=False),
                                    buyer: discord.PermissionOverwrite(read_messages=True, send_messages=True, attach_files=True),
                                    guild.get_role(config.ADMIN_ROLLE_ID): discord.PermissionOverwrite(read_messages=True, send_messages=True)
                                }
                                try:
                                    channel_name = f"auto-{did.replace('#','')}-{buyer.name}"[:100]
                                    channel = await guild.create_text_channel(
                                        name=channel_name,
                                        category=category,
                                        overwrites=overwrites
                                    )
                                    te = embed(
                                        "AUTOMATISCHES SUPPORT-TICKET",
                                        description=(
                                            f"Guten Tag {buyer.mention},\n\n"
                                            f"Ihre Bestellung **{did}** wurde storniert. Dieses Ticket wurde automatisch eröffnet, "
                                            "damit wir Ihnen umgehend eine Alternative oder weitere Unterstützung anbieten können.\n\n"
                                            f"**Bestelldetails:**\n"
                                            f"• Produkt: {plat} {svc}\n"
                                            f"• Menge: {qty:,}\n"
                                            f"• Refund: {'Erfolgt' if cost > 0 else 'Nicht zutreffend'}\n\n"
                                            "Ein Mitarbeiter wird sich in Kürze bei Ihnen melden."
                                        ),
                                        color=C_WARNING
                                    )
                                    from bot import TicketSchliessen
                                    await channel.send(content=f"{buyer.mention} | <@&{config.ADMIN_ROLLE_ID}>", embed=te, view=TicketSchliessen())
                                except Exception as e_ticket:
                                    log.error("Auto-Ticket error: %s", e_ticket)

                    # 5. Automatisch löschen & Archivieren wenn fertig
                    if new_status in ["Completed", "Canceled", "Refunded", "Partial"]:
                        archive_order(order)
                        del orders[api_id]
                        log.info("Order %s archived and removed.", api_id)
                    
                    changed = True

            except Exception as exc:
                log.warning("Status check failed for %s: %s", api_id, exc)

        if changed:
            save_orders(data)

    @status_check.before_loop
    async def before_check(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="showorders", description="Zeigt alle aktiven Panel-Bestellungen mit Details")
    @app_commands.checks.has_permissions(administrator=True)
    async def showorders(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        data = load_orders()
        orders = data.get("orders", {})
        
        if not orders:
            return await interaction.followup.send("Es gibt aktuell keine aktiven Panel-Bestellungen.", ephemeral=True)
            
        e = embed("Aktive Panel-Bestellungen", color=C_DEFAULT)
        for api_id, o in list(orders.items())[:10]:
            did = o.get("discord_id", "???")
            plat = o.get("plattform", "???").title()
            svc = o.get("service", "???").title()
            qty = o.get("menge", 0)
            prof = o.get("profil", "—")
            buyer = f"<@{o['buyer_id']}>"
            status = STATUS_DE.get(o.get("status", ""), o.get("status", "Unbekannt"))
            
            e.add_field(
                name=f"Order {did} ({api_id})",
                value=(
                    f"**Käufer:** {buyer}\n"
                    f"**Service:** {plat} {svc} (`{qty}`)\n"
                    f"**Profil:** [Link]({prof})\n"
                    f"**Status:** `{status}`"
                ),
                inline=False
            )
        
        await interaction.followup.send(embed=e, ephemeral=True)

    @app_commands.command(name="deleteorder", description="Löscht eine Bestellung manuell aus der Datenbank")
    @app_commands.describe(order_id="Die API-ID oder Discord-ID (z.B. #1)")
    @app_commands.checks.has_permissions(administrator=True)
    async def deleteorder(self, interaction: discord.Interaction, order_id: str):
        data = load_orders()
        orders = data.get("orders", {})
        
        target_api_id = None
        if order_id.startswith("#"):
            for aid, o in orders.items():
                if o.get("discord_id") == order_id:
                    target_api_id = aid
                    break
        else:
            if order_id in orders:
                target_api_id = order_id
        
        if not target_api_id:
            return await interaction.response.send_message(f"Bestellung `{order_id}` nicht gefunden.", ephemeral=True)
            
        del orders[target_api_id]
        save_orders(data)
        await interaction.response.send_message(f"✅ Bestellung `{order_id}` wurde aus der Datenbank gelöscht.", ephemeral=True)

    @app_commands.command(name="deleteallorders", description="LÖSCHT ALLE aktiven Bestellungen aus der Datenbank")
    @app_commands.checks.has_permissions(administrator=True)
    async def deleteallorders(self, interaction: discord.Interaction):
        data = load_orders()
        count = len(data.get("orders", {}))
        data["orders"] = {}
        save_orders(data)
        await interaction.response.send_message(f"✅ Alle `{count}` aktiven Bestellungen wurden aus der Datenbank gelöscht.", ephemeral=True)

    @app_commands.command(name="panel_history", description="Zeigt die letzten 10 abgeschlossenen Bestellungen")
    @app_commands.checks.has_permissions(administrator=True)
    async def panel_history(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        data = load_orders()
        orders = list(data.get("orders", {}).values())
        
        done = [o for o in orders if o.get("status") in ["Completed", "Canceled", "Refunded", "Partial"]]
        done.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        
        if not done:
            return await interaction.followup.send("Es gibt noch keine abgeschlossenen Bestellungen.", ephemeral=True)
            
        e = embed("Bestell-Verlauf (Letzte 10)", color=C_DEFAULT)
        for o in done[:10]:
            did = o.get("discord_id", "???")
            plat = o.get("plattform", "???").title()
            svc = o.get("service", "???").title()
            status = STATUS_DE.get(o.get("status", ""), o.get("status", "Unbekannt"))
            e.add_field(
                name=f"Order {did}",
                value=f"**Service:** {plat} {svc}\n**Status:** `{status}`",
                inline=True
            )
            
        await interaction.followup.send(embed=e, ephemeral=True)

    @app_commands.command(name="panel_search", description="Durchsucht alle Panel-Services nach einem Begriff")
    @app_commands.describe(query="Suchbegriff (z.B. tiktok followers)")
    @app_commands.checks.has_permissions(administrator=True)
    async def panel_search(self, interaction: discord.Interaction, query: str):
        await interaction.response.defer(ephemeral=True)
        data = await api_get({"action": "services"})
        if not isinstance(data, list):
            return await interaction.followup.send("Fehler beim Abrufen der Services.", ephemeral=True)
        
        query = query.lower()
        results = []
        for s in data:
            name = s.get("name", "").lower()
            cat = s.get("category", "").lower()
            if query in name or query in cat:
                results.append(s)
        
        if not results:
            return await interaction.followup.send(f"Keine Services für `{query}` gefunden.", ephemeral=True)
        
        e = embed(f"Suchergebnisse: {query}", color=C_DEFAULT)
        for s in results[:15]: # Max 15 Ergebnisse
            e.add_field(
                name=f"ID {s['service']} · {s['rate']} USD",
                value=f"**Name:** {s['name']}\n**Min/Max:** {s['min']}/{s['max']}\n**Kategorie:** {s['category']}",
                inline=False
            )
        
        if len(results) > 15:
            e.set_footer(text=f"Und {len(results)-15} weitere Treffer...")
            
        await interaction.followup.send(embed=e, ephemeral=True)

    @app_commands.command(name="panel_balance", description="Zeigt das aktuelle Guthaben auf dem SMM-Panel")
    @app_commands.checks.has_permissions(administrator=True)
    async def panel_balance(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            resp = await api_get({"action": "balance"})
            balance  = resp.get("balance", "0")
            currency = resp.get("currency", "USD")
            
            e = embed(
                "Panel Guthaben",
                description=f"Dein aktuelles Guthaben beträgt:\n## {balance} {currency}",
                color=C_SUCCESS if float(balance) > 10 else C_WARNING,
                timestamp=True
            )
            e.set_footer(text="Professional Marketplace · SMM API")
            await interaction.followup.send(embed=e, ephemeral=True)
        except Exception as e:
            await interaction.followup.send(f"Fehler beim Abrufen des Guthabens: {e}", ephemeral=True)

    @app_commands.command(name="placeorder", description="Bestellung automatisch über das Panel aufgeben")
    @app_commands.describe(
        käufer="Der Nutzer, der die Bestellung erhält (für Benachrichtigungen)",
        link_oder_nutzer="Profil-Link oder Benutzername (z.B. @name oder https://...)",
        menge="Stückzahl (z.B. 1000)",
        service_id="Direkte Service-ID vom Panel (optional, überschreibt Plattform/Service)",
        plattform="Plattform (nur nötig, wenn keine Service-ID angegeben)",
        service="Art des Services (nur nötig, wenn keine Service-ID angegeben)",
    )
    @app_commands.choices(
        plattform=[
            app_commands.Choice(name="TikTok",      value="tiktok"),
            app_commands.Choice(name="Instagram",   value="instagram"),
            app_commands.Choice(name="YouTube",     value="youtube"),
            app_commands.Choice(name="X / Twitter", value="twitter"),
        ],
        service=[
            app_commands.Choice(name="Views",       value="views"),
            app_commands.Choice(name="Likes",       value="likes"),
            app_commands.Choice(name="Followers",   value="followers"),
            app_commands.Choice(name="Subscribers", value="subscribers"),
            app_commands.Choice(name="Saves",       value="saves"),
            app_commands.Choice(name="Impressions", value="impressions"),
            app_commands.Choice(name="Retweets",    value="retweets"),
            app_commands.Choice(name="Live Views",  value="live"),
        ],
    )
    @app_commands.checks.has_permissions(administrator=True)
    async def placeorder(
        self,
        interaction: discord.Interaction,
        käufer: discord.Member,
        link_oder_nutzer: str,
        menge: int,
        service_id: str = None,
        plattform: str = None,
        service: str = None,
    ):
        await interaction.response.defer(ephemeral=True)

        final_service_id = service_id
        final_plattform  = plattform or "unbekannt"
        final_service    = service or "Service"
        final_rate       = 0.0

        # 1. Service ID ermitteln falls nicht gegeben
        if not final_service_id:
            if not plattform or not service:
                return await interaction.followup.send(
                    "Bitte gib entweder eine `service_id` oder `plattform` + `service` an.",
                    ephemeral=True
                )
            
            if (plattform, service) not in SERVICE_MAP:
                return await interaction.followup.send(
                    f"Kombination **{plattform} / {service}** nicht in der Standard-Map. Bitte nutze `service_id`.",
                    ephemeral=True
                )
            
            final_service_id, final_rate = await fetch_best_service(plattform, service, menge)
            if not final_service_id:
                return await interaction.followup.send(
                    "Kein passender Service in der API gefunden.", ephemeral=True
                )

        # 2. Link/Profil aufbereiten
        # Unterscheidung: Braucht der Service einen Profil-Link oder einen Content-Link (Video/Post)?
        content_services = ["views", "likes", "saves", "impressions", "retweets", "live"]
        is_content = final_service in content_services

        raw = link_oder_nutzer.strip()
        if "://" in raw or raw.startswith("www."):
            # Versuche Plattform aus URL zu raten falls nicht gewählt
            if not plattform:
                if "tiktok.com" in raw: final_plattform = "tiktok"
                elif "instagram.com" in raw: final_plattform = "instagram"
                elif "youtube.com" in raw or "youtu.be" in raw: final_plattform = "youtube"
                elif "twitter.com" in raw or "x.com" in raw: final_plattform = "twitter"
            profil = raw
        else:
            # Nur Nutzername gegeben
            username = raw.lstrip("@")
            
            # Falls es ein Content-Service ist, warnen wir (außer der User weiß was er tut)
            if is_content:
                # Wir bauen trotzdem einen Link, aber weisen darauf hin
                if final_plattform == "youtube":
                    profil = f"https://www.youtube.com/watch?v={username}" # Falls er die Video-ID gab
                elif final_plattform == "tiktok":
                    profil = f"https://www.tiktok.com/t/{username}/"
                else:
                    url_tpl = PLATFORM_URL.get(final_plattform, "https://instagram.com/{u}")
                    profil  = url_tpl.replace("{u}", username)
            else:
                # Profil-Service (Followers etc.)
                url_tpl = PLATFORM_URL.get(final_plattform, "https://instagram.com/{u}")
                profil  = url_tpl.replace("{u}", username)

        # 3. API Bestellung aufgeben
        api_id, error_msg = await place_api_order(final_service_id, profil, menge)
        if not api_id:
            return await interaction.followup.send(
                f"❌ **API-Fehler:** {error_msg}\nBitte API-Key, Guthaben und Service-ID prüfen.",
                ephemeral=True
            )

        # 4. Speichern & Discord-ID generieren
        data = load_orders()
        discord_id = f"#{data['counter']}"
        data['counter'] += 1
        
        # Kosten berechnen (Rate ist pro 1000 Einheiten)
        cost = (final_rate * menge) / 1000 if final_rate else 0
        
        data["orders"][api_id] = {
            "discord_id": discord_id,
            "buyer_id":   käufer.id,
            "plattform":  final_plattform,
            "service":    final_service,
            "service_id": final_service_id,
            "menge":      menge,
            "profil":     profil,
            "cost":       cost,
            "status":     "Pending",
            "created_at": datetime.now().isoformat(),
        }
        save_orders(data)

        # 5. Log-Channel Benachrichtigung
        from config import ORDER_LOG_KANAL_ID
        log_kanal = self.bot.get_channel(ORDER_LOG_KANAL_ID)
        if log_kanal:
            le = embed(
                f"Neue Panel-Bestellung · {discord_id}",
                description=(
                    f"**Käufer:** {käufer.mention} (`{käufer.id}`)\n"
                    f"**Service:** {final_plattform.title()} · {final_service.title()}\n"
                    f"**Menge:** {menge:,}\n"
                    f"**Profil:** {profil}\n"
                    f"**API-ID:** `{api_id}` (Service: `{final_service_id}`)"
                ),
                color=C_DEFAULT,
                timestamp=True,
            )
            le.set_thumbnail(url=käufer.display_avatar.url)
            await log_kanal.send(embed=le)

        # 6. DM an Käufer (Clean Design)
        e = embed(
            "Bestellbestätigung",
            description=(
                f"Guten Tag {käufer.mention},\n\n"
                f"vielen Dank für deinen Auftrag bei **Professional Marketplace**.\n"
                f"Deine Bestellung wird nun automatisiert bearbeitet.\n"
            ),
            color=C_DEFAULT,
            timestamp=True,
        )
        e.add_field(name="Bestellnummer", value=f"**{discord_id}**", inline=True)
        e.add_field(name="Leistung", value=f"{final_plattform.title()} · {final_service.title()}", inline=True)
        e.add_field(name="Menge", value=f"{menge:,}", inline=True)
        e.add_field(name="Ziel", value=f"[Link zum Profil]({profil})", inline=False)
        
        e.add_field(
            name="Information", 
            value="Statusänderungen werden dir automatisch mitgeteilt. Bei Rückfragen wende dich bitte an unseren Support.",
            inline=False
        )
        e.set_footer(text=f"Referenz: {api_id} · {discord_id}")
        
        try:
            await käufer.send(embed=e)
        except discord.Forbidden:
            pass

        # Guthaben für Admin-Feedback abrufen
        # 7. Bestätigung (Ephemeral für Admin + Öffentlich für Ticket)
        bal_str = ""
        try:
            bal_data = await api_get({"action": "balance"})
            bal_str = f"\n**Restguthaben:** {bal_data.get('balance')} {bal_data.get('currency')}"
        except:
            pass
        
        await interaction.followup.send(
            f"✅ Bestellung `{api_id}` aufgegeben für {käufer.mention}.\n"
            f"Service-ID: {final_service_id} | Menge: {menge}\n"
            f"Profil: {profil}{bal_str}\n"
            f"Der Käufer wurde per DM benachrichtigt.",
            ephemeral=True
        )
        
        # Kleine Nachricht im Kanal (für Tickets)
        try:
            await interaction.channel.send(
                f"✅ **Bestellung erfolgreich!**\n"
                f"Der Auftrag für {käufer.mention} wurde entgegengenommen. "
                "Alle weiteren Infos wurden per Privatnachricht versendet."
            )
        except:
            pass

    @app_commands.command(name="buy", description="Kaufe SMM-Services mit deinem internen Guthaben")
    @app_commands.describe(
        link_oder_nutzer="Link zum Profil/Post oder Nutzername",
        menge="Anzahl (z.B. 100)",
        plattform="Plattform (tiktok, instagram, youtube, twitter)",
        service="Dienstleistung (followers, likes, views, etc.)",
        service_id="Direkte Service-ID (optional, überschreibt plattform/service)"
    )
    @app_commands.choices(plattform=[
        app_commands.Choice(name="TikTok",    value="tiktok"),
        app_commands.Choice(name="Instagram", value="instagram"),
        app_commands.Choice(name="YouTube",   value="youtube"),
        app_commands.Choice(name="Twitter/X", value="twitter"),
    ])
    @app_commands.choices(service=[
        app_commands.Choice(name="Followers",   value="followers"),
        app_commands.Choice(name="Likes",       value="likes"),
        app_commands.Choice(name="Views",       value="views"),
        app_commands.Choice(name="Subscribers", value="subscribers"),
        app_commands.Choice(name="Shares",      value="saves"),
    ])
    async def buy(
        self,
        interaction: discord.Interaction,
        link_oder_nutzer: str,
        menge: int,
        service_id: str = None,
        plattform: str = None,
        service: str = None,
    ):
        allowed_role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
        if not interaction.user.guild_permissions.administrator and (
            not allowed_role or allowed_role not in interaction.user.roles
        ):
            return await interaction.response.send_message("Du hast keine Berechtigung für diesen Command.", ephemeral=True)
        if interaction.channel_id != config.CHANNEL_SHOP_BUY:
            return await interaction.response.send_message(
                f"Dieser Command ist nur in <#{config.CHANNEL_SHOP_BUY}> verfügbar.", ephemeral=True
            )
        if menge < 1000:
            return await interaction.response.send_message(
                "Mindestbestellmenge ist **1.000**. Kleinere Mengen werden nicht bearbeitet.",
                ephemeral=True
            )
        await interaction.response.defer(ephemeral=True)

        final_service_id = service_id
        final_plattform  = plattform or "unbekannt"
        final_service    = service or "Service"
        final_rate       = 0.0

        # 1. Service ID ermitteln
        if not final_service_id:
            if not plattform or not service:
                return await interaction.followup.send("Bitte gib plattform + service an.", ephemeral=True)
            final_service_id, final_rate = await fetch_best_service(plattform, service, menge)
            if not final_service_id:
                return await interaction.followup.send("Kein passender Service gefunden.", ephemeral=True)
        else:
            # Wenn ID gegeben, müssen wir die Rate trotzdem wissen für die Kosten
            services = await api_get({"action": "services"})
            if isinstance(services, list):
                for s in services:
                    if str(s.get("service")) == str(final_service_id):
                        final_rate = float(s.get("rate", 0))
                        break

        # 2. Kosten berechnen & Guthaben prüfen
        cost = (final_rate * menge) / 1000
        user_bal = get_balance(interaction.user.id)
        
        if user_bal < cost:
            return await interaction.followup.send(
                f"❌ **Nicht genug Guthaben!**\nKosten: **{cost:.4f} USD**\nDein Guthaben: **{user_bal:.2f} USD**\n\n"
                f"Bitte lade dein Guthaben im Info-Kanal auf.",
                ephemeral=True
            )

        # 3. Link aufbereiten
        raw = link_oder_nutzer.strip()
        if "://" in raw or raw.startswith("www."):
            profil = raw
        else:
            username = raw.lstrip("@")
            url_tpl = PLATFORM_URL.get(final_plattform, "https://instagram.com/{u}")
            profil  = url_tpl.replace("{u}", username)

        # 4. API Bestellung
        api_id, error_msg = await place_api_order(final_service_id, profil, menge)
        if not api_id:
            return await interaction.followup.send(f"❌ **API-Fehler:** {error_msg}", ephemeral=True)

        # 5. Guthaben abziehen
        new_bal = user_bal - cost
        update_balance(interaction.user.id, -cost)

        # Rolle entziehen wenn Guthaben <= 0
        if new_bal <= 0:
            member = interaction.guild.get_member(interaction.user.id)
            if member:
                role = interaction.guild.get_role(config.CUSTOMER_ROLLE_ID)
                if role and role in member.roles:
                    try:
                        await member.remove_roles(role)
                    except: pass
        
        # 6. Speichern
        data = load_orders()
        discord_id = f"#{data['counter']}"
        data['counter'] += 1
        data["orders"][api_id] = {
            "discord_id": discord_id,
            "buyer_id":   interaction.user.id,
            "plattform":  final_plattform,
            "service":    final_service,
            "service_id": final_service_id,
            "menge":      menge,
            "profil":     profil,
            "cost":       cost,
            "status":     "Pending",
            "created_at": datetime.now().isoformat(),
        }
        save_orders(data)

        # 7. Bestätigung (ephemeral im Kanal)
        await interaction.followup.send(
            f"✅ **Transaktion erfolgreich**\n\n"
            f"Bestell-ID: `{discord_id}`\n"
            f"Abgebuchter Betrag: **{cost:.4f} USD**\n"
            f"Aktueller Kontostand: **{new_bal:.2f} USD**",
            ephemeral=True
        )

        # 7b. DM an den Käufer
        dm_embed = embed(
            "Bestellbestätigung ✅",
            description=(
                f"Deine Bestellung wurde erfolgreich aufgegeben!\n\n"
                f"**Bestell-ID:** `{discord_id}`\n"
                f"**Plattform:** {final_plattform.title()}\n"
                f"**Service:** {final_service.title()}\n"
                f"**Menge:** {menge:,}\n"
                f"**Profil/Link:** {profil}\n\n"
                f"**Kosten:** {cost:.4f} USD\n"
                f"**Neues Guthaben:** {new_bal:.2f} USD\n\n"
                f"Du wirst automatisch benachrichtigt, sobald sich der Status ändert."
            ),
            color=C_SUCCESS,
            timestamp=True
        )
        try:
            await interaction.user.send(embed=dm_embed)
        except discord.Forbidden:
            pass
        
        # 8. Kauf-Log (für Admins)
        purchase_log = self.bot.get_channel(config.CHANNEL_PURCHASE_LOG)
        if purchase_log:
            le = embed(
                "NEUER KAUF: AUTOMATISIERT",
                description=(
                    f"**Bestell-ID:** `{discord_id}`\n"
                    f"**Kunde:** {interaction.user.mention} (`{interaction.user.id}`)\n\n"
                    f"**Produkt Details**\n"
                    f"• Plattform: {final_plattform.title()}\n"
                    f"• Service: {final_service.title()}\n"
                    f"• Menge: {menge:,}\n"
                    f"• Link: {profil}\n\n"
                    f"**Finanzielles**\n"
                    f"• Kosten: **{cost:.4f} USD**\n"
                    f"• Neuer Stand: **{new_bal:.2f} USD**\n"
                    f"• API-ID: `{api_id}`"
                ),
                color=C_SUCCESS,
                timestamp=True
            )
            await purchase_log.send(embed=le)

        try:
            msg = await interaction.channel.send(
                f"🛍️ **Neue Bestellung aufgegeben**\n"
                f"Kunde: {interaction.user.mention}\n"
                f"Produkt: **{menge:,} {final_plattform.title()} {final_service.title()}**"
            )
            await asyncio.sleep(5)
            await msg.delete()
        except: pass

    @app_commands.command(name="orderclear", description="Löscht alle aktiven Bestellungen aus der Datenbank")
    @app_commands.checks.has_permissions(administrator=True)
    async def orderclear(self, interaction: discord.Interaction):
        data = load_orders()
        count = len(data.get("orders", {}))

        data["orders"] = {}
        save_orders(data)

        await interaction.response.send_message(
            embed=embed(
                "Bestellungen gelöscht",
                description=f"Es wurden **{count}** aktive Bestellung(en) aus der Datenbank entfernt.",
                color=C_ERROR,
                timestamp=True
            ),
            ephemeral=True
        )

    @app_commands.command(name="bestservices", description="Zeigt die besten & schnellsten Services vom SMM Panel")
    @app_commands.describe(
        plattform="Plattform filtern",
        service_typ="Service-Typ filtern",
    )
    @app_commands.choices(plattform=[
        app_commands.Choice(name="Alle",       value="alle"),
        app_commands.Choice(name="TikTok",     value="tiktok"),
        app_commands.Choice(name="Instagram",  value="instagram"),
        app_commands.Choice(name="YouTube",    value="youtube"),
        app_commands.Choice(name="Twitter/X",  value="twitter"),
    ])
    @app_commands.choices(service_typ=[
        app_commands.Choice(name="Alle",        value="alle"),
        app_commands.Choice(name="Followers",   value="followers"),
        app_commands.Choice(name="Likes",       value="likes"),
        app_commands.Choice(name="Views",       value="views"),
        app_commands.Choice(name="Shares",      value="shares"),
        app_commands.Choice(name="Saves",       value="saves"),
        app_commands.Choice(name="Comments",    value="comments"),
    ])
    @app_commands.checks.has_permissions(administrator=True)
    async def bestservices(
        self,
        interaction: discord.Interaction,
        plattform: str = "alle",
        service_typ: str = "alle",
    ):
        await interaction.response.defer(ephemeral=True)

        try:
            all_services = await api_get({"action": "services"})
        except Exception as e:
            return await interaction.followup.send(f"❌ API-Fehler: {e}", ephemeral=True)

        if not isinstance(all_services, list):
            return await interaction.followup.send("❌ Ungültige API-Antwort.", ephemeral=True)

        plat_keywords = {
            "alle":      ["tiktok", "instagram", "youtube", "twitter", "x -"],
            "tiktok":    ["tiktok"],
            "instagram": ["instagram"],
            "youtube":   ["youtube"],
            "twitter":   ["twitter", "x -"],
        }
        typ_keywords = {
            "alle":     ["follower", "subscriber", "like", "view", "share", "save", "comment"],
            "followers": ["follower", "subscriber"],
            "likes":    ["like"],
            "views":    ["view"],
            "shares":   ["share"],
            "saves":    ["save"],
            "comments": ["comment"],
        }

        plat_kw = plat_keywords[plattform]
        typ_kw  = typ_keywords[service_typ]

        active = [
            s for s in all_services
            if s.get("category", "").upper() != "RETIRED"
            and any(p in s.get("name", "").lower() or p in s.get("category", "").lower() for p in plat_kw)
            and any(t in s.get("name", "").lower() for t in typ_kw)
        ]

        def categorize(name):
            n = name.lower()
            if "follower" in n or "subscriber" in n: return "👥 Followers"
            if "like" in n:                          return "❤️ Likes"
            if "view" in n:                          return "👁️ Views"
            if "share" in n:                         return "🔁 Shares"
            if "save" in n:                          return "🔖 Saves"
            if "comment" in n:                       return "💬 Comments"
            return None

        picks = {}
        for s in active:
            cat = categorize(s["name"])
            if not cat:
                continue
            rate = float(s.get("rate", 9999))
            is_instant = "instant" in s["name"].lower()

            if is_instant:
                key = f"{cat}_instant"
                if key not in picks or rate < float(picks[key].get("rate", 9999)):
                    picks[key] = s
            key = f"{cat}_cheap"
            if key not in picks or rate < float(picks[key].get("rate", 9999)):
                picks[key] = s

        seen_ids = set()
        ordered = []
        for key in sorted(picks):
            s = picks[key]
            if s["service"] not in seen_ids:
                seen_ids.add(s["service"])
                ordered.append((key, s))

        if not ordered:
            return await interaction.followup.send("Keine Services für diese Auswahl gefunden.", ephemeral=True)

        plat_label = plattform.title() if plattform != "alle" else "Alle Plattformen"
        typ_label  = service_typ.title() if service_typ != "alle" else "Alle Typen"

        e = embed(
            f"BESTE SERVICES · {plat_label} · {typ_label}",
            description="Günstigste & schnellste Option pro Kategorie.\nNutze `/buy service_id:<ID>` zum Bestellen.",
            color=C_DEFAULT,
            timestamp=True
        )

        for key, s in ordered:
            label = key.replace("_instant", " ⚡ INSTANT").replace("_cheap", " 💰 Günstigste")
            rate      = float(s.get("rate", 0))
            cost_100  = rate * 100  / 1000
            cost_1000 = rate * 1000 / 1000
            e.add_field(
                name=label,
                value=(
                    f"**ID:** `{s['service']}`\n"
                    f"**Name:** {s['name'][:60]}\n"
                    f"**Preis:** {rate:.4f} USD / 1k\n"
                    f"**100 Stk:** {cost_100:.4f} USD · **1.000 Stk:** {cost_1000:.4f} USD\n"
                    f"**Min/Max:** {s['min']} / {s['max']}"
                ),
                inline=False
            )

        await interaction.followup.send(embed=e, ephemeral=True)


async def setup(bot):
    await bot.add_cog(PlaceOrder(bot))
    print("PlaceOrder Cog geladen!")
