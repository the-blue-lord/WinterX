import aiomysql
import discord
from discord.ext import commands, tasks
import logging
import asyncio
import time
from typing import Optional
from core.database import (
    get_all_links,
    update_link_last_seen_item_id,
)
from core.vinted_client import VintedClient
from core.vinted_actions import VintedActions
from core.autocop import AutocopResult
from core.monitor_channels import resolve_monitor_channel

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
            links = await get_all_links()
            now = time.time()

            for m in links:
                m_id = m["id"]
                interval = m["check_interval"] if m["check_interval"] is not None else 1.0
                last_time = self.last_check_times.get(m_id, 0)

                if now - last_time < interval:
                    continue

                self.last_check_times[m_id] = now
                await self.check_single_link(m)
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
        await self.initialize_monitor_cursors()

    async def initialize_monitor_cursors(self):
        links = await get_all_links()
        for link in links:
            params = self.vinted_client.parse_vinted_url(link["url"])
            params["order"] = "newest_first"
            params["per_page"] = 15
            items = self.vinted_client.search_items(params)
            item_ids = [
                int(item["id"])
                for item in items
                if item.get("id") is not None
            ]
            last_seen_item_id = link.get("last_seen_item_id")
            if last_seen_item_id is not None:
                item_ids.append(int(last_seen_item_id))
            newest_item_id = max(item_ids) if item_ids else None
            if newest_item_id is None:
                logger.info(
                    "No startup listings found for link %s; its cursor is unchanged",
                    link["id"],
                )
            else:
                await update_link_last_seen_item_id(
                    link["id"],
                    newest_item_id,
                )
                logger.info(
                    "Startup cursor for link %s set to maximum item ID %s",
                    link["id"],
                    newest_item_id,
                )

    async def check_single_link(self, link_data):
        link_data = dict(link_data)
        url = link_data["url"]
        channel_id = link_data["channel_id"]
        link_id = link_data["id"]

        parsed_params = self.vinted_client.parse_vinted_url(url)
        # Always order newest first
        parsed_params["order"] = "newest_first"
        parsed_params["per_page"] = 15

        items = self.vinted_client.search_items(parsed_params)
        if not items:
            return

        last_seen_item_id = link_data.get("last_seen_item_id")
        if last_seen_item_id is None:
            item_ids = [
                int(item["id"])
                for item in items
                if item.get("id") is not None
            ]
            newest_item_id = max(item_ids) if item_ids else None
            if newest_item_id is not None:
                await update_link_last_seen_item_id(
                    link_id,
                    newest_item_id,
                )
            return

        last_seen_item_id = int(last_seen_item_id)
        new_items = [
            item
            for item in items
            if item.get("id") is not None
            and int(item["id"]) > last_seen_item_id
        ]

        # Process from oldest to newest so they appear in chronological order.
        new_items.sort(key=lambda item: int(item["id"]))
        processed_item_ids = set()
        for item in new_items:
            item_id = item.get("id")
            if not item_id or str(item_id) in processed_item_ids:
                continue
            processed_item_ids.add(str(item_id))

            formatted = self.vinted_client.format_item(item)

            # Check user-defined filters
            if not self.vinted_client.matches_filters(
                formatted,
                min_price=link_data.get("min_price"),
                max_price=link_data.get("max_price"),
                whitelisted_words=link_data.get("whitelisted_words"),
                blacklisted_words=link_data.get("blacklisted_words"),
            ):
                await update_link_last_seen_item_id(link_id, item_id)
                continue

            try:
                channel = await resolve_monitor_channel(self.bot, channel_id)
            except (discord.HTTPException, TypeError):
                logger.exception(
                    "Could not resolve channel %s for link %s",
                    channel_id,
                    link_id,
                )
                channel = None

            # Always report whether Autocop ran, including when it is disabled.
            link_autocop_enabled = bool(link_data.get("autocop_enabled", 0))

            if not link_autocop_enabled:
                autocop_result = AutocopResult(
                    "disabled",
                    "Non avviato: Autocop è disattivato per questo link.",
                )
            elif link_data.get("user_id") is None:
                autocop_result = AutocopResult(
                    "missing_owner",
                    "Non avviato: il link non è associato a un proprietario.",
                )
            elif channel is None:
                autocop_result = AutocopResult(
                    "channel_error",
                    "Non avviato: il canale associato al monitor non è disponibile.",
                )
            else:
                try:
                    autocop_result = await self.vinted_actions.attempt_checkout(
                        formatted,
                        link_id=link_id,
                        user_id=link_data["user_id"],
                    )
                except (aiomysql.Error, RuntimeError):
                    logger.exception(
                        "Autocop failed before checkout for link %s item %s user %s",
                        link_id,
                        item_id,
                        link_data["user_id"],
                    )
                    autocop_result = AutocopResult(
                        "internal_error",
                        "Non avviato: errore temporaneo nel controllo Autocop. "
                        "L'annuncio è stato notificato comunque.",
                    )

            # Send the listing and the explicit checkout-attempt result.
            await self.send_alert(channel, link_data, formatted, autocop_result=autocop_result)

            await update_link_last_seen_item_id(link_id, item_id)

    async def send_alert(
        self,
        channel: Optional[discord.abc.Messageable],
        monitor_data: dict,
        item: dict,
        autocop_result: AutocopResult = None,
    ):
        link_name = monitor_data.get("name", "Vinted")
        monitor_name = monitor_data.get("monitor_name", "Monitor")
        m_name = f"{monitor_name} • {link_name}"
        user_id = monitor_data.get("user_id")
        flag = item.get("flag", "🇮🇹")
        color = 0x2b2d31
        if autocop_result:
            if autocop_result.status == "response_received":
                color = 0xf1c40f
            elif autocop_result.status == "blocked":
                color = 0xe67e22
            elif autocop_result.status != "disabled":
                color = 0xe74c3c
        
        # Main embed matching Resell Vault
        embed = discord.Embed(
            title=f"{flag} {item['title']} | {item['price_text']}",
            url=item["url"],
            description=(
                f"Nuovo annuncio per **{item['brand']}**\n"
                f"Link **{link_name}** nel monitor **{monitor_name}**"
            ),
            color=color,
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
        if autocop_result:
            embed.add_field(
                name="⚡ Autocop",
                value=autocop_result.message,
                inline=False,
            )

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

        if autocop_result and autocop_result.checkout_url:
            view.add_item(discord.ui.Button(
                label="Apri checkout (paga manualmente)",
                style=discord.ButtonStyle.success,
                url=autocop_result.checkout_url,
                emoji="⚡",
            ))

        # DM delivery is opt-in per link; channel delivery is always attempted.
        if user_id and monitor_data.get("dm_enabled", False):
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

        # 2. Invia anche nel canale del monitor
        if channel:
            try:
                await channel.send(embeds=embeds, view=view)
            except Exception as e:
                logger.error(f"Failed to send alert to channel for item {item['id']}: {e}")

async def setup(bot: commands.Bot):
    vinted_client = bot.vinted_client
    await bot.add_cog(MonitorCog(bot, vinted_client))
