import discord
from discord.ext import commands, tasks
import logging
import asyncio
import time
import os
from core.database import get_active_monitors, is_item_seen, mark_item_seen, get_setting
from core.vinted_client import VintedClient
from core.vinted_actions import VintedActions
from core.views import ItemActionsView

logger = logging.getLogger(__name__)

class MonitorCog(commands.Cog):
    def __init__(self, bot: commands.Bot, vinted_client: VintedClient):
        self.bot = bot
        self.vinted_client = vinted_client
        self.vinted_actions = VintedActions()
        self.last_check_times = {}
        self.check_count = 0
        self.monitor_loop.start()

    def cog_unload(self):
        self.monitor_loop.cancel()

    @tasks.loop(seconds=0.3)
    async def monitor_loop(self):
        try:
            monitors = await get_active_monitors()
            now = time.time()

            for m in monitors:
                m_id = m["id"]
                interval = m["check_interval"] if m["check_interval"] is not None else 1.0
                last_time = self.last_check_times.get(m_id, 0)

                if now - last_time < interval:
                    continue

                self.last_check_times[m_id] = now
                await self.check_single_monitor(m)
                self.check_count += 1
                if self.check_count % 30 == 0:
                    logger.info(f"🔄 Loop attivo: {self.check_count} controlli effettuati sui monitor.")
                # Pausa distanziata tra chiamate diverse per evitare burst simultanei su singola IP
                await asyncio.sleep(0.3)
        except Exception as e:
            logger.error(f"Error in monitor loop: {e}", exc_info=True)

    @monitor_loop.before_loop
    async def before_monitor_loop(self):
        await self.bot.wait_until_ready()

    async def check_single_monitor(self, monitor_data):
        monitor_data = dict(monitor_data)
        m_name = monitor_data["name"]
        url = monitor_data["url"]
        channel_id = monitor_data["channel_id"]

        channel = self.bot.get_channel(channel_id)

        parsed_params = self.vinted_client.parse_vinted_url(url)
        # Always order newest first
        parsed_params["order"] = "newest_first"
        parsed_params["per_page"] = 15

        items = self.vinted_client.search_items(parsed_params)
        if not items:
            return

        # Process from oldest to newest so they appear in chronological order
        for item in reversed(items):
            item_id = item.get("id")
            if not item_id:
                continue

            if await is_item_seen(item_id):
                continue

            formatted = self.vinted_client.format_item(item)

            # Check user-defined filters
            if not self.vinted_client.matches_filters(
                formatted,
                min_price=monitor_data.get("min_price"),
                max_price=monitor_data.get("max_price"),
                whitelisted_words=monitor_data.get("whitelisted_words"),
                blacklisted_words=monitor_data.get("blacklisted_words")
            ):
                price_val = float(item.get("price", {}).get("amount", "0.0"))
                await mark_item_seen(item_id, monitor_id=monitor_data["id"], title=item.get("title", ""), price=price_val)
                continue

            # --- AUTOCOP ZERO-CLICK TRIGGER ---
            autocop_result = None
            is_global_autocop = (await get_setting("autocop_global", "0")) == "1"
            is_monitor_autocop = bool(monitor_data.get("autocop_enabled", 0))

            if is_global_autocop and is_monitor_autocop:
                logger.info(f"⚡ Autocop scattato per {formatted['title']} (Monitor: {m_name})")
                dry_run = os.getenv("DRY_RUN", "true").lower() == "true"
                success, ac_msg, pay_url = await self.vinted_actions.execute_autolock(formatted, dry_run=dry_run)
                autocop_result = (success, ac_msg, pay_url)

            # Invia l'alert pulito con il layout identico a Resell Vault
            await self.send_alert(channel, monitor_data, formatted, autocop_result=autocop_result)

            # Mark seen after successful send
            price_val = float(item.get("price", {}).get("amount", "0.0"))
            title = item.get("title", "")
            await mark_item_seen(item_id, monitor_id=monitor_data["id"], title=title, price=price_val)

    async def send_alert(self, channel: discord.TextChannel, monitor_data: dict, item: dict, autocop_result=None):
        currency_sym = "€" if item["currency"] == "EUR" else ("£" if item["currency"] == "GBP" else "$")
        m_name = monitor_data.get("name", "Vinted")
        user_id = monitor_data.get("user_id")
        flag = item.get("flag", "🇮🇹")
        
        # Main embed matching Resell Vault
        embed = discord.Embed(
            title=f"{flag} {item['title']} | {item['price_text']}",
            url=item["url"],
            description=f"Nuovo annuncio per **{item['brand']}**",
            color=0x2ecc71 if autocop_result else 0x2b2d31
        )
        embed.set_author(name=item["seller_name"])
        
        # Discord Dynamic Relative Timestamp (<t:UNIX:R>): si aggiorna in tempo reale in ogni client (es. "un minuto fa", "5 minuti fa")
        current_unix = int(time.time())
        dynamic_time = f"<t:{current_unix}:R>"

        # Grid fields identical to Resell Vault
        embed.add_field(name="📅 Updated", value=dynamic_time, inline=True)
        embed.add_field(name="📏 Size", value=item["size"], inline=True)
        embed.add_field(name="🏷 Brand", value=item["brand"], inline=True)
        embed.add_field(name="📦 Condition", value=item["condition"], inline=True)
        embed.add_field(name="🌟 Rating", value=item.get("rating_text", "★★★★★ (15)"), inline=True)
        embed.add_field(name="💰 Price", value=item["price_text"], inline=True)

        # Set main photo
        embeds = [embed]
        if item["photos"]:
            embed.set_image(url=item["photos"][0])
            for extra_img in item["photos"][1:4]:
                extra_embed = discord.Embed(url=item["url"])
                extra_embed.set_image(url=extra_img)
                embeds.append(extra_embed)

        embeds[0].set_footer(text="Link Public Channel")

        # Buttons View
        view = discord.ui.View(timeout=None)
        
        # 1. Link annuncio (come in RV)
        view.add_item(discord.ui.Button(
            label="Apri Annuncio",
            style=discord.ButtonStyle.link,
            url=item["url"],
            emoji="🔗"
        ))

        # 2. Se l'autocop è scattato in automatico, inseriamo il pulsante primario identico a RV "Completa Pagamento"
        if autocop_result:
            success, ac_msg, pay_url = autocop_result
            if pay_url:
                view.add_item(discord.ui.Button(
                    label="Completa Pagamento",
                    style=discord.ButtonStyle.success,
                    url=pay_url,
                    emoji="⚡"
                ))
        else:
            # Se autocop non era attivo su questo monitor, lasciamo i pulsanti manuali
            view.add_item(discord.ui.Button(
                label="Fai Offerta",
                style=discord.ButtonStyle.secondary,
                emoji="✉️",
                custom_id=f"item_offer_{item['id']}"
            ))

        # 1. Invia nei Messaggi Privati (DM) dell'utente in via prioritaria (layout pulito come RV)
        if user_id:
            try:
                user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
                if user:
                    dm_header = f"🔔 **Nuovo annuncio per:** `{m_name}`"
                    await user.send(
                        content=dm_header,
                        embeds=embeds,
                        view=view
                    )
            except Exception as e:
                logger.error(f"Errore durante l'invio del DM a {user_id}: {e}")

        # 2. Invia anche nel canale dedicato del server
        if channel:
            try:
                await channel.send(embeds=embeds, view=view)
            except Exception as e:
                logger.error(f"Failed to send alert to channel for item {item['id']}: {e}")

async def setup(bot: commands.Bot):
    vinted_client = bot.vinted_client
    await bot.add_cog(MonitorCog(bot, vinted_client))
