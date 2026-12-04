import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from core import channel_config


class ChannelConfigTests(unittest.IsolatedAsyncioTestCase):
    def test_unconfigured_channel_requests_manual_creation(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "Crea manualmente il canale"):
                channel_config.get_channel_id("COMMAND_CHANNEL_ID")

    async def test_uses_existing_channel_without_creating_one(self):
        guild = MagicMock(spec=discord.Guild)
        guild.id = 456
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 123
        channel.guild.id = guild.id
        guild.get_channel.return_value = channel

        with patch(
            "core.channel_config.get_channel_id",
            return_value=123,
        ):
            result = await channel_config.get_configured_text_channel(
                guild,
                "COMMAND_CHANNEL_ID",
                "canale comandi",
            )

        self.assertIs(result, channel)
        guild.get_channel.assert_called_once_with(123)
        guild.fetch_channel.assert_not_awaited()
        guild.create_text_channel.assert_not_called()

    async def test_uses_existing_category_without_creating_one(self):
        guild = MagicMock(spec=discord.Guild)
        guild.id = 456
        category = MagicMock(spec=discord.CategoryChannel)
        category.id = 123
        category.guild.id = guild.id
        guild.get_channel.return_value = category

        with patch(
            "core.channel_config.get_channel_id",
            return_value=123,
        ):
            result = await channel_config.get_configured_category(
                guild,
                "MONITOR_PARENT_CHANNEL_ID",
                "categoria dei monitor",
            )

        self.assertIs(result, category)
        guild.get_channel.assert_called_once_with(123)
        guild.fetch_channel.assert_not_awaited()

    async def test_rejects_text_channel_for_category_setting(self):
        guild = MagicMock(spec=discord.Guild)
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 123
        guild.get_channel.return_value = channel

        with patch(
            "core.channel_config.get_channel_id",
            return_value=123,
        ):
            with self.assertRaisesRegex(ValueError, "deve riferirsi a una categoria"):
                await channel_config.get_configured_category(
                    guild,
                    "MONITOR_PARENT_CHANNEL_ID",
                    "categoria dei monitor",
                )


if __name__ == "__main__":
    unittest.main()
