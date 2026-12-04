import os

import discord


def get_channel_id(setting: str) -> int:
    value = os.getenv(setting, "0").strip()
    if not value or value == "0":
        raise ValueError(
            f"`{setting}` non è configurato. Crea manualmente il canale e inserisci "
            f"il suo ID nel file `.env` (`{setting}=ID`)."
        )
    try:
        channel_id = int(value)
    except ValueError as exc:
        raise ValueError(f"`{setting}` deve essere un ID Discord positivo.") from exc
    if channel_id <= 0:
        raise ValueError(f"`{setting}` deve essere un ID Discord positivo.")
    return channel_id


async def get_configured_text_channel(
    guild: discord.Guild,
    setting: str,
    channel_label: str,
) -> discord.TextChannel:
    channel_id = get_channel_id(setting)
    channel = guild.get_channel(channel_id)
    if channel is None:
        try:
            channel = await guild.fetch_channel(channel_id)
        except discord.NotFound as exc:
            raise ValueError(
                f"Il {channel_label} configurato (ID `{channel_id}`) non esiste. "
                f"Crea manualmente il canale e aggiorna `{setting}` nel file `.env`."
            ) from exc

    if not isinstance(channel, discord.TextChannel):
        raise ValueError(
            f"Il {channel_label} configurato deve essere un canale testuale."
        )
    if channel.guild.id != guild.id:
        raise ValueError(
            f"Il {channel_label} configurato deve appartenere a questo server."
        )
    return channel


async def get_configured_category(
    guild: discord.Guild,
    setting: str,
    category_label: str,
) -> discord.CategoryChannel:
    category_id = get_channel_id(setting)
    category = guild.get_channel(category_id)
    if category is None:
        try:
            category = await guild.fetch_channel(category_id)
        except discord.NotFound as exc:
            raise ValueError(
                f"La {category_label} configurata (ID `{category_id}`) non esiste. "
                f"Crea manualmente la categoria e aggiorna `{setting}` nel file `.env`."
            ) from exc

    if not isinstance(category, discord.CategoryChannel):
        raise ValueError(
            f"`{setting}` deve riferirsi a una categoria esistente."
        )
    if category.guild.id != guild.id:
        raise ValueError(
            f"La {category_label} configurata deve appartenere a questo server."
        )
    return category
