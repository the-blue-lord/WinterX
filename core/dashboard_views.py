import discord
from discord import ui
import math
import os
import logging
from core.database import (
    get_monitor_by_name,
    get_monitors_by_user,
    set_monitor_autocop_selection,
    set_user_monitors_autocop,
    add_monitor,
    update_monitor,
)
from core.autocop import get_autocop_admin_ids
from core.monitor_channels import announce_monitor_channel, ensure_monitor_channel
from core.vinted_client import VintedClient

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
            f"Il monitor **{name}** è attivo. I nuovi annunci verranno pubblicati "
            "nel canale dedicato. Puoi attivare o disattivare le notifiche DM "
            "con `/monitor dm`."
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
        title="📋 Monitor Vinted Attivi",
        color=0x3498DB,
    )
    if not monitors:
        embed.description = "Nessun monitor attivo al momento. Usa `/monitor add` per crearne uno!"
        return embed

    for monitor in monitors:
        channel_mention = f"<#{monitor['channel_id']}>"
        embed.add_field(
            name=f"Monitor: {monitor['name']}",
            value=f"Canale: {channel_mention}",
            inline=False,
        )
    return embed


async def _require_autocop_admin(interaction: discord.Interaction) -> bool:
    try:
        admin_ids = get_autocop_admin_ids()
    except ValueError as exc:
        logger.error("Invalid Autocop admin configuration: %s", exc)
        await interaction.response.send_message(
            "Vinted-token updates are unavailable because their admin configuration is invalid.",
            ephemeral=True,
        )
        return False

    if not admin_ids:
        await interaction.response.send_message(
            "Vinted-token updates are locked. Configure AUTOCOP_ADMIN_IDS first.",
            ephemeral=True,
        )
        return False
    if interaction.user.id not in admin_ids:
        await interaction.response.send_message(
            "You are not authorized to change the shared Vinted token.",
            ephemeral=True,
        )
        return False
    return True


# --- MODAL PER CREARE O MODIFICARE UN FILTRO ---
class NewFilterModal(ui.Modal, title="Crea un Nuovo Filtro Monitor"):
    def __init__(
        self,
        vinted_client: VintedClient,
        monitor: dict = None,
    ):
        super().__init__(
            title="Modifica monitor" if monitor else "Crea un Nuovo Filtro Monitor"
        )
        self.vinted_client = vinted_client
        self.monitor = monitor

        self.name_input = ui.TextInput(
            label="Nome del Filtro (es. ralph-lauren)",
            placeholder="ralph-lauren",
            default=monitor["name"] if monitor else None,
            required=True,
            max_length=40
        )
        self.url_input = ui.TextInput(
            label="URL Ricerca Vinted (con i filtri impostati)",
            placeholder="https://www.vinted.it/catalog?...",
            default=monitor["url"] if monitor else None,
            required=True
        )
        self.min_price_input = ui.TextInput(
            label="Prezzo Minimo in € (opzionale)",
            placeholder="Es: 10.00",
            default=(
                f"{monitor['min_price']:.2f}"
                if monitor and monitor.get("min_price") is not None
                else None
            ),
            required=False,
            max_length=6
        )
        self.max_price_input = ui.TextInput(
            label="Prezzo Massimo in € (opzionale)",
            placeholder="Es: 25.00",
            default=(
                f"{monitor['max_price']:.2f}"
                if monitor and monitor.get("max_price") is not None
                else None
            ),
            required=False,
            max_length=6
        )
        self.blacklist_input = ui.TextInput(
            label="Parole da Escludere (separate da virgola)",
            placeholder="Es: rotto,macchia,fake",
            default=monitor.get("blacklisted_words") if monitor else None,
            required=False
        )

        self.add_item(self.name_input)
        self.add_item(self.url_input)
        self.add_item(self.min_price_input)
        self.add_item(self.max_price_input)
        self.add_item(self.blacklist_input)

    async def on_submit(self, interaction: discord.Interaction):
        name = self.name_input.value.strip().lower().replace(" ", "-")
        url = self.url_input.value.strip()
        min_p_str = self.min_price_input.value.strip()
        max_p_str = self.max_price_input.value.strip()
        blacklist = self.blacklist_input.value.strip() or None
        current_monitor = None
        if self.monitor:
            owned_monitors = await get_monitors_by_user(interaction.user.id)
            current_monitor = next(
                (
                    monitor for monitor in owned_monitors
                    if monitor["id"] == self.monitor["id"]
                ),
                None,
            )
            if current_monitor is None:
                await interaction.response.send_message(
                    "Il monitor non esiste più o non appartiene al tuo account.",
                    ephemeral=True,
                )
                return

        existing_monitor = await get_monitor_by_name(name)
        name_conflict = (
            existing_monitor is not None
            and (
                (
                    current_monitor is not None
                    and existing_monitor["id"] != current_monitor["id"]
                )
                or (
                    current_monitor is None
                    and existing_monitor["user_id"] != interaction.user.id
                )
            )
        )
        if name_conflict:
            await interaction.response.send_message(
                "Questo nome di monitor è già in uso. Scegline un altro.",
                ephemeral=True,
            )
            return

        try:
            min_p = float(min_p_str) if min_p_str else None
            max_p = float(max_p_str) if max_p_str else None
        except ValueError:
            await interaction.response.send_message(
                "I prezzi devono essere numeri validi, ad esempio `25.00`.",
                ephemeral=True,
            )
            return

        prices = (price for price in (min_p, max_p) if price is not None)
        if any(not math.isfinite(price) or price < 0 for price in prices):
            await interaction.response.send_message(
                "I prezzi devono essere numeri finiti e non negativi.",
                ephemeral=True,
            )
            return
        if min_p is not None and max_p is not None and min_p > max_p:
            await interaction.response.send_message(
                "Il prezzo minimo non può essere maggiore del prezzo massimo.",
                ephemeral=True,
            )
            return

        if "vinted." not in url:
            await interaction.response.send_message("❌ Inserisci un link di ricerca Vinted valido.", ephemeral=True)
            return

        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "La creazione di un monitor è disponibile solo in un server.",
                ephemeral=True,
            )
            return

        # Register monitor
        params = self.vinted_client.parse_vinted_url(url)
        params["order"] = "newest_first"
        params["per_page"] = 15
        initial_items = self.vinted_client.search_items(params)
        initial_last_seen_item_id = max(
            (
                int(item["id"])
                for item in initial_items
                if item.get("id") is not None
            ),
            default=None,
        )
        channel_monitor = current_monitor or existing_monitor

        try:
            channel, channel_created = await ensure_monitor_channel(
                interaction.client,
                name,
                guild_id=guild.id,
                current_channel_id=(
                    channel_monitor["channel_id"] if channel_monitor else None
                ),
            )
        except discord.Forbidden:
            logger.exception("Bot cannot create or access monitor channels")
            await interaction.response.send_message(
                "Non posso creare o accedere al canale monitor. "
                "Controlla **Visualizzare canali**, **Gestire canali**, **Inviare messaggi** "
                "e **Incorporare link**.",
                ephemeral=True,
            )
            return
        except (discord.HTTPException, TypeError, ValueError):
            logger.exception("Could not prepare the monitor channel")
            await interaction.response.send_message(
                "Non riesco a preparare il canale monitor nella categoria configurata. "
                "Verifica `MONITOR_PARENT_CHANNEL_ID` in `.env` e i permessi "
                "**Visualizzare canali**, **Gestire canali**, **Inviare messaggi** "
                "e **Incorporare link**.",
                ephemeral=True,
            )
            return

        try:
            if current_monitor:
                updated = await update_monitor(
                    monitor_id=current_monitor["id"],
                    user_id=interaction.user.id,
                    name=name,
                    url=url,
                    channel_id=channel.id,
                    min_price=min_p,
                    max_price=max_p,
                    blacklisted_words=blacklist,
                    last_seen_item_id=initial_last_seen_item_id,
                )
                if not updated:
                    await interaction.response.send_message(
                        "Il monitor non esiste più o non appartiene al tuo account.",
                        ephemeral=True,
                    )
                    return
            else:
                await add_monitor(
                    name=name,
                    url=url,
                    channel_id=channel.id,
                    user_id=interaction.user.id,
                    min_price=min_p,
                    max_price=max_p,
                    blacklisted_words=blacklist,
                    check_interval=20,
                    last_seen_item_id=initial_last_seen_item_id,
                )
        except ValueError:
            await interaction.response.send_message(
                "Questo nome di monitor è già in uso.",
                ephemeral=True,
            )
            return
        announcement_warning = ""
        if channel_created:
            try:
                await announce_monitor_channel(
                    channel,
                    {
                        "name": name,
                        "url": url,
                        "user_id": interaction.user.id,
                        "check_interval": (
                            current_monitor.get("check_interval", 20)
                            if current_monitor
                            else 20
                        ),
                        "min_price": min_p,
                        "max_price": max_p,
                        "whitelisted_words": (
                            current_monitor.get("whitelisted_words")
                            if current_monitor
                            else None
                        ),
                        "blacklisted_words": blacklist,
                        "autocop_enabled": (
                            current_monitor.get("autocop_enabled", False)
                            if current_monitor
                            else False
                        ),
                        "dm_enabled": (
                            channel_monitor.get("dm_enabled", False)
                            if channel_monitor
                            else False
                        ),
                    },
                )
            except discord.HTTPException:
                logger.exception("Could not post monitor details in channel %s", channel.id)
                announcement_warning = (
                    "\n⚠️ Il canale è stato creato, ma non ho potuto pubblicare le specifiche. "
                    "Verifica i permessi **Inviare messaggi** e **Incorporare link**."
                )

        await interaction.response.send_message(
            embed=monitor_channel_confirmation_embed(
                name,
                channel.id,
                extra_info=(
                    None
                    if current_monitor
                    else "Per abilitarlo, seleziona questo monitor nel pannello Autocop."
                ),
                warning=announcement_warning or None,
                updated=current_monitor is not None,
            ),
            view=monitor_channel_link_view(guild.id, channel.id),
            ephemeral=True
        )


# --- MODAL PER AGGIORNARE IL TOKEN VINTED ---
class TokenModal(ui.Modal, title="Collega Token Account Vinted"):
    def __init__(self):
        super().__init__()
        self.token_input = ui.TextInput(
            label="Incolla il tuo Token Vinted (JWT / Resell Vault)",
            style=discord.TextStyle.paragraph,
            required=True
        )
        self.add_item(self.token_input)

    async def on_submit(self, interaction: discord.Interaction):
        if not await _require_autocop_admin(interaction):
            return

        new_token = self.token_input.value.strip()
        if not new_token:
            await interaction.response.send_message(
                "Il token non può essere vuoto.", ephemeral=True
            )
            return

        os.environ["VINTED_TOKEN"] = new_token
        env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
        try:
            import re

            with open(env_path, "r", encoding="utf-8") as env_file:
                content = env_file.read()
            line = f"VINTED_TOKEN={new_token}"
            content, replacements = re.subn(
                r"(?m)^VINTED_TOKEN\s*=.*$",
                lambda _: line,
                content,
            )
            if not replacements:
                if content and not content.endswith("\n"):
                    content += "\n"
                content += line + "\n"
            with open(env_path, "w", encoding="utf-8") as env_file:
                env_file.write(content)
        except OSError:
            logger.exception("Could not persist the Vinted token in .env")
            await interaction.response.send_message(
                "Token caricato per questa sessione, ma non salvato in .env. "
                "Controlla i log prima di riavviare il bot.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "Token salvato in .env. La sua validità non è stata verificata con Vinted.",
            ephemeral=True,
        )


# --- PANNELLO 1: ACCOUNT VINTED ---
class VintedAccountView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="I Miei Account", style=discord.ButtonStyle.primary, emoji="👤", custom_id="dash_my_accounts")
    async def my_accounts_btn(self, interaction: discord.Interaction, button: ui.Button):
        token = os.getenv("VINTED_TOKEN")
        token_status = (
            "🟡 Configurato, validità non verificata"
            if token
            else "🔴 Non configurato"
        )

        msg = (
            f"**I tuoi Account Vinted:**\n"
            f"• **Token**: {token_status}\n"
            "• **Autocop**: tentativi live per i soli monitor che abiliti\n"
            "• **Pagamento e consegna**: da verificare manualmente nel checkout Vinted\n"
            f"• **Limiti tentativi giornalieri**: "
            f"{os.getenv('MAX_DAILY_ACTIONS', '5')} tentativi / "
            f"{os.getenv('MAX_DAILY_BUDGET', '100.00')}€"
        )
        await interaction.response.send_message(msg, ephemeral=True)

    @ui.button(label="+ Collega Account", style=discord.ButtonStyle.success, emoji="➕", custom_id="dash_add_token")
    async def add_token_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not await _require_autocop_admin(interaction):
            return
        await interaction.response.send_modal(TokenModal())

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

    @ui.button(label="Nuovo Filtro", style=discord.ButtonStyle.success, emoji="➕", custom_id="dash_new_filter")
    async def new_filter_btn(self, interaction: discord.Interaction, button: ui.Button):
        modal = NewFilterModal(self.vinted_client)
        await interaction.response.send_modal(modal)

    @ui.button(label="I Miei Filtri", style=discord.ButtonStyle.primary, emoji="📋", custom_id="dash_list_filters")
    async def list_filters_btn(self, interaction: discord.Interaction, button: ui.Button):
        monitors = await get_monitors_by_user(interaction.user.id)
        await interaction.response.send_message(
            embed=build_monitor_list_embed(monitors),
            ephemeral=True,
        )

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="dash_filt_help")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "❓ **Guida Filtri:**\n"
            "Incolla qualsiasi link di ricerca da Vinted (con taglia, prezzo e marca già impostati). "
            "I nuovi annunci verranno pubblicati nel canale del monitor. "
            "Puoi attivare i DM con `/monitor dm`.",
            ephemeral=True
        )


# --- PANNELLO 3: AUTOCOP ENTRY PANEL ---
class AutocopLaunchView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="Configura Autocop", style=discord.ButtonStyle.primary, emoji="💎", custom_id="autocop_launch_config")
    async def configure_btn(self, interaction: discord.Interaction, button: ui.Button):
        monitors = await get_monitors_by_user(interaction.user.id)
        active_count = sum(1 for m in monitors if m["autocop_enabled"])
        token_configured = bool(os.getenv("VINTED_TOKEN"))

        if not monitors:
            status_text = "ℹ️ **Non hai ancora creato monitor.**"
        elif not token_configured:
            status_text = "🔒 **Bloccato: il bot non ha un token Vinted configurato.**"
        elif not active_count:
            status_text = "⏸️ **Autocop disattivato sui tuoi monitor.** Seleziona quelli da abilitare."
        else:
            status_text = (
                "⚠️ **Tentativi live attivi sui tuoi monitor selezionati.** "
                "Il bot non paga e Vinted non conferma la prenotazione."
            )

        embed = discord.Embed(
            title="💎 Il Mio Autocop",
            description=(
                f"{status_text}\n\n"
                "Seleziona qui sotto i tuoi monitor. Gli altri utenti possono modificare "
                "solo i propri.\n\n"
                f"• **Filtri selezionati**: {active_count} di {len(monitors)} in Autocop\n\n"
                "🛒 **Cosa fa:**\n"
                "Quando tutte le protezioni sono abilitate, prova a richiedere il checkout "
                "per un annuncio corrispondente. Il token Vinted è condiviso dal bot; "
                "non invia pagamenti. Verifica manualmente l'esito su Vinted."
            ),
            color=0xf1c40f if token_configured and active_count else 0x2b2d31
        )
        await interaction.response.send_message(
            embed=embed,
            view=AutocopPanelView(monitors),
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
    def __init__(self, monitors):
        options = []
        for m in monitors[:25]:
            desc = f"Max: {m['max_price']}€" if m["max_price"] else "Nessun limite prezzo"
            default = bool(m["autocop_enabled"])
            options.append(discord.SelectOption(
                label=m["name"],
                value=str(m["id"]),
                description=desc,
                default=default,
                emoji="⚡" if default else "👕"
            ))

        if not options:
            options.append(discord.SelectOption(label="Nessun filtro disponibile", value="none"))

        super().__init__(
            placeholder="Seleziona i filtri su cui attivare l'Autocop...",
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
        await set_monitor_autocop_selection(
            interaction.user.id,
            list(visible_ids),
            list(selected_ids),
        )
        selected_names = [
            option.label for option in self.options if option.value in self.values
        ]

        await interaction.response.send_message(
            f"✅ **Filtri Autocop aggiornati!**\n"
            f"Filtri selezionati per i tentativi di checkout: "
            f"`{', '.join(selected_names) if selected_names else 'Nessuno'}`",
            ephemeral=True
        )


class AutocopPanelView(ui.View):
    def __init__(self, monitors):
        super().__init__(timeout=None)

        # Add select menu if monitors exist
        if monitors:
            self.add_item(AutocopFilterSelect(monitors))

    @ui.button(label="Seleziona Tutti", style=discord.ButtonStyle.secondary, emoji="☑️", custom_id="autocop_tick_all")
    async def tick_all_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_user_monitors_autocop(interaction.user.id, True)
        await interaction.response.send_message(
            "✅ Autocop selezionato per tutti i tuoi monitor.",
            ephemeral=True,
        )

    @ui.button(label="Deseleziona Tutti", style=discord.ButtonStyle.secondary, emoji="✖️", custom_id="autocop_untick_all")
    async def untick_all_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_user_monitors_autocop(interaction.user.id, False)
        await interaction.response.send_message(
            "✖️ Autocop disattivato per tutti i tuoi monitor.",
            ephemeral=True,
        )
