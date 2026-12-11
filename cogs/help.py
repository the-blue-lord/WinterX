import discord
from discord import app_commands
from discord.ext import commands

from help_pages import PAGE
from help_pages.page import HelpPage, get_help_page, iter_help_pages


def _format_path(path: tuple[str, ...]) -> str:
    return "/" + " ".join(path)


def build_help_embed(path: tuple[str, ...]) -> discord.Embed:
    page = get_help_page(path)
    if page is None:
        raise ValueError(f"Unknown help page: {' '.join(path)}")

    title = "WinterX | Guida" if not path else f"Guida: {_format_path(path)}"
    embed = discord.Embed(
        title=title,
        description=f"{page.description.rstrip()}\n\u200b",
        color=0x3498DB,
    )
    embed.add_field(
        name="Comando",
        value=f"`{page.usage}`" if page.usage else "—",
        inline=False,
    )
    embed.add_field(
        name="Opzioni e campi",
        value=(
            "\n".join(
                f"• **{name}:** {description}"
                for name, description in page.options
            )
            if page.options
            else "Nessuna opzione o campo aggiuntivo."
        )
        + "\n\u200b",
        inline=False,
    )
    embed.add_field(
        name="Informazioni",
        value=(page.details or "Nessuna informazione aggiuntiva.") + "\n\u200b",
        inline=False,
    )
    embed.add_field(
        name="Aree disponibili",
        value=(
            "\n".join(
                f"• `{_format_path(path + (child.name,))}` — {child.description}"
                for child in page.children
            )
            if page.children
            else "Nessun sottocomando o area aggiuntiva."
        ),
        inline=False,
    )
    embed.set_footer(text="Usa il menu o i pulsanti per navigare nella guida.")
    return embed


class HelpSelect(discord.ui.Select):
    def __init__(self, path: tuple[str, ...], page: HelpPage):
        options = [
            discord.SelectOption(
                label=child.name,
                description=child.description[:100],
                value=" ".join(path + (child.name,)),
            )
            for child in page.children
        ]
        super().__init__(
            placeholder="Scegli un'area o un sottocomando",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        view = self.view
        if not isinstance(view, HelpView):
            return
        path = tuple(self.values[0].split())
        await view.show_page(interaction, path)


class HelpView(discord.ui.View):
    def __init__(
        self,
        path: tuple[str, ...] = (),
        user_id: int | None = None,
        fork_to_ephemeral: bool = False,
    ):
        super().__init__(timeout=300)
        self.path = path
        self.user_id = user_id
        self.fork_to_ephemeral = fork_to_ephemeral
        self._build_controls()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.user_id is None or interaction.user.id == self.user_id:
            return True
        await interaction.response.send_message(
            "Questa navigazione della guida appartiene a un altro utente.",
            ephemeral=True,
        )
        return False

    def _build_controls(self):
        self.clear_items()
        page = get_help_page(self.path)
        if page is None:
            raise ValueError(f"Unknown help page: {' '.join(self.path)}")
        if page.children:
            self.add_item(HelpSelect(self.path, page))

        siblings: tuple[HelpPage, ...] = ()
        current_index = 0
        if self.path:
            parent = get_help_page(self.path[:-1])
            if parent is not None:
                siblings = parent.children
                current_index = next(
                    (
                        index
                        for index, sibling in enumerate(siblings)
                        if sibling.name == self.path[-1]
                    ),
                    0,
                )

        previous_path = None
        next_path = None
        if siblings:
            if current_index > 0:
                previous_path = self.path[:-1] + (
                    siblings[current_index - 1].name,
                )
            if current_index + 1 < len(siblings):
                next_path = self.path[:-1] + (
                    siblings[current_index + 1].name,
                )

        previous = discord.ui.Button(
            label=(
                f"⬅️ {_format_path(previous_path)}"
                if previous_path is not None
                else "⬅️ Nessun precedente"
            ),
            style=discord.ButtonStyle.secondary,
            disabled=previous_path is None,
            row=1,
        )
        previous.callback = self._button_callback(previous_path)
        self.add_item(previous)

        up_path = self.path[:-1] if self.path else None
        up = discord.ui.Button(
            label=f"⬆️ {_format_path(up_path) if up_path else '/help'}",
            style=discord.ButtonStyle.primary,
            disabled=up_path is None,
            row=1,
        )
        up.callback = self._button_callback(up_path)
        self.add_item(up)

        following = discord.ui.Button(
            label=(
                f"➡️ {_format_path(next_path)}"
                if next_path is not None
                else "➡️ Nessun successivo"
            ),
            style=discord.ButtonStyle.secondary,
            disabled=next_path is None,
            row=1,
        )
        following.callback = self._button_callback(next_path)
        self.add_item(following)

    def _button_callback(self, path: tuple[str, ...] | None):
        async def callback(interaction: discord.Interaction):
            if path is not None:
                await self.show_page(interaction, path)

        return callback

    async def show_page(
        self,
        interaction: discord.Interaction,
        path: tuple[str, ...],
    ):
        if get_help_page(path) is None:
            await interaction.response.send_message(
                "Questa pagina della guida non esiste.",
                ephemeral=True,
            )
            return
        if self.fork_to_ephemeral:
            await interaction.response.send_message(
                embed=build_help_embed(path),
                view=HelpView(path, interaction.user.id),
                ephemeral=True,
            )
            return

        self.path = path
        self._build_controls()
        await interaction.response.edit_message(
            embed=build_help_embed(path),
            view=self,
        )


class HelpCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="help", description="Mostra la guida interattiva del bot")
    @app_commands.describe(
        command="Vai direttamente a un comando, ad esempio 'monitor aggiungi'",
    )
    async def help_command(
        self,
        interaction: discord.Interaction,
        command: str | None = None,
    ):
        path = tuple(command.strip().lstrip("/").split()) if command else ()
        if get_help_page(path) is None:
            await interaction.response.send_message(
                "Non ho trovato quella pagina. Scegli un comando dall'autocomplete.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=build_help_embed(path),
            view=HelpView(path, interaction.user.id),
            ephemeral=True,
        )

    @help_command.autocomplete("command")
    async def help_command_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        query = current.casefold().strip().lstrip("/")
        choices = []
        for path, _page in iter_help_pages(PAGE):
            value = " ".join(path)
            display = _format_path(path)
            if query and query not in value.casefold():
                continue
            choices.append(
                app_commands.Choice(name=display[:100], value=value[:100])
            )
            if len(choices) == 25:
                break
        return choices
