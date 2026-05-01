# Professional Marketplace Bot

Discord Bot für den Professional Marketplace — Verify-System, Ticket-System, SMM-Panel-Integration, Economy & mehr.

---

## Setup

### 1. Voraussetzungen

- Python 3.11+
- Ein Discord Bot Token ([discord.dev](https://discord.com/developers/applications))
- Einen SMM-Panel API Key (smmzed.com)

### 2. Installation

```bash
git clone <repo-url>
cd <ordner>
pip install -r requirements.txt
```

### 3. Umgebungsvariablen

```bash
cp .env.example .env
```

Dann `.env` ausfüllen:

| Variable | Beschreibung |
|---|---|
| `DISCORD_TOKEN` | Bot-Token von discord.dev |
| `CLIENT_ID` | Application ID |
| `CLIENT_SECRET` | OAuth2 Client Secret |
| `REDIRECT_URI` | Callback-URL (z.B. `https://deine-domain.com/callback`) |
| `SOCIALS_API_URL` | SMM Panel API URL |
| `SOCIALS_API_KEY` | SMM Panel API Key |

### 4. config.py anpassen

In `config.py` alle Kanal- und Rollen-IDs auf den eigenen Server anpassen.

### 5. Bot starten

```bash
python bot.py
```

---

## Features

- **Verify-System** — OAuth2-Verifizierung via Discord, Rollenverteilung automatisch
- **Ticket-System** — Support & Kaufanfragen mit Auto-Archivierung
- **SMM-Panel** — `/buy`, `/kaufbundle`, `/paket`, `/serviceliste`
- **Economy** — Guthaben-System mit Aufladen & Logs
- **Moderation** — Ban, Kick, Mute, Warn mit Log-Kanälen
- **Giveaway** — Erstellung und automatische Auswahl
- **Marketing** — Newsletter, Flash-Sales
- **Vouch-System** — Bewertungen für Verkäufer

---

## Wichtige Commands

| Command | Beschreibung |
|---|---|
| `/verify-setup` | Sendet Verify-Nachricht |
| `/setup_tickets` | Sendet Ticket-Nachricht |
| `/setup_economy` | Richtet Shop & Guthaben ein |
| `/serviceliste #kanal` | Postet Preisliste für Kunden |
| `/paket` | Erstellt Bundle-Angebot |
| `/accountshop` | Postet Account-Shop |
| `/buy` | Kauf via Guthaben (nur in Shop-Kanal) |
| `/kaufbundle` | Bundle kaufen |

---

## Projektstruktur

```
├── bot.py              # Hauptdatei (Verify, Ticket, Webserver)
├── config.py           # Alle IDs & Konfiguration
├── .env                # Secrets (nicht im Repo!)
├── .env.example        # Vorlage für .env
├── requirements.txt
├── cogs/               # Alle Cogs (Features)
├── utils/              # Hilfsfunktionen (Style, Emojis)
├── static/             # verify.html
└── data/               # JSON-Daten (werden lokal generiert)
```
# discord-bot
# discord-bot
