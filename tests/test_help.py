import unittest
from unittest.mock import AsyncMock, MagicMock

import discord

from cogs.commands import CommandsCog
from cogs.help import HelpCog, HelpView, build_help_embed
from help_pages import PAGE
from help_pages.page import get_help_page, iter_help_pages


class HelpCommandTests(unittest.IsolatedAsyncioTestCase):
    def test_help_is_registered_with_command_path_autocomplete(self):
        cog = HelpCog(MagicMock())
        command = next(
            command
            for command in cog.get_app_commands()
            if command.name == "help"
        )

        self.assertEqual(len(command.parameters), 1)
        self.assertEqual(command.parameters[0].name, "command")
        self.assertTrue(command.parameters[0].autocomplete)

    def test_help_tree_matches_monitor_subcommands(self):
        commands = CommandsCog(MagicMock(), MagicMock())
        monitor = next(
            command
            for command in commands.get_app_commands()
            if command.name == "monitor"
        )
        help_monitor = get_help_page(("monitor",))

        self.assertEqual(
            {child.name for child in help_monitor.children},
            {command.name for command in monitor.commands},
        )

    def test_help_tree_matches_autocop_subcommands(self):
        commands = CommandsCog(MagicMock(), MagicMock())
        autocop = next(
            command
            for command in commands.get_app_commands()
            if command.name == "autocop"
        )
        help_autocop = get_help_page(("autocop",))

        self.assertEqual(
            {child.name for child in help_autocop.children},
            {command.name for command in autocop.commands},
        )

    def test_help_tree_matches_link_subcommands(self):
        commands = CommandsCog(MagicMock(), MagicMock())
        link = next(
            command
            for command in commands.get_app_commands()
            if command.name == "link"
        )
        help_link = get_help_page(("link",))

        self.assertEqual(
            {child.name for child in help_link.children},
            {command.name for command in link.commands},
        )

    def test_all_help_menu_descriptions_fit_one_line(self):
        for path, page in iter_help_pages(PAGE):
            for child in page.children:
                with self.subTest(path=path, option=child.name):
                    self.assertLessEqual(len(child.description), 40)

    def test_root_and_monitor_embeds_include_child_summaries(self):
        root_embed = build_help_embed(())
        monitor_embed = build_help_embed(("monitor",))
        add_embed = build_help_embed(("link", "aggiungi"))

        self.assertEqual(
            [field.name for field in add_embed.fields],
            [
                "Comando",
                "Opzioni e campi",
                "Informazioni",
                "Aree disponibili",
            ],
        )
        self.assertTrue(add_embed.description.endswith("\n\u200b"))
        self.assertTrue(add_embed.fields[1].value.endswith("\n\u200b"))
        self.assertTrue(add_embed.fields[2].value.endswith("\n\u200b"))
        self.assertIn("Vinted", root_embed.description)
        root_details = next(
            field.value for field in root_embed.fields
            if field.name == "Informazioni"
        )
        self.assertIn("dashboard", root_details)
        self.assertIn("Autocop", root_details)
        self.assertIn("/monitor", root_embed.fields[-1].value)
        self.assertIn("/link", root_embed.fields[-1].value)
        self.assertIn("/autocop", root_embed.fields[-1].value)
        autocop_embed = build_help_embed(("autocop",))
        self.assertIn("/autocop imposta", autocop_embed.fields[-1].value)
        self.assertEqual(
            build_help_embed(("autocop", "imposta")).title,
            "Guida: /autocop imposta",
        )
        self.assertIn("/monitor aggiungi", monitor_embed.fields[-1].value)
        self.assertIn("/monitor rimuovi", monitor_embed.fields[-1].value)
        add_options = next(
            field.value for field in add_embed.fields
            if field.name == "Opzioni e campi"
        )
        self.assertIn("Prezzi", add_options)
        self.assertIn("Monitor", add_options)
        self.assertIn("Parole da escludere", add_options)
        self.assertNotIn("cursore", add_embed.description.lower())
        add_information = next(
            field.value for field in add_embed.fields
            if field.name == "Informazioni"
        )
        self.assertNotIn("cursore", add_information.lower())

    def test_leaf_help_pages_keep_all_fields_including_empty_sections(self):
        embed = build_help_embed(("link", "elenco"))

        self.assertEqual(len(embed.fields), 4)
        self.assertEqual(embed.fields[1].value.splitlines()[0], "Nessuna opzione o campo aggiuntivo.")
        self.assertEqual(
            embed.fields[3].value.splitlines()[0],
            "Nessun sottocomando o area aggiuntiva.",
        )

    async def test_help_command_can_open_a_deep_link(self):
        cog = HelpCog(MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 42
        interaction.response.send_message = AsyncMock()

        await cog.help_command.callback(cog, interaction, "monitor aggiungi")

        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertEqual(kwargs["embed"].title, "Guida: /monitor aggiungi")
        self.assertEqual(kwargs["view"].path, ("monitor", "aggiungi"))
        self.assertTrue(kwargs["ephemeral"])

    async def test_select_and_sibling_button_navigate_help_pages(self):
        view = HelpView(("monitor",), user_id=42)
        select = next(
            child
            for child in view.children
            if isinstance(child, discord.ui.Select)
        )
        self.assertEqual(
            [option.value for option in select.options],
            ["monitor aggiungi", "monitor rimuovi"],
        )
        self.assertTrue(
            all(len(option.description) <= 40 for option in select.options)
        )
        select._values = ["monitor aggiungi"]
        interaction = MagicMock(spec=discord.Interaction)
        interaction.response.edit_message = AsyncMock()

        await select.callback(interaction)

        self.assertEqual(view.path, ("monitor", "aggiungi"))
        interaction.response.edit_message.assert_awaited_once()

        next_button = next(
            child
            for child in view.children
            if isinstance(child, discord.ui.Button)
            and child.label == "➡️ /monitor rimuovi"
        )
        await next_button.callback(interaction)

        self.assertEqual(view.path, ("monitor", "rimuovi"))
        self.assertEqual(interaction.response.edit_message.await_count, 2)
        self.assertIn(
            "⬅️ /monitor aggiungi",
            [child.label for child in view.children if isinstance(child, discord.ui.Button)],
        )
        self.assertIn(
            "⬆️ /monitor",
            [child.label for child in view.children if isinstance(child, discord.ui.Button)],
        )

    async def test_public_help_navigation_forks_to_private_message(self):
        public_view = HelpView(fork_to_ephemeral=True)
        public_select = next(
            child
            for child in public_view.children
            if isinstance(child, discord.ui.Select)
        )
        public_select._values = ["monitor"]
        first_interaction = MagicMock(spec=discord.Interaction)
        first_interaction.user.id = 42
        first_interaction.response.send_message = AsyncMock()
        first_interaction.response.edit_message = AsyncMock()

        await public_select.callback(first_interaction)

        first_response = first_interaction.response.send_message.await_args.kwargs
        private_view = first_response["view"]
        self.assertTrue(first_response["ephemeral"])
        self.assertEqual(first_response["embed"].title, "Guida: /monitor")
        self.assertEqual(public_view.path, ())
        self.assertEqual(private_view.path, ("monitor",))
        self.assertEqual(private_view.user_id, 42)
        self.assertFalse(private_view.fork_to_ephemeral)
        first_interaction.response.edit_message.assert_not_called()

        private_select = next(
            child
            for child in private_view.children
            if isinstance(child, discord.ui.Select)
        )
        private_select._values = ["monitor aggiungi"]
        next_interaction = MagicMock(spec=discord.Interaction)
        next_interaction.response.edit_message = AsyncMock()

        await private_select.callback(next_interaction)

        next_interaction.response.edit_message.assert_awaited_once()
        self.assertEqual(private_view.path, ("monitor", "aggiungi"))

    async def test_autocomplete_lists_slash_command_paths(self):
        cog = HelpCog(MagicMock())
        interaction = MagicMock(spec=discord.Interaction)
        choices = await cog.help_command_autocomplete(interaction, "monitor")

        self.assertGreater(len(choices), 0)
        self.assertTrue(all(choice.value.startswith("monitor") for choice in choices))
        self.assertEqual(len(list(iter_help_pages(PAGE))), 13)
