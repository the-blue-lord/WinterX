import discord
from discord import ui
import logging
import os

import aiomysql
from core.database import (
    get_links_by_user,
    get_monitors_by_user,
    get_user_autocop_token,
    save_user_autocop_token,
    set_link_autocop_selection,
    set_user_links_autocop,
)
from core.autocop import (
    decrypt_vinted_token,
    encrypt_vinted_token,
    get_user_autocop_plan,
)
from core.vinted_client import VintedClient
from cogs.help import HelpView, build_help_embed

logger = logging.getLogger(__name__)


def monitor_channel_link_view(guild_id: int, channel_id: int) -> ui.View:
    view = ui.View()
    view.add_item(ui.Button(
        label="Apri canale monitor",
        style=discord.ButtonStyle.link,
        url=f"https://discord.com/channels/{guild_id}/{channel_id}",
    ))
    return view


def monitor_channel_confirmation_embed(
    name: str,
    channel_id: int,
    extra_info: str = None,
    warning: str = None,
    updated: bool = False,
) -> discord.Embed:
    embed = discord.Embed(
        title="✅ Monitor aggiornato" if updated else "✅ Monitor creato",
        description=(
            f"Il monitor **{name}** è pronto. Aggiungi uno o più link di ricerca "
            "per ricevere gli annunci in questo canale."
        ),
        color=0x57F287,
    )
    embed.add_field(name="Canale dedicato", value=f"<#{channel_id}>", inline=True)
    if extra_info:
        embed.add_field(name="Autocop", value=extra_info, inline=False)
    if warning:
        embed.add_field(name="Nota", value=warning.strip(), inline=False)
    embed.set_footer(text="WinterX • Monitor Vinted")
    return embed


def build_monitor_list_embed(monitors: list[dict]) -> discord.Embed:
    embed = discord.Embed(
        title="📋 I tuoi monitor",
        color=0x3498DB,
    )
    if not monitors:
        embed.description = "Non hai ancora creato monitor. Usa `/monitor aggiungi`."
        return embed

    for monitor in monitors:
        channel_mention = f"<#{monitor['channel_id']}>"
        embed.add_field(
            name=f"Monitor: {monitor['name']}",
            value=(
                f"Canale: {channel_mention}\n"
                f"Link di ricerca: {monitor.get('link_count', 0)}"
            ),
            inline=False,
        )
    return embed


async def _user_token_status(user_id: int) -> str:
    if not os.getenv("AUTOCOP_ENCRYPTION_KEY"):
        return "Chiave mancante: configura AUTOCOP_ENCRYPTION_KEY"
    try:
        encrypted_token = await get_user_autocop_token(user_id)
        if not encrypted_token:
            return "Non configurato"
        decrypt_vinted_token(encrypted_token)
    except (aiomysql.Error, RuntimeError):
        logger.exception("Could not load Vinted token status for user %s", user_id)
        return "Non disponibile: errore database"
    except ValueError:
        logger.exception("Could not read the encrypted Vinted token for user %s", user_id)
        return "Non leggibile: riconfigura il token"
    return "Configurato (validità non verificata)"


# --- MODAL PER COLLEGARE IL TOKEN VINTED PERSONALE ---
class TokenModal(ui.Modal, title="Imposta Autocop"):
    def __init__(
        self,
        initial_token: str | None = None,
        previous_token_unreadable: bool = False,
    ):
        super().__init__()
        self.token_input = ui.TextInput(
            label="Token Vinted personale",
            placeholder=(
                "Il token salvato non è leggibile: inseriscine uno nuovo."
                if previous_token_unreadable
                else "Incolla il tuo token Vinted"
            ),
            style=discord.TextStyle.paragraph,
            default=initial_token,
            required=True
        )
        self.add_item(self.token_input)

    async def on_submit(self, interaction: discord.Interaction):
        new_token = self.token_input.value.strip()
        if not new_token:
            await interaction.response.send_message(
                "Il token non può essere vuoto.", ephemeral=True
            )
            return

        try:
            encrypted_token = encrypt_vinted_token(new_token)
        except ValueError:
            await interaction.response.send_message(
                "Il token non è stato salvato: configura una chiave valida "
                "`AUTOCOP_ENCRYPTION_KEY` nel file `.env` e riavvia il bot.",
                ephemeral=True,
            )
            return

        try:
            await save_user_autocop_token(interaction.user.id, encrypted_token)
        except (aiomysql.Error, RuntimeError):
            logger.exception(
                "Could not save the encrypted Vinted token for user %s",
                interaction.user.id,
            )
            await interaction.response.send_message(
                "Non è stato possibile salvare il token nel database. "
                "Riprova più tardi o avvisa un amministratore.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            "Token salvato in modo cifrato per il tuo account. "
            "La sua validità non è stata verificata con Vinted.",
            ephemeral=True,
        )


async def open_autocop_settings_modal(interaction: discord.Interaction):
    if not os.getenv("AUTOCOP_ENCRYPTION_KEY"):
        await interaction.response.send_message(
            "Autocop non è configurabile: manca `AUTOCOP_ENCRYPTION_KEY` nel file `.env`.",
            ephemeral=True,
        )
        return

    try:
        encrypted_token = await get_user_autocop_token(interaction.user.id)
    except (aiomysql.Error, RuntimeError):
        logger.exception(
            "Could not load the saved Vinted token for user %s",
            interaction.user.id,
        )
        await interaction.response.send_message(
            "Non riesco a leggere le impostazioni Autocop dal database. Riprova più tardi.",
            ephemeral=True,
        )
        return

    initial_token = None
    previous_token_unreadable = False
    if encrypted_token:
        try:
            initial_token = decrypt_vinted_token(encrypted_token)
        except ValueError:
            logger.exception(
                "Could not decrypt the saved Vinted token for user %s",
                interaction.user.id,
            )
            previous_token_unreadable = True

    await interaction.response.send_modal(
        TokenModal(
            initial_token=initial_token,
            previous_token_unreadable=previous_token_unreadable,
        )
    )


# --- PANNELLO 1: ACCOUNT VINTED ---
class VintedAccountView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="I Miei Account", style=discord.ButtonStyle.primary, emoji="👤", custom_id="dash_my_accounts")
    async def my_accounts_btn(self, interaction: discord.Interaction, button: ui.Button):
        token_status = await _user_token_status(interaction.user.id)
        try:
            plan = await get_user_autocop_plan(interaction.user.id)
        except (aiomysql.Error, RuntimeError):
            logger.exception(
                "Could not load Autocop plan for user %s",
                interaction.user.id,
            )
            await interaction.response.send_message(
                "Non riesco a leggere il tuo piano Autocop dal database. Riprova più tardi.",
                ephemeral=True,
            )
            return

        msg = (
            f"**Il tuo Account Vinted:**\n"
            f"• **Token personale**: {token_status}\n"
            f"• **Piano Autocop**: {plan.name}\n"
            "• **Pagamento e consegna**: da verificare manualmente nel checkout Vinted\n"
            f"• **Limiti giornalieri**: {plan.daily_actions} tentativi / "
            f"{plan.daily_budget:.2f}€ per il tuo account"
        )
        await interaction.response.send_message(msg, ephemeral=True)

    @ui.button(label="+ Collega Account", style=discord.ButtonStyle.success, emoji="➕", custom_id="dash_add_token")
    async def add_token_btn(self, interaction: discord.Interaction, button: ui.Button):
        await open_autocop_settings_modal(interaction)

    @ui.button(label="Spedizione", style=discord.ButtonStyle.secondary, emoji="📦", custom_id="dash_delivery")
    async def delivery_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "📦 **Impostazioni di Spedizione:**\n"
            "Il bot non imposta né verifica la spedizione. Controlla l'indirizzo e il metodo "
            "di consegna nel checkout Vinted prima di completare manualmente l'acquisto.",
            ephemeral=True
        )

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="dash_acc_help")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "❓ **Guida Account Vinted:**\n"
            "Il token è usato per i tentativi di checkout Autocop. "
            "Il bot non conferma prenotazioni, non invia offerte e non esegue pagamenti.",
            ephemeral=True
        )


# --- PANNELLO 2: FILTRI ---
class FiltersPanelView(ui.View):
    def __init__(self, vinted_client: VintedClient):
        super().__init__(timeout=None)
        self.vinted_client = vinted_client

    @ui.button(label="Aggiungi monitor", style=discord.ButtonStyle.success, emoji="📡", custom_id="dash_new_monitor")
    async def new_monitor_btn(self, interaction: discord.Interaction, button: ui.Button):
        from core.monitor_views import NewMonitorModal

        await interaction.response.send_modal(NewMonitorModal())

    @ui.button(label="Aggiungi link", style=discord.ButtonStyle.success, emoji="🔗", custom_id="dash_new_link")
    async def new_link_btn(self, interaction: discord.Interaction, button: ui.Button):
        from core.monitor_views import prompt_for_link_monitor

        await prompt_for_link_monitor(interaction, self.vinted_client)

    @ui.button(label="I miei monitor", style=discord.ButtonStyle.primary, emoji="📋", custom_id="dash_list_monitors")
    async def list_monitors_btn(self, interaction: discord.Interaction, button: ui.Button):
        monitors = await get_monitors_by_user(interaction.user.id)
        await interaction.response.send_message(
            embed=build_monitor_list_embed(monitors),
            ephemeral=True,
        )

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="dash_filt_help")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            embed=build_help_embed(()),
            view=HelpView(fork_to_ephemeral=True),
            ephemeral=False,
        )


# --- PANNELLO 3: AUTOCOP ENTRY PANEL ---
class AutocopLaunchView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="Configura Autocop", style=discord.ButtonStyle.primary, emoji="💎", custom_id="autocop_launch_config")
    async def configure_btn(self, interaction: discord.Interaction, button: ui.Button):
        links = await get_links_by_user(interaction.user.id)
        active_count = sum(1 for link in links if link["autocop_enabled"])
        token_status = await _user_token_status(interaction.user.id)
        token_configured = token_status.startswith("Configurato")

        if not links:
            status_text = "ℹ️ **Non hai ancora aggiunto link di ricerca.**"
        elif not token_configured:
            status_text = f"🔒 **Autocop non pronto: token {token_status.lower()}.**"
        elif not active_count:
            status_text = "⏸️ **Autocop disattivato sui tuoi link.** Seleziona quelli da abilitare."
        else:
            status_text = (
                "⚠️ **Tentativi live attivi sui link selezionati.** "
                "Il bot non paga e Vinted non conferma la prenotazione."
            )

        embed = discord.Embed(
            title="💎 Il Mio Autocop",
            description=(
                f"{status_text}\n\n"
                "Seleziona qui sotto i tuoi link. Gli altri utenti possono modificare "
                "solo i propri.\n\n"
                f"• **Link selezionati**: {active_count} di {len(links)} in Autocop\n\n"
                "🛒 **Cosa fa:**\n"
                "Quando tutte le protezioni sono abilitate, prova a richiedere il checkout "
                "per un annuncio corrispondente usando il tuo token personale. "
                "Non invia pagamenti. Verifica manualmente l'esito su Vinted."
            ),
            color=0xf1c40f if token_configured and active_count else 0x2b2d31
        )
        await interaction.response.send_message(
            embed=embed,
            view=AutocopPanelView(links),
            ephemeral=True,
        )

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="autocop_help_btn")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "❓ **Guida Autocop:**\n"
            "L'Autocop può inviare un tentativo di checkout, ma non garantisce che l'articolo venga riservato. "
            "Verifica l'esito su Vinted e completa il pagamento manualmente.",
            ephemeral=True
        )


# --- PANNELLO 3: AUTOCOP ---
class AutocopFilterSelect(ui.Select):
    def __init__(self, links):
        options = []
        for link in links[:25]:
            desc = f"Monitor: {link['monitor_name']}"[:100]
            default = bool(link["autocop_enabled"])
            options.append(discord.SelectOption(
                label=link["name"],
                value=str(link["id"]),
                description=desc,
                default=default,
                emoji="⚡" if default else "👕"
            ))

        if not options:
            options.append(discord.SelectOption(label="Nessun filtro disponibile", value="none"))

        super().__init__(
            placeholder="Seleziona i link su cui attivare l'Autocop...",
            min_values=0,
            max_values=len(options) if options and options[0].value != "none" else 1,
            options=options,
            custom_id="autocop_select_filters"
        )

    async def callback(self, interaction: discord.Interaction):
        visible_ids = {
            int(option.value) for option in self.options if option.value != "none"
        }
        selected_ids = {
            int(value) for value in self.values if value != "none"
        } & visible_ids
        await set_link_autocop_selection(
            interaction.user.id,
            list(visible_ids),
            list(selected_ids),
        )
        selected_names = [
            option.label for option in self.options if option.value in self.values
        ]

        await interaction.response.send_message(
            f"✅ **Link Autocop aggiornati!**\n"
            f"Link selezionati per i tentativi di checkout: "
            f"`{', '.join(selected_names) if selected_names else 'Nessuno'}`",
            ephemeral=True
        )


class AutocopPanelView(ui.View):
    def __init__(self, links):
        super().__init__(timeout=None)

        if links:
            self.add_item(AutocopFilterSelect(links))

    @ui.button(label="Seleziona Tutti", style=discord.ButtonStyle.secondary, emoji="☑️", custom_id="autocop_tick_all")
    async def tick_all_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_user_links_autocop(interaction.user.id, True)
        await interaction.response.send_message(
            "✅ Autocop selezionato per tutti i tuoi link.",
            ephemeral=True,
        )

    @ui.button(label="Deseleziona Tutti", style=discord.ButtonStyle.secondary, emoji="✖️", custom_id="autocop_untick_all")
    async def untick_all_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_user_links_autocop(interaction.user.id, False)
        await interaction.response.send_message(
            "✖️ Autocop disattivato per tutti i tuoi link.",
            ephemeral=True,
        )
