import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord import app_commands

from cogs.commands import CommandsCog
from core.dashboard_views import FiltersPanelView, build_monitor_list_embed
from core.monitor_views import (
    LinkDetailsLaunchView,
    LinkMonitorSelectModal,
    NewLinkModal,
    NewMonitorModal,
)


class DashboardPanelTests(unittest.IsolatedAsyncioTestCase):
    def test_monitor_and_link_command_groups_match_the_new_hierarchy(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        commands_by_name = {
            command.name: command for command in cog.get_app_commands()
        }

        monitor = commands_by_name["monitor"]
        self.assertIsInstance(monitor, app_commands.Group)
        self.assertEqual(
            {command.name for command in monitor.commands},
            {"aggiungi", "rimuovi"},
        )

        link = commands_by_name["link"]
        self.assertIsInstance(link, app_commands.Group)
        self.assertEqual(
            {command.name for command in link.commands},
            {
                "aggiungi",
                "elenco",
                "rimuovi",
                "modifica",
                "informazioni",
                "dm",
                "autocop",
            },
        )
        self.assertEqual(
            {command.name for command in commands_by_name["autocop"].commands},
            {"imposta"},
        )

    async def test_monitor_add_opens_name_modal(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.response.send_modal = AsyncMock()

        await CommandsCog.monitor_aggiungi.callback(cog, interaction)

        modal = interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, NewMonitorModal)
        self.assertEqual(modal.name_input.label, "Nome del monitor")

    async def test_link_add_first_opens_monitor_selection_modal(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 42
        interaction.guild.id = 77
        interaction.response.send_modal = AsyncMock()
        monitors = [
            {
                "id": 8,
                "name": "Sneakers",
                "link_count": 0,
            }
        ]

        with patch(
            "core.monitor_views.get_monitors_by_user",
            new=AsyncMock(return_value=monitors),
        ) as get_monitors:
            await CommandsCog.link_aggiungi.callback(cog, interaction)

        get_monitors.assert_awaited_once_with(42, 77)
        modal = interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, LinkMonitorSelectModal)
        self.assertEqual(modal.monitor_select.options[0].label, "Sneakers")
        self.assertEqual(modal.monitor_select.options[0].value, "8")
        self.assertEqual(
            modal.to_dict()["components"][0]["component"]["type"],
            discord.ComponentType.string_select.value,
        )

    async def test_monitor_selection_opens_link_search_modal(self):
        modal = LinkMonitorSelectModal(
            monitors=[{"id": 8, "name": "Sneakers", "link_count": 0}],
            vinted_client=MagicMock(),
            user_id=42,
        )
        modal.monitor_select._values = ["8"]
        selection_interaction = MagicMock(spec=discord.Interaction)
        selection_interaction.user.id = 42
        selection_interaction.response.send_message = AsyncMock()
        monitor = {"id": 8, "name": "Sneakers", "channel_id": 88}

        with patch(
            "core.monitor_views.get_monitor_by_id",
            new=AsyncMock(return_value=monitor),
        ) as get_monitor:
            await modal.on_submit(selection_interaction)

            response = selection_interaction.response.send_message.await_args.kwargs
            self.assertTrue(response["ephemeral"])
            launch_view = response["view"]
            self.assertIsInstance(launch_view, LinkDetailsLaunchView)
            button = launch_view.children[0]
            self.assertEqual(button.label, "Configura link")

            details_interaction = MagicMock(spec=discord.Interaction)
            details_interaction.user.id = 42
            details_interaction.response.send_modal = AsyncMock()
            await button.callback(details_interaction)

        get_monitor.assert_awaited_with(8, 42)
        link_modal = details_interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(link_modal, NewLinkModal)
        self.assertEqual(link_modal.monitor, monitor)

    async def test_monitor_removal_deletes_channel_and_monitor_record(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.guild.id = 77
        interaction.user.id = 42
        interaction.response.send_message = AsyncMock()
        target = {
            "id": 8,
            "name": "Sneakers",
            "channel_id": 88,
            "guild_id": 77,
        }
        channel = MagicMock(spec=discord.TextChannel)
        channel.delete = AsyncMock()
        interaction.guild.get_channel.return_value = channel

        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=[target]),
        ):
            with patch(
                "cogs.commands.delete_monitor",
                new=AsyncMock(return_value=True),
            ) as delete_monitor:
                await CommandsCog.monitor_rimuovi.callback(
                    cog,
                    interaction,
                    monitor="8",
                )

        channel.delete.assert_awaited_once()
        delete_monitor.assert_awaited_once_with(8, 42)
        self.assertTrue(
            interaction.response.send_message.await_args.kwargs["ephemeral"]
        )

    def test_monitor_list_includes_associated_link_count(self):
        embed = build_monitor_list_embed(
            [
                {
                    "name": "Sneakers",
                    "channel_id": 88,
                    "link_count": 3,
                }
            ]
        )

        self.assertEqual(embed.title, "📋 I tuoi monitor")
        self.assertIn("Link di ricerca: 3", embed.fields[0].value)

    def test_dashboard_monitor_panel_has_both_creation_buttons(self):
        view = FiltersPanelView(MagicMock())
        labels = {button.label for button in view.children}

        self.assertIn("Aggiungi monitor", labels)
        self.assertIn("Aggiungi link", labels)
        self.assertIn("I miei monitor", labels)


if __name__ == "__main__":
    unittest.main()
