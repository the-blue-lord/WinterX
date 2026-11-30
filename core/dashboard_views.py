import discord
from discord import ui
import os
import logging
from core.database import (
    get_all_monitors, get_setting, set_setting,
    set_monitor_autocop, set_all_monitors_autocop, add_monitor, mark_existing_items_as_seen
)
from core.vinted_client import VintedClient

logger = logging.getLogger(__name__)

# --- MODAL PER CREARE UN FILTRO ---
class NewFilterModal(ui.Modal, title="Crea un Nuovo Filtro Monitor"):
    def __init__(self, vinted_client: VintedClient):
        super().__init__()
        self.vinted_client = vinted_client

        self.name_input = ui.TextInput(
            label="Nome del Filtro (es. ralph-lauren)",
            placeholder="ralph-lauren",
            required=True,
            max_length=40
        )
        self.url_input = ui.TextInput(
            label="URL Ricerca Vinted (con i filtri impostati)",
            placeholder="https://www.vinted.it/catalog?...",
            required=True
        )
        self.max_price_input = ui.TextInput(
            label="Prezzo Massimo in € (opzionale)",
            placeholder="Es: 25.0",
            required=False,
            max_length=6
        )
        self.blacklist_input = ui.TextInput(
            label="Parole da Escludere (separate da virgola)",
            placeholder="Es: rotto,macchia,fake",
            required=False
        )

        self.add_item(self.name_input)
        self.add_item(self.url_input)
        self.add_item(self.max_price_input)
        self.add_item(self.blacklist_input)

    async def on_submit(self, interaction: discord.Interaction):
        name = self.name_input.value.strip().lower().replace(" ", "-")
        url = self.url_input.value.strip()
        max_p_str = self.max_price_input.value.strip()
        blacklist = self.blacklist_input.value.strip() or None

        max_p = float(max_p_str) if max_p_str else None

        if "vinted." not in url:
            await interaction.response.send_message("❌ Inserisci un link di ricerca Vinted valido.", ephemeral=True)
            return

        # Register monitor
        params = self.vinted_client.parse_vinted_url(url)
        initial_items = self.vinted_client.search_items(params)
        initial_ids = [it.get("id") for it in initial_items if it.get("id")]

        # Determine target channel
        clean_chan_name = f"👕-{name}"
        guild = interaction.guild
        cat = discord.utils.get(guild.categories, name="📦 | MONITORS") if guild else None
        if not cat and guild:
            cat = await guild.create_category("📦 | MONITORS")

        target_channel = discord.utils.get(guild.text_channels, name=clean_chan_name) if guild else None
        if not target_channel and guild and cat:
            target_channel = await guild.create_text_channel(name=clean_chan_name, category=cat)

        chan_id = target_channel.id if target_channel else interaction.channel_id

        m_id = await add_monitor(
            name=name,
            url=url,
            channel_id=chan_id,
            user_id=interaction.user.id,
            max_price=max_p,
            blacklisted_words=blacklist,
            check_interval=20
        )
        if initial_ids:
            await mark_existing_items_as_seen(initial_ids, monitor_id=m_id)

        await interaction.response.send_message(
            f"✅ **Filtro '{name}' creato con successo!**\n"
            f"• Gli avvisi arriveranno nei tuoi **Messaggi Privati (DM)**.\n"
            f"• Per abilitare l'Autocop per questo filtro, selezionalo nel pannello Autocop sottostante.",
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
        new_token = self.token_input.value.strip()
        os.environ["VINTED_TOKEN"] = new_token
        # Aggiorna anche il file .env
        env_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
        try:
            with open(env_path, "r") as f:
                content = f.read()
            import re
            content = re.sub(r"VINTED_TOKEN=.*", f"VINTED_TOKEN={new_token}", content)
            with open(env_path, "w") as f:
                f.write(content)
        except Exception as e:
            logger.error(f"Errore scrittura .env: {e}")

        await interaction.response.send_message("✅ Token Vinted aggiornato con successo!", ephemeral=True)


# --- PANNELLO 1: ACCOUNT VINTED ---
class VintedAccountView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="I Miei Account", style=discord.ButtonStyle.primary, emoji="👤", custom_id="dash_my_accounts")
    async def my_accounts_btn(self, interaction: discord.Interaction, button: ui.Button):
        token = os.getenv("VINTED_TOKEN")
        has_token = bool(token and len(token) > 20)
        dry_run = os.getenv("DRY_RUN", "true").lower() == "true"
        status = "🟢 Connesso (Token attivo)" if has_token else "🔴 Non connesso"
        mode = "🛡️ Dry-Run / Test (Nessun addebito)" if dry_run else "⚡ Reale (Attivo)"

        msg = (
            f"**I tuoi Account Vinted:**\n"
            f"• **Account Collegato**: `niccolo.barnabei` ({status})\n"
            f"• **Paese**: Italia (vinted.it)\n"
            f"• **Modalità di Acquisto**: {mode}\n"
            f"• **Metodo di Consegna**: A domicilio (Predefinito Vinted)\n"
            f"• **Budget Max Giornaliero**: {os.getenv('MAX_DAILY_BUDGET', '100.0')}€"
        )
        await interaction.response.send_message(msg, ephemeral=True)

    @ui.button(label="+ Collega Account", style=discord.ButtonStyle.success, emoji="➕", custom_id="dash_add_token")
    async def add_token_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_modal(TokenModal())

    @ui.button(label="Spedizione", style=discord.ButtonStyle.secondary, emoji="📦", custom_id="dash_delivery")
    async def delivery_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "📦 **Impostazioni di Spedizione:**\n"
            "Il bot usa l'indirizzo di spedizione predefinito configurato sul tuo account Vinted (a domicilio o punto di ritiro InPost / FermoPoint).\n"
            "Puoi modificarlo direttamente nelle impostazioni del tuo profilo su Vinted.",
            ephemeral=True
        )

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="dash_acc_help")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "❓ **Guida Account Vinted:**\n"
            "Collega il tuo token di sessione Vinted per permettere al bot di eseguire il lock automatico (15 min) e le offerte in 1-click.",
            ephemeral=True
        )


# --- PANNELLO 2: FILTRI ---
class FiltersPanelView(ui.View):
    def __init__(self, vinted_client: VintedClient):
        super().__init__(timeout=None)
        self.vinted_client = vinted_client

    @ui.button(label="+ Nuovo Filtro", style=discord.ButtonStyle.success, emoji="➕", custom_id="dash_new_filter")
    async def new_filter_btn(self, interaction: discord.Interaction, button: ui.Button):
        modal = NewFilterModal(self.vinted_client)
        await interaction.response.send_modal(modal)

    @ui.button(label="I Miei Filtri", style=discord.ButtonStyle.primary, emoji="📋", custom_id="dash_list_filters")
    async def list_filters_btn(self, interaction: discord.Interaction, button: ui.Button):
        monitors = await get_all_monitors()
        if not monitors:
            await interaction.response.send_message("Nessun filtro creato finora. Clicca su `+ Nuovo Filtro` per aggiungerne uno!", ephemeral=True)
            return

        lines = []
        for m in monitors:
            ac_icon = "⚡ Autocop ATTIVO" if m["autocop_enabled"] else "👁️ Solo Notifica"
            price_limit = f"Max: {m['max_price']}€" if m['max_price'] else "Nessun limite"
            lines.append(f"• **{m['name']}** [{ac_icon}] — {price_limit} | Check: {m['check_interval']}s")

        await interaction.response.send_message(
            f"**I tuoi Filtri Salvati ({len(monitors)}):**\n" + "\n".join(lines),
            ephemeral=True
        )

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="dash_filt_help")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "❓ **Guida Filtri:**\n"
            "Incolla qualsiasi link di ricerca da Vinted (con taglia, prezzo e marca già impostati). "
            "Tutti i nuovi annunci ti arriveranno istantaneamente nei Messaggi Privati (DM).",
            ephemeral=True
        )


# --- PANNELLO 3: AUTOCOP ENTRY PANEL ---
class AutocopLaunchView(ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @ui.button(label="Configura Autocop", style=discord.ButtonStyle.primary, emoji="💎", custom_id="autocop_launch_config")
    async def configure_btn(self, interaction: discord.Interaction, button: ui.Button):
        monitors = await get_all_monitors()
        is_global = (await get_setting("autocop_global", "0")) == "1"
        status_text = "🟢 **Attivo: i filtri selezionati bloccano l'annuncio in automatico.**" if is_global else "🔴 **Disabilitato: l'Autocop non effettua blocchi automatici.**"
        active_count = sum(1 for m in monitors if m["autocop_enabled"])

        embed = discord.Embed(
            title="💎 Il Mio Autocop",
            description=(
                f"{status_text}\n\n"
                "Seleziona dal menu sottostante i filtri su cui attivare l'Autocop.\n\n"
                f"• **Filtri selezionati**: {active_count} di {len(monitors)} in Autocop\n\n"
                "🛒 **Come acquista:**\n"
                "Non appena viene pubblicato un articolo per un filtro selezionato, viene bloccato in 100ms a tuo nome su Vinted (Lock 15 min). "
                "Ricevi il resoconto e il link di pagamento nei tuoi DM sotto l'avviso."
            ),
            color=0x2ecc71 if is_global else 0x2b2d31
        )
        await interaction.response.send_message(embed=embed, view=AutocopPanelView(monitors, is_global_enabled=is_global), ephemeral=True)

    @ui.button(label="Guida", style=discord.ButtonStyle.secondary, emoji="❓", custom_id="autocop_help_btn")
    async def help_btn(self, interaction: discord.Interaction, button: ui.Button):
        await interaction.response.send_message(
            "❓ **Guida Autocop:**\n"
            "L'Autocop blocca l'articolo in 100ms non appena viene pubblicato, riservandolo a tuo nome per 15 minuti su Vinted.",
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
                value=m["name"],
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
        selected = set(self.values)
        monitors = await get_all_monitors()
        for m in monitors:
            name = m["name"]
            enable = name in selected
            await set_monitor_autocop(name, enable)

        await interaction.response.send_message(
            f"✅ **Filtri Autocop Aggiornati!**\nFiltri attivi per acquisto automatico: `{', '.join(selected) if selected else 'Nessuno'}`",
            ephemeral=True
        )


class AutocopPanelView(ui.View):
    def __init__(self, monitors, is_global_enabled: bool = False):
        super().__init__(timeout=None)
        self.is_global_enabled = is_global_enabled

        # Add select menu if monitors exist
        if monitors:
            self.add_item(AutocopFilterSelect(monitors))

    @ui.button(label="Abilita Autocop", style=discord.ButtonStyle.success, emoji="▶", custom_id="autocop_enable_btn")
    async def enable_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_setting("autocop_global", "1")
        await interaction.response.send_message("🟢 **Autocop Generale ABILITATO!** Tutti i filtri contrassegnati eseguiranno l'acquisto automatico non appena rilevano un annuncio.", ephemeral=True)

    @ui.button(label="Disabilita Autocop", style=discord.ButtonStyle.danger, emoji="⏸", custom_id="autocop_disable_btn")
    async def disable_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_setting("autocop_global", "0")
        await interaction.response.send_message("🔴 **Autocop Generale DISABILITATO.** Il bot continuerà a mandarti gli avvisi nei DM ma non acquisterà in automatico.", ephemeral=True)

    @ui.button(label="Seleziona Tutti", style=discord.ButtonStyle.secondary, emoji="☑️", custom_id="autocop_tick_all")
    async def tick_all_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_all_monitors_autocop(True)
        await interaction.response.send_message("✅ Tutti i tuoi filtri sono stati contrassegnati per l'Autocop!", ephemeral=True)

    @ui.button(label="Deseleziona Tutti", style=discord.ButtonStyle.secondary, emoji="✖️", custom_id="autocop_untick_all")
    async def untick_all_btn(self, interaction: discord.Interaction, button: ui.Button):
        await set_all_monitors_autocop(False)
        await interaction.response.send_message("✖️ Tutti i filtri sono stati rimossi dall'Autocop.", ephemeral=True)
