# ============================================================
#  KONFIGURATION – Hier alle IDs anpassen!
# ============================================================

import os as _os
from dotenv import load_dotenv as _load_dotenv
_load_dotenv()

TOKEN         = _os.getenv("DISCORD_TOKEN", "")
CLIENT_ID     = _os.getenv("CLIENT_ID", "")
CLIENT_SECRET = _os.getenv("CLIENT_SECRET", "")
REDIRECT_URI  = _os.getenv("REDIRECT_URI", "http://localhost:5005/callback")

# Kanal-IDs
VERIFY_KANAL_ID      = 1497326712080302221   # Kanal für die Verify-Nachricht
TICKET_KANAL_ID      = 1497321725728260187   # Kanal für die Ticket-Nachricht
TICKET_SUPPORT_KATEGORIE_ID = 1497638032923168789 # Kategorie für Support
BUY_KATEGORIE_ID = 1497638065420763257
TICKET_KAUF_KATEGORIE_ID    = 1497638065420763257 # Kategorie für Käufe
TICKET_LOG_KATEGORIE_ID     = 1497576907951312947 # Kategorie für archivierte Tickets
# Plattform Kategorien für Bestell-Tickets
CAT_TIKTOK    = 1497638065420763257
CAT_INSTAGRAM = 1497638065420763257
CAT_YOUTUBE   = 1497638065420763257
CAT_TWITCH    = 1497638065420763257
CAT_TWITTER   = 1497638065420763257
CAT_SONSTIGES = 1497638065420763257
LOG_KANAL_ID         = 1497328028777316494   # Log-Kanal für Boosts
MOD_LOG_KANAL_ID     = 1497328028777316494   # Log-Kanal für Mod-Aktionen (Legacy)
ADMIN_LOG_KANAL_ID   = 1497882039074951178   # Admin-Aktionen (ban, mute, kick ...)
ORDER_LOG_KANAL_ID   = 1497882065323032637   # Bestellungen & Updates
WARN_LOG_KANAL_ID    = 1497882130846449694   # Verwarnungen
SPAM_LOG_KANAL_ID    = 1497882196361609327   # Spam-Erkennungen
SUPPORT_ROLLE_ID     = 1497666118330880051   # Support Rolle
BOOSTER_ROLLE_ID     = 1497557944315809802   # Booster-Rolle
VERIFY_ROLLE_ID      = 1497326712080302221   # Rolle nach Verifikation

WEB_PORT             = 5005

# Rollen-IDs
UNVERIFIED_ROLLE_ID  = 1497668634317815919   # Rolle für neue Mitglieder
VERIFIED_ROLLE_ID    = 1497666119866257408   # "Verified"-Rolle
ADMIN_ROLLE_ID       = 1497666116947017909   # Admin-Rolle
SOCIALS_ROLLE_ID     = 1497557944315809802   # Rolle die Socials nutzen darf (0 = alle)

_BASE = _os.path.dirname(_os.path.abspath(__file__))

# Datei-Pfade
TOKENS_DATEI   = _os.path.join(_BASE, "data", "tokens.json")
BOOST_DATEI    = _os.path.join(_BASE, "data", "boost_data.json")
WARNS_DATEI    = _os.path.join(_BASE, "data", "warns.json")
CONFIG_DATEI   = _os.path.join(_BASE, "data", "config.json")
GIVEAWAY_DATEI = _os.path.join(_BASE, "data", "giveaways.json")
SOCIALS_DATEI  = _os.path.join(_BASE, "data", "socials_cooldown.json")
BANNED_EN_DATEI = _os.path.join(_BASE, "data", "banned_en.txt")
BANNED_DE_DATEI = _os.path.join(_BASE, "data", "banned_de.txt")

# Economy & Shop System
CAT_BALANCE_TICKETS  = 1497934198705492038
CHANNEL_ECONOMY_INFO = 1497934501609734346
CHANNEL_SHOP_BUY      = 1497934648012177448
CUSTOMER_ROLLE_ID    = 1497935080239267840
CHANNEL_ECONOMY_LOG   = 1497938636442697799
CHANNEL_PURCHASE_LOG  = 1497939159615143946
