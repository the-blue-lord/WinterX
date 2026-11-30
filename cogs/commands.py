import discord
from discord import app_commands
from discord.ext import commands
import os
import logging
from core.database import (
    add_monitor, get_all_monitors, delete_monitor, mark_existing_items_as_seen,
    get_setting, set_setting, set_monitor_autocop
)
from core.vinted_client import VintedClient
from core.dashboard_views import VintedAccountView, FiltersPanelView, AutocopLaunchView, AutocopPanelView

logger = logging.getLogger(__name__)

class CommandsCog(commands.Cog):
    def __init__(self, bot: commands.Bot, vinted_client: VintedClient):
        self.bot = bot
        self.vinted_client = vinted_client

    @commands.command(name="test")
    async def prefix_test(self, ctx):
        await self._run_test(ctx.author, ctx.channel)

    @app_commands.command(name="test", description="Invia subito un annuncio di prova nei tuoi DM e nel canale")
    async def slash_test(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self._run_test(interaction.user, interaction.channel)
        await interaction.followup.send("✅ Annuncio di prova inviato nei tuoi Messaggi Privati (DM)!", ephemeral=True)

    async def _run_test(self, user: discord.User, channel: discord.TextChannel):
        monitors = await get_all_monitors()
        url = monitors[0]["url"] if monitors else "https://www.vinted.it/catalog?search_text=ralph+lauren&order=newest_first"
        m_name = monitors[0]["name"] if monitors else "Test Ralph Lauren"

        params = self.vinted_client.parse_vinted_url(url)
        items = self.vinted_client.search_items(params)
        if not items:
            await channel.send("❌ Impossibile recuperare annunci di test da Vinted al momento.")
            return

        item = items[0]
        formatted = self.vinted_client.format_item(item)
        
        monitor_cog = self.bot.get_cog("MonitorCog")
        if monitor_cog:
            m_data = {
                "name": m_name,
                "user_id": user.id,
                "channel_id": channel.id
            }
            await monitor_cog.send_alert(channel, m_data, formatted)

    @commands.command(name="dashboard")
    async def prefix_dashboard(self, ctx):
        await self._render_dashboard(ctx.guild, ctx.channel)

    @app_commands.command(name="dashboard", description="Crea e pubblica la Dashboard interattiva identica a Resell Vault")
    @app_commands.default_permissions(manage_channels=True)
    async def dashboard(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        ch = await self._render_dashboard(interaction.guild, interaction.channel)
        await interaction.followup.send(f"✅ Dashboard pubblicata nel canale {ch.mention if ch else ''}!", ephemeral=True)

    async def _render_dashboard(self, guild: discord.Guild, current_channel):
        if not guild:
            return None
        cat_name = os.getenv("DEFAULT_MONITOR_CATEGORY", "📦 | MONITORS")
        cat = discord.utils.get(guild.categories, name=cat_name)
        if not cat:
            cat = await guild.create_category(cat_name)

        dash_channel = discord.utils.get(guild.text_channels, name="v-dashboard-1", category=cat)
        if not dash_channel:
            dash_channel = await guild.create_text_channel(
                name="v-dashboard-1",
                category=cat,
                topic="Pannello di controllo Vinted: Account, Filtri e Autocop"
            )

        # 1. Panel 1: Vinted Accounts
        embed1 = discord.Embed(
            title="👤 V. 1 Monitor - Account Vinted",
            description=(
                "Collega il tuo account Vinted per acquistare in 1-click ed eseguire l'Autocop.\n\n"
                "• **Stato Account**: 🟢 Connesso (Token attivo)\n"
                "• **Autocop Delivery**: Indirizzo predefinito impostato su Vinted\n"
                "• **Sicurezza**: Protezione Dry-Run configurabile"
            ),
            color=0x3498db
        )
        await dash_channel.send(embed=embed1, view=VintedAccountView())

        # 2. Panel 2: Filters
        embed2 = discord.Embed(
            title="📋 V. 1 Monitor - Filtri",
            description=(
                "Crea i tuoi filtri e ricevi i nuovi annunci corrispondenti **direttamente nei tuoi Messaggi Privati (DM)**.\n\n"
                "• **Nuovo Filtro**: Incolla il link di ricerca Vinted e imposta prezzo e parole chiave.\n"
                "• **I Miei Filtri**: Visualizza o modifica i filtri salvati.\n\n"
                "*Assicurati di permettere i messaggi privati da questo server.*"
            ),
            color=0x2ecc71
        )
        await dash_channel.send(embed=embed2, view=FiltersPanelView(self.vinted_client))

        # 3. Panel 3: Autocop matching Resell Vault
        embed3 = discord.Embed(
            title="V. 1 Monitor - Autocop",
            description=(
                "Autocop automatically buys the listings that match your filters.\n\n"
                "• **Configure**: turn Autocop on or off, and choose the filters it acts on.\n\n"
                "It uses your Vinted accounts and delivery from the One-click buy panel."
            ),
            color=0x2b2d31
        )
        await dash_channel.send(embed=embed3, view=AutocopLaunchView())
        return dash_channel

    @app_commands.command(name="setup", description="Configura il server con la categoria dei monitor e il canale comandi")
    @app_commands.default_permissions(manage_channels=True)
    async def setup_server(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message("Questo comando può essere eseguito solo in un server.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        # 1. Create or find commands channel
        cmd_channel_name = os.getenv("COMMAND_CHANNEL_NAME", "🤖-commands")
        existing_cmd = discord.utils.get(guild.text_channels, name=cmd_channel_name)
        if not existing_cmd:
            existing_cmd = await guild.create_text_channel(
                name=cmd_channel_name,
                topic="Canale per impartire comandi al bot Vinted Vault"
            )
            # Send intro embed in commands channel
            embed = discord.Embed(
                title="🤖 Commands",
                description="Benvenuto nel centro di controllo di Vinted Vault!\nQuesto canale è dedicato esclusivamente alla gestione dei monitor e delle automazioni.",
                color=0x2b2d31
            )
            embed.add_field(
                name="📌 Come aggiungere un nuovo monitor con creazione automatica del canale:",
                value="Usa il comando `/add_link` indicando:\n"
                      "• **url**: Il link della tua ricerca su Vinted (con i filtri impostati)\n"
                      "• **name**: Il nome del canale dedicato (es. `ralph-lauren`)\n"
                      "• Opzioni extra: `min_price`, `max_price`, `whitelisted_words`, `blacklisted_words`",
                inline=False
            )
            await existing_cmd.send(embed=embed)

        # 2. Create default category for monitors if not present
        cat_name = os.getenv("DEFAULT_MONITOR_CATEGORY", "📦 | MONITORS")
        category = discord.utils.get(guild.categories, name=cat_name)
        if not category:
            category = await guild.create_category(cat_name)

        await interaction.followup.send(
            f"✅ Configurazione completata!\n"
            f"• Canale comandi: {existing_cmd.mention}\n"
            f"• Categoria monitor: **{category.name}**",
            ephemeral=True
        )

    @app_commands.command(name="add_link", description="Aggiungi una ricerca Vinted e crea in automatico un canale dedicato")
    @app_commands.describe(
        url="URL completo della ricerca su Vinted",
        name="Nome del canale da creare (es. ralph-lauren)",
        category="Nome della categoria in cui posizionare il canale (opzionale)",
        min_price="Prezzo minimo in € (opzionale)",
        max_price="Prezzo massimo in € (opzionale)",
        whitelisted_words="Parole obbligatorie separate da virgole (es. vintage,originale)",
        blacklisted_words="Parole da escludere separate da virgole (es. rotto,fake,box)",
        every="Intervallo di controllo in secondi (default: 30s)"
    )
    async def add_link(
        self,
        interaction: discord.Interaction,
        url: str,
        name: str,
        category: str = None,
        min_price: float = None,
        max_price: float = None,
        whitelisted_words: str = None,
        blacklisted_words: str = None,
        every: int = 30
    ):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message("Questo comando può essere eseguito solo in un server.", ephemeral=True)
            return

        if not ("vinted." in url):
            await interaction.response.send_message("❌ Inserisci un URL valido di Vinted (es. `https://www.vinted.it/catalog?...`)", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=False)

        # Normalize channel name (lowercase, replace spaces with dashes)
        clean_name = f"👕-{name.lower().replace(' ', '-').replace('_', '-')}"
        target_cat_name = category or os.getenv("DEFAULT_MONITOR_CATEGORY", "📦 | MONITORS")

        # Find or create category
        cat = discord.utils.get(guild.categories, name=target_cat_name)
        if not cat:
            cat = await guild.create_category(target_cat_name)

        # Check if channel exists or create it
        target_channel = discord.utils.get(guild.text_channels, name=clean_name, category=cat)
        if not target_channel:
            target_channel = await guild.create_text_channel(
                name=clean_name,
                category=cat,
                topic=f"Monitor Vinted: {name} | Intervallo: {every}s"
            )

        # Parse query params from URL
        parsed_params = self.vinted_client.parse_vinted_url(url)

        # Fetch initial items so we don't spam history on first run
        initial_items = self.vinted_client.search_items(parsed_params)
        initial_ids = [it.get("id") for it in initial_items if it.get("id")]

        # Register monitor in SQLite database
        monitor_id = await add_monitor(
            name=name,
            url=url,
            channel_id=target_channel.id,
            user_id=interaction.user.id,
            category_name=target_cat_name,
            min_price=min_price,
            max_price=max_price,
            whitelisted_words=whitelisted_words,
            blacklisted_words=blacklisted_words,
            check_interval=every
        )

        if initial_ids:
            await mark_existing_items_as_seen(initial_ids, monitor_id=monitor_id)

        # Invia messaggio di test nei DM dell'utente per aprire la chat privata
        try:
            dm_channel = await interaction.user.create_dm()
            await dm_channel.send(
                f"🔔 **Monitor Collegato ai tuoi Messaggi Privati!**\n"
                f"Hai attivato il monitor **`{name}`**.\n"
                f"Tutti i nuovi annunci conformi ai tuoi filtri ti verranno recapitati direttamente qui in privato con foto e pulsanti d'azione!"
            )
        except Exception as e:
            logger.warning(f"Impossibile inviare DM a {interaction.user}: {e}")

        # Confirmation embed in command channel
        embed = discord.Embed(
            title="✅ Monitor Vinted Attivato con Notifiche Private!",
            description=f"Il monitor **{name}** è attivo e ti invierà gli annunci direttamente nei **Messaggi Privati (DM)**.",
            color=0x2ecc71
        )
        embed.add_field(name="Destinazione Notifiche", value=f"📩 Chat Privata con te ({interaction.user.mention})", inline=False)
        embed.add_field(name="Canale Archivio Server", value=target_channel.mention, inline=True)
        embed.add_field(name="Intervallo Check", value=f"{every}s", inline=True)
        if min_price or max_price:
            price_str = f"Min: {min_price or 0}€ | Max: {max_price or '∞'}€"
            embed.add_field(name="Filtri Prezzo", value=price_str, inline=False)
        if whitelisted_words:
            embed.add_field(name="Parole Incluse", value=f"`{whitelisted_words}`", inline=True)
        if blacklisted_words:
            embed.add_field(name="Parole Escluse", value=f"`{blacklisted_words}`", inline=True)
        embed.add_field(name="Annunci Storici Indicizzati", value=f"{len(initial_ids)} annunci registrati come già visti.", inline=False)

        await interaction.followup.send(embed=embed)

        # Send greeting in the new channel
        greet_embed = discord.Embed(
            title=f"👕 Feed Monitor: {name}",
            description=f"I nuovi annunci pubblicati su Vinted che rispettano i filtri compariranno qui in tempo reale con i pulsanti di azione rapida (`View`, `Autobuy`, `Send Offer`, `Favourite`).",
            color=0x3498db
        )
        await target_channel.send(embed=greet_embed)

    @app_commands.command(name="list_monitors", description="Elenca tutti i monitor Vinted configurati")
    async def list_monitors(self, interaction: discord.Interaction):
        monitors = await get_all_monitors()
        if not monitors:
            await interaction.response.send_message("Nessun monitor attivo al momento. Usa `/add_link` per crearne uno!", ephemeral=True)
            return

        embed = discord.Embed(
            title="📋 Monitor Vinted Attivi",
            color=0x3498db
        )
        for m in monitors:
            chan_mention = f"<#{m['channel_id']}>"
            state = "🟢 Attivo" if m["is_active"] else "🔴 In Pausa"
            f_info = []
            if m["min_price"]: f_info.append(f"Min: {m['min_price']}€")
            if m["max_price"]: f_info.append(f"Max: {m['max_price']}€")
            if m["whitelisted_words"]: f_info.append(f"Includi: {m['whitelisted_words']}")
            if m["blacklisted_words"]: f_info.append(f"Escludi: {m['blacklisted_words']}")
            f_str = " | ".join(f_info) if f_info else "Nessun filtro"

            embed.add_field(
                name=f"• {m['name']} ({state})",
                value=f"Canale: {chan_mention} | Check: {m['check_interval']}s\nFiltri: {f_str}",
                inline=False
            )

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="remove_link", description="Rimuovi un monitor e opzionalmente il suo canale")
    @app_commands.describe(
        name="Nome del monitor da eliminare",
        delete_channel="Se impostato su True, elimina anche il canale Discord"
    )
    async def remove_link(self, interaction: discord.Interaction, name: str, delete_channel: bool = False):
        monitors = await get_all_monitors()
        target = next((m for m in monitors if m["name"].lower() == name.lower()), None)
        if not target:
            await interaction.response.send_message(f"❌ Monitor '{name}' non trovato.", ephemeral=True)
            return

        await delete_monitor(target["name"])

        if delete_channel and interaction.guild:
            ch = interaction.guild.get_channel(target["channel_id"])
            if ch:
                await ch.delete(reason="Eliminazione monitor Vinted")

        await interaction.response.send_message(f"🗑️ Monitor **{name}** rimosso con successo!", ephemeral=True)
