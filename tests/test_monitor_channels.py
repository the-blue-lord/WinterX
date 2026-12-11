import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from core.monitor_channels import (
    _find_monitor_channel,
    announce_monitor_channel,
    build_monitor_channel_embed,
    ensure_monitor_channel,
    migrate_monitor_channels,
)


class MonitorChannelTests(unittest.IsolatedAsyncioTestCase):
    def test_finds_monitor_channel_in_category(self):
        category = MagicMock(spec=discord.CategoryChannel)
        channel = MagicMock(spec=discord.TextChannel)
        channel.name = "monitor"
        category.text_channels = [channel]

        result = _find_monitor_channel(category, "monitor")

        self.assertIs(result, channel)

    async def test_reuses_existing_channel_in_configured_category(self):
        category = MagicMock(spec=discord.CategoryChannel)
        category.id = 123
        category.guild.id = 456

        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 789
        channel.category_id = category.id
        channel.name = "monitor"
        category.text_channels = [channel]

        with patch.dict(os.environ, {"MONITOR_PARENT_CHANNEL_ID": "123"}):
            with patch(
                "core.monitor_channels._get_channel",
                new=AsyncMock(side_effect=[category, channel]),
            ):
                result, created = await ensure_monitor_channel(
                    client=object(),
                    monitor_name="monitor",
                    guild_id=456,
                    current_channel_id=channel.id,
                )

        self.assertIs(result, channel)
        self.assertFalse(created)
        category.create_text_channel.assert_not_awaited()

    async def test_creates_text_channel_in_configured_category(self):
        category = MagicMock(spec=discord.CategoryChannel)
        category.id = 123
        category.guild.id = 456
        category.text_channels = []
        created_channel = MagicMock(spec=discord.TextChannel)
        category.create_text_channel = AsyncMock(return_value=created_channel)

        with patch.dict(os.environ, {"MONITOR_PARENT_CHANNEL_ID": "123"}):
            with patch(
                "core.monitor_channels._get_channel",
                new=AsyncMock(return_value=category),
            ):
                result, created = await ensure_monitor_channel(
                    client=object(),
                    monitor_name="monitor",
                    guild_id=456,
                )

        self.assertIs(result, created_channel)
        self.assertTrue(created)
        category.create_text_channel.assert_awaited_once_with(
            name="monitor",
            reason="Vinted monitor: monitor",
        )

    async def test_channel_announcement_mentions_owner_and_describes_empty_monitor(self):
        channel = MagicMock(spec=discord.TextChannel)
        channel.send = AsyncMock()

        await announce_monitor_channel(
            channel,
            {
                "name": "ralph-lauren",
                "user_id": 321,
            },
        )

        channel.send.assert_awaited_once()
        message = channel.send.await_args.kwargs
        self.assertEqual(message["content"], "<@321>")
        self.assertEqual(message["embed"].title, "📡 Monitor: ralph-lauren")
        self.assertEqual(
            message["embed"].fields[0].value,
            "Ancora nessun link. Usa `/link aggiungi` per configurare una ricerca.",
        )
        self.assertIn("più link", message["embed"].description)

    def test_monitor_embed_prompts_for_a_link(self):
        embed = build_monitor_channel_embed({"name": "monitor"})

        self.assertEqual(len(embed.fields), 1)
        self.assertIn("/link aggiungi", embed.fields[0].value)

    async def test_startup_migration_announces_new_channel(self):
        monitor = {
            "id": 1,
            "name": "monitor",
            "channel_id": 123,
            "user_id": 321,
        }
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 456

        with patch(
            "core.monitor_channels.get_all_monitors",
            new=AsyncMock(return_value=[monitor]),
        ):
            with patch(
                "core.monitor_channels.ensure_monitor_channel",
                new=AsyncMock(return_value=(channel, True)),
            ):
                with patch(
                    "core.monitor_channels.update_monitor_channel_id",
                    new=AsyncMock(return_value=True),
                ):
                    with patch(
                        "core.monitor_channels.announce_monitor_channel",
                        new=AsyncMock(),
                    ) as announce:
                        await migrate_monitor_channels(object())

        announce.assert_awaited_once_with(channel, monitor)


if __name__ == "__main__":
    unittest.main()
