import os
import sys
import asyncio
import logging
from dotenv import load_dotenv
import discord
from discord.ext import commands

from core.database import close_db, init_db
from core.autocop import validate_autocop_config
from core.monitor_channels import migrate_monitor_channels
from core.vinted_client import VintedClient
from core.dashboard_views import VintedAccountView, FiltersPanelView, AutocopLaunchView
from cogs.commands import CommandsCog
from cogs.monitor import MonitorCog
from cogs.help import HelpCog

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("VintedBot")

# Load environment variables
dotenv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(dotenv_path)

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True

class WinterXBot(commands.Bot):
    async def close(self):
        try:
            await close_db()
        finally:
            await super().close()


bot = WinterXBot(command_prefix="!", intents=intents)
vinted_client = VintedClient(base_url="https://www.vinted.it")

@bot.event
async def on_ready():
    logger.info(f"Bot connesso come: {bot.user} (ID: {bot.user.id})")
    
    # Initialize MariaDB database
    await init_db()
    logger.info("Database MariaDB inizializzato.")

    # Register cogs
    if bot.get_cog("CommandsCog") is None:
        await bot.add_cog(CommandsCog(bot, vinted_client))
    if bot.get_cog("HelpCog") is None:
        await bot.add_cog(HelpCog(bot))

    try:
        await migrate_monitor_channels(bot)
    except (discord.DiscordException, TypeError, ValueError, RuntimeError):
        logger.exception(
            "Monitor channel migration failed; monitor polling will not start. "
            "Check the configured category and channel permissions."
        )
    else:
        if bot.get_cog("MonitorCog") is None:
            await bot.add_cog(MonitorCog(bot, vinted_client))
        logger.info("Monitor channels ready.")

    # Register persistent views so buttons work after restart
    bot.add_view(VintedAccountView())
    bot.add_view(FiltersPanelView(vinted_client))
    bot.add_view(AutocopLaunchView())

    # Sync slash commands with Discord
    try:
        synced = await bot.tree.sync()
        logger.info(f"Sincronizzati {len(synced)} comandi slash globalmente.")
    except Exception as e:
        logger.error(f"Errore durante la sincronizzazione dei comandi slash: {e}")

    logger.info("=== VintedBot pronto e in ascolto! ===")

def main():
    if not DISCORD_TOKEN or DISCORD_TOKEN.strip() == "":
        logger.error("ERRORE: DISCORD_TOKEN non è impostato nel file .env!")
        logger.error("Inserisci il tuo token bot nel file /Users/niccolobarnabei/VintedBot/.env")
        sys.exit(1)

    try:
        validate_autocop_config()
    except ValueError as exc:
        logger.error("Configurazione Autocop non valida: %s", exc)
        sys.exit(1)

    bot.run(DISCORD_TOKEN)

if __name__ == "__main__":
    main()
