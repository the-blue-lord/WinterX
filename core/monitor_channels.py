import logging

import discord

from core.channel_config import get_channel_id
from core.database import get_all_monitors, update_monitor_channel_id

logger = logging.getLogger(__name__)


def _parent_category_id() -> int:
    return get_channel_id("MONITOR_PARENT_CHANNEL_ID")


async def _get_channel(client, channel_id: int):
    channel = client.get_channel(channel_id)
    if channel is None:
        channel = await client.fetch_channel(channel_id)
    return channel


def _find_monitor_channel(
    category: discord.CategoryChannel,
    channel_name: str,
) -> discord.TextChannel | None:
    return next(
        (
            channel
            for channel in category.text_channels
            if channel.name == channel_name
        ),
        None,
    )


async def ensure_monitor_channel(
    client,
    monitor_name: str,
    guild_id: int = None,
    current_channel_id: int = None,
) -> tuple[discord.TextChannel, bool]:
    category = await _get_channel(client, _parent_category_id())
    if not isinstance(category, discord.CategoryChannel):
        raise TypeError(
            "`MONITOR_PARENT_CHANNEL_ID` in .env must refer to a category."
        )
    if guild_id is not None and category.guild.id != guild_id:
        raise ValueError("The configured monitor category is not in this server.")

    channel_name = monitor_name[:100]
    if current_channel_id and current_channel_id != category.id:
        try:
            current_channel = await _get_channel(client, current_channel_id)
        except discord.NotFound:
            current_channel = None
        if (
            isinstance(current_channel, discord.TextChannel)
            and current_channel.category_id == category.id
        ):
            if current_channel.name != channel_name:
                current_channel = await current_channel.edit(name=channel_name)
            return current_channel, False

    channel = _find_monitor_channel(category, channel_name)
    if channel is not None:
        return channel, False

    channel = await category.create_text_channel(
        name=channel_name,
        reason=f"Vinted monitor: {monitor_name}",
    )
    return channel, True


def build_monitor_channel_embed(monitor: dict) -> discord.Embed:
    min_price = monitor.get("min_price")
    max_price = monitor.get("max_price")
    prices = []
    if min_price is not None:
        prices.append(f"Min: €{min_price:.2f}")
    if max_price is not None:
        prices.append(f"Max: €{max_price:.2f}")
    price_range = "  •  ".join(prices) if prices else "—"
    embed = discord.Embed(
        title=f"📡 Monitor: {monitor['name']}",
        description=(
            "Canale pronto. I nuovi annunci corrispondenti verranno pubblicati qui."
        ),
        color=0x5865F2,
    )
    embed.add_field(
        name="Intervallo",
        value=f"{monitor.get('check_interval', 30)} s",
        inline=True,
    )
    embed.add_field(name="Prezzo", value=price_range, inline=True)
    embed.add_field(
        name="Autocop",
        value="Attivo" if monitor.get("autocop_enabled") else "Disattivato",
        inline=True,
    )
    embed.add_field(
        name="DM attivi",
        value="Sì" if monitor.get("dm_enabled") else "No",
        inline=True,
    )
    embed.add_field(
        name="Parole incluse",
        value=str(monitor.get("whitelisted_words") or "Nessuna")[:1024],
        inline=False,
    )
    embed.add_field(
        name="Parole escluse",
        value=str(monitor.get("blacklisted_words") or "Nessuna")[:1024],
        inline=False,
    )
    embed.add_field(
        name="Ricerca Vinted",
        value=str(monitor.get("url") or "Non configurata")[:1024],
        inline=False,
    )
    embed.set_footer(text="WinterX • Specifiche del monitor")
    return embed


async def announce_monitor_channel(
    channel: discord.TextChannel,
    monitor: dict,
) -> None:
    user_id = monitor.get("user_id")
    content = f"<@{user_id}>" if user_id else None
    await channel.send(
        content=content,
        embed=build_monitor_channel_embed(monitor),
        allowed_mentions=discord.AllowedMentions(
            users=True,
            roles=False,
            everyone=False,
        ),
    )


async def resolve_monitor_channel(client, channel_id: int) -> discord.TextChannel:
    channel = await _get_channel(client, channel_id)
    if not isinstance(channel, discord.TextChannel):
        raise TypeError(f"Monitor destination {channel_id} is not a text channel.")
    return channel


async def migrate_monitor_channels(client):
    monitors = await get_all_monitors()
    for monitor in monitors:
        channel, created = await ensure_monitor_channel(
            client,
            monitor["name"],
            current_channel_id=monitor["channel_id"],
        )
        if channel.id == monitor["channel_id"]:
            continue

        updated = await update_monitor_channel_id(
            monitor["id"],
            monitor["channel_id"],
            channel.id,
        )
        if not updated:
            raise RuntimeError(
                f"Could not save monitor channel for monitor {monitor['id']}."
            )
        if created:
            try:
                await announce_monitor_channel(channel, monitor)
            except discord.HTTPException:
                logger.exception(
                    "Could not post setup details in channel %s for monitor %s",
                    channel.id,
                    monitor["id"],
                )
