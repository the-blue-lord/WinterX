import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord import app_commands

from cogs.commands import CommandsCog
from core.dashboard_views import (
    AutocopLaunchView,
    FiltersPanelView,
    NewFilterModal,
    VintedAccountView,
    build_monitor_list_embed,
    monitor_channel_confirmation_embed,
    monitor_channel_link_view,
)
from core.monitor_channels import build_monitor_channel_embed


class DashboardPanelTests(unittest.IsolatedAsyncioTestCase):
    def test_channel_link_view_points_to_the_monitor_channel(self):
        view = monitor_channel_link_view(guild_id=123, channel_id=456)

        self.assertEqual(len(view.children), 1)
        button = view.children[0]
        self.assertEqual(button.label, "Apri canale monitor")
        self.assertEqual(
            button.url,
            "https://discord.com/channels/123/456",
        )

    def test_monitor_confirmation_embed_includes_channel_and_optional_warning(self):
        embed = monitor_channel_confirmation_embed(
            "ralph-lauren",
            456,
            warning="  Specifiche non pubblicate.  ",
        )

        self.assertEqual(embed.title, "✅ Monitor creato")
        self.assertIn("ralph-lauren", embed.description)
        self.assertEqual(embed.fields[0].value, "<#456>")
        self.assertEqual(embed.fields[1].name, "Nota")
        self.assertEqual(embed.fields[1].value, "Specifiche non pubblicate.")

    def test_dashboard_and_monitor_commands_are_groups(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        commands_by_name = {
            command.name: command for command in cog.get_app_commands()
        }

        dashboard = commands_by_name["dashboard"]
        self.assertIsInstance(dashboard, app_commands.Group)
        self.assertEqual(
            {command.name for command in dashboard.commands},
            {"main", "monitor", "autocop"},
        )
        monitor = commands_by_name["monitor"]
        self.assertIsInstance(monitor, app_commands.Group)
        self.assertEqual(
            {command.name for command in monitor.commands},
            {"add", "remove", "list", "edit", "info", "dm"},
        )
        for command_name in ("remove", "edit", "info", "dm"):
            command = next(
                command for command in monitor.commands
                if command.name == command_name
            )
            channel_option = next(
                parameter for parameter in command.parameters
                if parameter.name == "channel"
            )
            self.assertTrue(channel_option.autocomplete)
        dm_command = next(
            command for command in monitor.commands if command.name == "dm"
        )
        enabled_option = next(
            parameter for parameter in dm_command.parameters
            if parameter.name == "enabled"
        )
        self.assertEqual(
            [(choice.name, choice.value) for choice in enabled_option.choices],
            [("Sì", "true"), ("No", "false")],
        )
        remove_command = next(
            command for command in monitor.commands if command.name == "remove"
        )
        self.assertEqual(
            [parameter.name for parameter in remove_command.parameters],
            ["channel"],
        )
        self.assertNotIn("add_link", commands_by_name)
        self.assertNotIn("list_monitors", commands_by_name)
        self.assertNotIn("remove_link", commands_by_name)

    async def test_monitor_add_command_opens_the_new_filter_modal(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.response.send_modal = AsyncMock()

        await CommandsCog.monitor_add.callback(cog, interaction)

        interaction.response.send_modal.assert_awaited_once()
        modal = interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, NewFilterModal)

    async def test_monitor_edit_opens_modal_prefilled_from_owned_channel(self):
        monitor = {
            "id": 55,
            "name": "ralph-lauren",
            "url": "https://www.vinted.it/catalog?search_text=ralph",
            "channel_id": 456,
            "min_price": 10.0,
            "max_price": 25.0,
            "blacklisted_words": "fake",
        }
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild = MagicMock(spec=discord.Guild)
        interaction.response.send_modal = AsyncMock()

        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=[monitor]),
        ):
            await CommandsCog.monitor_edit.callback(
                cog,
                interaction,
                channel="456",
            )

        interaction.response.send_modal.assert_awaited_once()
        modal = interaction.response.send_modal.await_args.args[0]
        self.assertIsInstance(modal, NewFilterModal)
        self.assertEqual(modal.title, "Modifica monitor")
        self.assertEqual(modal.name_input.default, "ralph-lauren")
        self.assertEqual(
            modal.url_input.default,
            "https://www.vinted.it/catalog?search_text=ralph",
        )
        self.assertEqual(modal.min_price_input.default, "10.00")
        self.assertEqual(modal.max_price_input.default, "25.00")
        self.assertEqual(modal.blacklist_input.default, "fake")

    async def test_monitor_info_shows_setup_embed_ephemerally(self):
        monitor = {
            "id": 55,
            "name": "ralph-lauren",
            "url": "https://www.vinted.it/catalog?search_text=ralph",
            "channel_id": 456,
            "user_id": 123,
            "check_interval": 20,
            "min_price": 10.0,
            "max_price": 25.0,
            "blacklisted_words": "fake",
            "whitelisted_words": "vintage",
            "autocop_enabled": 1,
        }
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild = MagicMock(spec=discord.Guild)
        interaction.response.send_message = AsyncMock()

        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=[monitor]),
        ) as query:
            await CommandsCog.monitor_info.callback(
                cog,
                interaction,
                channel="456",
            )

        query.assert_awaited_once_with(123)
        response = interaction.response.send_message.await_args
        self.assertEqual(
            response.kwargs["embed"].to_dict(),
            build_monitor_channel_embed(monitor).to_dict(),
        )
        self.assertTrue(response.kwargs["ephemeral"])

    def test_new_filter_modal_has_minimum_price_and_two_decimal_max_example(self):
        modal = NewFilterModal(MagicMock())

        self.assertEqual(len(modal.children), 5)
        self.assertEqual(modal.min_price_input.placeholder, "Es: 10.00")
        self.assertEqual(modal.max_price_input.placeholder, "Es: 25.00")

    async def test_new_filter_modal_saves_minimum_and_maximum_prices(self):
        vinted_client = MagicMock()
        vinted_client.parse_vinted_url.return_value = {}
        vinted_client.search_items.return_value = [
            {"id": 654},
            {"id": 700},
            {"id": 600},
        ]
        modal = NewFilterModal(vinted_client)
        modal.name_input._value = "ralph-lauren"
        modal.url_input._value = "https://www.vinted.it/catalog?search_text=ralph"
        modal.min_price_input._value = "10.00"
        modal.max_price_input._value = "25.00"
        modal.blacklist_input._value = "fake"

        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 456
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild.id = 789
        interaction.response.send_message = AsyncMock()

        with patch(
            "core.dashboard_views.get_monitor_by_name",
            new=AsyncMock(return_value=None),
        ):
            with patch(
                "core.dashboard_views.ensure_monitor_channel",
                new=AsyncMock(return_value=(channel, False)),
            ):
                with patch(
                    "core.dashboard_views.add_monitor",
                    new=AsyncMock(return_value=1),
                ) as add_monitor:
                    await modal.on_submit(interaction)

        add_monitor.assert_awaited_once_with(
            name="ralph-lauren",
            url="https://www.vinted.it/catalog?search_text=ralph",
            channel_id=456,
            user_id=123,
            min_price=10.0,
            max_price=25.0,
            blacklisted_words="fake",
            check_interval=20,
            last_seen_item_id=700,
        )
        self.assertEqual(
            vinted_client.search_items.call_args.args[0],
            {"order": "newest_first", "per_page": 15},
        )

    async def test_edit_modal_updates_existing_monitor_and_preserves_other_settings(self):
        monitor = {
            "id": 55,
            "user_id": 123,
            "name": "ralph-lauren",
            "url": "https://www.vinted.it/catalog?search_text=ralph",
            "channel_id": 456,
            "min_price": 10.0,
            "max_price": 25.0,
            "blacklisted_words": "fake",
            "whitelisted_words": "vintage",
            "check_interval": 35,
            "autocop_enabled": 1,
        }
        vinted_client = MagicMock()
        vinted_client.parse_vinted_url.return_value = {}
        vinted_client.search_items.return_value = [
            {"id": 987},
            {"id": 1200},
            {"id": 900},
        ]
        modal = NewFilterModal(vinted_client, monitor=monitor)
        modal.name_input._value = "ralph-lauren-vintage"
        modal.url_input._value = "https://www.vinted.it/catalog?search_text=vintage"
        modal.min_price_input._value = "12.00"
        modal.max_price_input._value = "30.00"
        modal.blacklist_input._value = "damaged"
        channel = MagicMock(spec=discord.TextChannel)
        channel.id = 456
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild.id = 789
        interaction.client = MagicMock()
        interaction.response.send_message = AsyncMock()

        with patch(
            "core.dashboard_views.get_monitors_by_user",
            new=AsyncMock(return_value=[monitor]),
        ):
            with patch(
                "core.dashboard_views.get_monitor_by_name",
                new=AsyncMock(return_value=None),
            ):
                with patch(
                    "core.dashboard_views.ensure_monitor_channel",
                    new=AsyncMock(return_value=(channel, False)),
                ):
                    with patch(
                        "core.dashboard_views.update_monitor",
                        new=AsyncMock(return_value=True),
                    ) as update:
                        with patch(
                            "core.dashboard_views.add_monitor",
                            new=AsyncMock(),
                        ) as add:
                            await modal.on_submit(interaction)

        update.assert_awaited_once_with(
            monitor_id=55,
            user_id=123,
            name="ralph-lauren-vintage",
            url="https://www.vinted.it/catalog?search_text=vintage",
            channel_id=456,
            min_price=12.0,
            max_price=30.0,
            blacklisted_words="damaged",
            last_seen_item_id=1200,
        )
        add.assert_not_awaited()
        response = interaction.response.send_message.await_args.kwargs
        self.assertEqual(response["embed"].title, "✅ Monitor aggiornato")
        self.assertTrue(response["ephemeral"])

    async def test_monitor_autocomplete_shows_only_owned_monitor_names(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild.get_channel.return_value.name = "discord-channel-name"
        monitors = [
            {"name": "ralph-lauren", "channel_id": 456},
            {"name": "vintage", "channel_id": 789},
        ]

        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=monitors),
        ) as query:
            remove_choices = await cog.monitor_remove_channel_autocomplete(
                interaction,
                "ralph",
            )
            edit_choices = await cog.monitor_edit_channel_autocomplete(
                interaction,
                "ralph",
            )
            info_choices = await cog.monitor_info_channel_autocomplete(
                interaction,
                "ralph",
            )
            dm_choices = await cog.monitor_dm_channel_autocomplete(
                interaction,
                "ralph",
            )

        self.assertEqual(query.await_count, 4)
        query.assert_awaited_with(123)
        for choices in (remove_choices, edit_choices, info_choices, dm_choices):
            self.assertEqual(len(choices), 1)
            self.assertEqual(choices[0].name, "ralph-lauren")
            self.assertEqual(choices[0].value, "456")
            self.assertNotIn("discord-channel-name", choices[0].name)

    async def test_monitor_remove_uses_selected_owned_channel(self):
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild = MagicMock(spec=discord.Guild)
        interaction.response.send_message = AsyncMock()
        channel = MagicMock(spec=discord.TextChannel)
        channel.delete = AsyncMock()
        interaction.guild.get_channel.return_value = channel
        monitors = [
            {"name": "ralph-lauren", "channel_id": 456},
            {"name": "other-user-monitor", "channel_id": 789},
        ]

        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=monitors[:1]),
        ) as query:
            with patch(
                "cogs.commands.delete_monitor",
                new=AsyncMock(),
            ) as delete:
                await CommandsCog.monitor_remove.callback(
                    cog,
                    interaction,
                    channel="456",
                )

        query.assert_awaited_once_with(123)
        channel.delete.assert_awaited_once_with(
            reason="Eliminazione monitor Vinted"
        )
        delete.assert_awaited_once_with("ralph-lauren")
        response = interaction.response.send_message.await_args
        self.assertIn("ralph-lauren", response.args[0])
        self.assertIn("canale è stato eliminato", response.args[0])
        self.assertTrue(response.kwargs["ephemeral"])

    async def test_monitor_dm_command_sets_enabled_and_disabled_choices(self):
        monitor = {"id": 55, "name": "ralph-lauren", "channel_id": 456}
        cog = CommandsCog(MagicMock(), MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.guild = MagicMock(spec=discord.Guild)
        interaction.response.send_message = AsyncMock()
        choices = (
            app_commands.Choice(name="Sì", value="true"),
            app_commands.Choice(name="No", value="false"),
        )

        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=[monitor]),
        ):
            with patch(
                "cogs.commands.set_monitor_dm_enabled",
                new=AsyncMock(return_value=True),
            ) as update_dm:
                for choice in choices:
                    await CommandsCog.monitor_dm.callback(
                        cog,
                        interaction,
                        channel="456",
                        enabled=choice,
                    )

        self.assertEqual(
            [call.args for call in update_dm.await_args_list],
            [(55, 123, True), (55, 123, False)],
        )
        self.assertEqual(
            len(interaction.response.send_message.await_args_list),
            len(choices),
        )
        for response in interaction.response.send_message.await_args_list:
            self.assertTrue(response.kwargs["ephemeral"])

    async def test_monitor_list_and_my_filters_share_the_same_owner_scoped_embed(self):
        monitors = [
            {
                "name": "ralph-lauren",
                "channel_id": 456,
                "is_active": 1,
                "check_interval": 20,
                "min_price": None,
                "max_price": 25,
                "whitelisted_words": "vintage",
                "blacklisted_words": "fake",
            }
        ]
        user_id = 123

        command_interaction = MagicMock(spec=discord.Interaction)
        command_interaction.user.id = user_id
        command_interaction.response.send_message = AsyncMock()
        cog = CommandsCog(MagicMock(), MagicMock())
        with patch(
            "cogs.commands.get_monitors_by_user",
            new=AsyncMock(return_value=monitors),
        ) as command_query:
            await CommandsCog.monitor_list.callback(cog, command_interaction)

        command_query.assert_awaited_once_with(user_id)
        command_interaction.response.send_message.assert_awaited_once()
        command_embed = (
            command_interaction.response.send_message.await_args.kwargs["embed"]
        )

        view = FiltersPanelView(MagicMock())
        button = next(
            child for child in view.children if child.custom_id == "dash_list_filters"
        )
        button_interaction = MagicMock(spec=discord.Interaction)
        button_interaction.user.id = user_id
        button_interaction.response.send_message = AsyncMock()
        with patch(
            "core.dashboard_views.get_monitors_by_user",
            new=AsyncMock(return_value=monitors),
        ) as button_query:
            await button.callback(button_interaction)

        button_query.assert_awaited_once_with(user_id)
        button_interaction.response.send_message.assert_awaited_once()
        button_embed = (
            button_interaction.response.send_message.await_args.kwargs["embed"]
        )
        self.assertEqual(command_embed.to_dict(), button_embed.to_dict())
        self.assertTrue(
            command_interaction.response.send_message.await_args.kwargs["ephemeral"]
        )
        self.assertTrue(
            button_interaction.response.send_message.await_args.kwargs["ephemeral"]
        )

    def test_monitor_list_embed_has_an_empty_state(self):
        embed = build_monitor_list_embed([])

        self.assertEqual(embed.title, "📋 Monitor Vinted Attivi")
        self.assertIn("/monitor add", embed.description)
        self.assertEqual(embed.fields, [])

    def test_monitor_list_embed_shows_only_monitor_and_channel_names(self):
        embed = build_monitor_list_embed(
            [
                {
                    "name": "ralph-lauren",
                    "channel_id": 456,
                    "is_active": 1,
                    "check_interval": 20,
                    "min_price": 10.0,
                    "max_price": 25.0,
                    "whitelisted_words": "vintage",
                    "blacklisted_words": "fake",
                }
            ]
        )

        self.assertEqual(len(embed.fields), 1)
        self.assertEqual(embed.fields[0].name, "Monitor: ralph-lauren")
        self.assertEqual(embed.fields[0].value, "Canale: <#456>")

    async def test_each_panel_posts_only_to_the_invoking_channel(self):
        cases = (
            ("main", "👤 V. 1 Monitor - Account Vinted", VintedAccountView),
            ("monitor", "📋 V. 1 Monitor - Filtri", FiltersPanelView),
            ("autocop", "V. 1 Monitor - Autocop", AutocopLaunchView),
        )
        cog = CommandsCog(MagicMock(), MagicMock())

        for panel, expected_title, expected_view in cases:
            with self.subTest(panel=panel):
                channel = MagicMock(spec=discord.abc.Messageable)
                channel.send = AsyncMock()

                await cog._render_dashboard(channel, panel)

                channel.send.assert_awaited_once()
                sent = channel.send.await_args.kwargs
                self.assertEqual(sent["embed"].title, expected_title)
                self.assertIsInstance(sent["view"], expected_view)


if __name__ == "__main__":
    unittest.main()
