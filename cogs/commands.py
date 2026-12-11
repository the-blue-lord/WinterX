import discord
from discord import app_commands
from discord.ext import commands
import logging
from core.database import (
    delete_monitor,
    delete_link,
    get_all_links,
    get_link_by_id,
    get_links_by_user,
    get_monitor_by_id,
    get_monitors_by_user,
    set_link_autocop_enabled,
    set_link_dm_enabled,
)
from core.channel_config import get_configured_category, get_configured_text_channel
from core.vinted_client import VintedClient
from cogs.help import HelpView, build_help_embed
from core.dashboard_views import (
    AutocopLaunchView,
    FiltersPanelView,
    VintedAccountView,
    open_autocop_settings_modal,
)
from core.monitor_views import NewLinkModal, NewMonitorModal, prompt_for_link_monitor

logger = logging.getLogger(__name__)


class CommandsCog(commands.Cog):
    dashboard_group = app_commands.Group(
        name="dashboard",
        description="Pubblica i pannelli della dashboard",
    )
    monitor_group = app_commands.Group(
        name="monitor",
        description="Crea o rimuove i canali monitor",
    )
    link_group = app_commands.Group(
        name="link",
        description="Gestisce le ricerche Vinted dentro i monitor",
    )
    autocop_group = app_commands.Group(
        name="autocop",
        description="Configura il tuo account Autocop",
    )

    def __init__(self, bot: commands.Bot, vinted_client: VintedClient):
        self.bot = bot
        self.vinted_client = vinted_client

    @commands.command(name="test")
    async def prefix_test(self, ctx):
        await self._run_test(ctx.channel)

    @app_commands.command(
        name="test",
        description="Invia subito un annuncio di prova nel canale",
    )
    async def slash_test(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        channel = interaction.channel
        if not isinstance(channel, discord.abc.Messageable):
            await interaction.followup.send(
                "❌ Non è disponibile un canale per inviare l'annuncio di prova.",
                ephemeral=True,
            )
            return
        await self._run_test(channel)
        await interaction.followup.send(
            "✅ Annuncio di prova inviato nel canale.",
            ephemeral=True,
        )

    async def _run_test(self, channel: discord.abc.Messageable):
        links = await get_all_links()
        url = links[0]["url"] if links else "https://www.vinted.it/catalog?search_text=ralph+lauren&order=newest_first"
        m_name = links[0]["name"] if links else "Test Ralph Lauren"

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
            }
            await monitor_cog.send_alert(channel, m_data, formatted)

    @commands.command(name="dashboard")
    async def prefix_dashboard(self, ctx):
        if ctx.guild is None:
            await ctx.send("❌ Usa questo comando in un server.")
            return
        try:
            await self._render_dashboard(ctx.channel, "main")
        except discord.HTTPException as exc:
            logger.exception("Discord rejected a prefix dashboard operation")
            await ctx.send(f"❌ Discord ha rifiutato la pubblicazione (HTTP {exc.status}).")
            return
        await ctx.send("✅ Dashboard pubblicata in questo canale.")

    @dashboard_group.command(name="main", description="Pubblica il pannello principale in questo canale")
    @app_commands.default_permissions(manage_channels=True)
    async def dashboard_main(self, interaction: discord.Interaction):
        await self._publish_dashboard_panel(interaction, "main", "dashboard principale")

    @dashboard_group.command(name="monitor", description="Pubblica il pannello monitor in questo canale")
    @app_commands.default_permissions(manage_channels=True)
    async def dashboard_monitor(self, interaction: discord.Interaction):
        await self._publish_dashboard_panel(interaction, "monitor", "dashboard monitor")

    @dashboard_group.command(name="autocop", description="Pubblica il pannello Autocop in questo canale")
    @app_commands.default_permissions(manage_channels=True)
    async def dashboard_autocop(self, interaction: discord.Interaction):
        await self._publish_dashboard_panel(interaction, "autocop", "dashboard Autocop")

    @dashboard_group.command(name="help", description="Pubblica la guida interattiva in questo canale")
    @app_commands.default_permissions(manage_channels=True)
    async def dashboard_help(self, interaction: discord.Interaction):
        await self._publish_dashboard_panel(interaction, "help", "guida")

    @autocop_group.command(
        name="imposta",
        description="Imposta o aggiorna il tuo token Vinted personale",
    )
    async def autocop_imposta(self, interaction: discord.Interaction):
        await open_autocop_settings_modal(interaction)

    async def _publish_dashboard_panel(
        self,
        interaction: discord.Interaction,
        panel: str,
        label: str,
    ):
        channel = interaction.channel
        if interaction.guild is None or not isinstance(channel, discord.abc.Messageable):
            await interaction.response.send_message(
                "❌ Usa questo comando in un canale testuale di un server.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        try:
            await self._render_dashboard(channel, panel)
        except discord.Forbidden:
            logger.exception("Bot lacks permissions to publish a dashboard panel")
            await interaction.edit_original_response(
                content=(
                    "❌ Non ho i permessi per pubblicare il pannello qui. "
                    "Concedimi **Visualizzare canali**, **Inviare messaggi** "
                    "e **Incorporare link**."
                )
            )
            return
        except discord.HTTPException as exc:
            logger.exception("Discord rejected a dashboard panel")
            await interaction.edit_original_response(
                content=f"❌ Discord ha rifiutato la pubblicazione (HTTP {exc.status})."
            )
            return

        await interaction.edit_original_response(
            content=f"✅ {label.capitalize()} pubblicata in {channel.mention}."
        )

    async def _render_dashboard(
        self,
        channel: discord.abc.Messageable,
        panel: str,
    ):

        # 1. Panel 1: Vinted Accounts
        embed1 = discord.Embed(
            title="👤 V. 1 Monitor - Account Vinted",
            description=(
                "Collega il tuo token Vinted personale per i tentativi di checkout Autocop. "
                "Il pannello non verifica la sessione o i dati di consegna e non invia pagamenti.\n\n"
                "• **Token**: cifrato e associato al tuo account\n"
                "• **Checkout**: tentativo non garantito; verifica manualmente su Vinted\n"
                "• **Pagamento**: sempre manuale"
            ),
            color=0x3498db
        )

        # 2. Panel 2: Filters
        embed2 = discord.Embed(
            title="📋 Monitor e link",
            description=(
                "Un monitor crea un canale; aggiungi al suo interno una o più ricerche.\n\n"
                "• **Aggiungi monitor**: crea un monitor vuoto e il relativo canale.\n"
                "• **Aggiungi link**: scegli un monitor, poi configura la ricerca Vinted.\n"
                "• **I miei monitor**: visualizza i tuoi canali e i link associati."
            ),
            color=0x2ecc71
        )

        # 3. Panel 3: Autocop matching Resell Vault
        embed3 = discord.Embed(
            title="V. 1 Monitor - Autocop",
            description=(
                "Autocop può tentare di aprire il checkout per gli annunci corrispondenti ai link abilitati. "
                "Non conferma prenotazioni e non invia pagamenti.\n\n"
                "• **Configura**: scegli i link e abilita o disabilita Autocop.\n"
                "• **Pagamento**: verifica il checkout e paga manualmente su Vinted.\n"
                "• **Sicurezza**: il tentativo live richiede tutte le protezioni e i limiti configurati."
            ),
            color=0x2b2d31
        )
        if panel == "main":
            await channel.send(embed=embed1, view=VintedAccountView())
        elif panel == "monitor":
            await channel.send(embed=embed2, view=FiltersPanelView(self.vinted_client))
        elif panel == "autocop":
            await channel.send(embed=embed3, view=AutocopLaunchView())
        elif panel == "help":
            await channel.send(
                embed=build_help_embed(()),
                view=HelpView(fork_to_ephemeral=True),
            )
        else:
            raise ValueError(f"Unknown dashboard panel: {panel}")
        return channel

    @app_commands.command(name="setup", description="Verifica la categoria monitor e il canale comandi")
    @app_commands.default_permissions(manage_channels=True)
    async def setup_server(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message("Questo comando può essere eseguito solo in un server.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        configured_channels = {}
        configuration_errors = []
        for setting, label in (
            ("MONITOR_PARENT_CHANNEL_ID", "categoria dei monitor"),
            ("COMMAND_CHANNEL_ID", "canale comandi"),
        ):
            try:
                if setting == "MONITOR_PARENT_CHANNEL_ID":
                    configured_channels[setting] = await get_configured_category(
                        guild, setting, label
                    )
                else:
                    configured_channels[setting] = await get_configured_text_channel(
                        guild, setting, label
                    )
            except (ValueError, RuntimeError) as exc:
                configuration_errors.append(str(exc))
            except discord.Forbidden:
                logger.exception("Bot cannot access a configured channel")
                await interaction.followup.send(
                    "❌ Non posso accedere a un canale configurato. Concedimi "
                    "**Visualizzare canali** e verifica i permessi del bot.",
                    ephemeral=True,
                )
                return
            except discord.HTTPException as exc:
                logger.exception("Discord rejected a configured-channel lookup")
                await interaction.followup.send(
                    f"❌ Discord ha rifiutato la verifica dei canali (HTTP {exc.status}).",
                    ephemeral=True,
                )
                return

        if configuration_errors:
            await interaction.followup.send(
                "⚠️ Configurazione canali incompleta:\n"
                + "\n".join(f"• {error}" for error in configuration_errors)
                + "\nCrea manualmente la categoria o i canali mancanti, inserisci i loro ID in "
                "`.env` e ripeti `/setup`.",
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            "✅ Configurazione verificata. Il bot crea i canali monitor nella categoria configurata.\n"
            f"• Categoria monitor: {configured_channels['MONITOR_PARENT_CHANNEL_ID'].mention}\n"
            f"• Comandi: {configured_channels['COMMAND_CHANNEL_ID'].mention}",
            ephemeral=True
        )

    @monitor_group.command(
        name="aggiungi",
        description="Crea un monitor vuoto e il suo canale Discord",
    )
    async def monitor_aggiungi(self, interaction: discord.Interaction):
        await interaction.response.send_modal(NewMonitorModal())

    @link_group.command(
        name="elenco",
        description="Elenca i link di ricerca salvati",
    )
    async def link_elenco(self, interaction: discord.Interaction):
        links = await get_links_by_user(interaction.user.id)
        embed = discord.Embed(title="🔗 I tuoi link di ricerca", color=0x3498DB)
        if not links:
            embed.description = "Non hai ancora aggiunto link. Usa `/link aggiungi`."
        for link in links:
            embed.add_field(
                name=f"{link['name']} • {link['monitor_name']}",
                value=f"<#{link['channel_id']}>\n{link['url']}"[:1024],
                inline=False,
            )
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )

    async def _owned_monitor_choices(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []

        monitors = await get_monitors_by_user(
            interaction.user.id,
            interaction.guild.id if interaction.guild else None,
        )
        query = current.casefold().strip()
        choices = []
        for monitor in monitors:
            monitor_id = int(monitor["id"])
            monitor_name = monitor["name"]
            if query and query not in monitor_name.casefold():
                continue
            choices.append(
                app_commands.Choice(
                    name=monitor_name[:100],
                    value=str(monitor_id),
                )
            )
            if len(choices) == 25:
                break
        return choices

    @monitor_group.command(
        name="rimuovi",
        description="Elimina un monitor, il suo canale e tutti i suoi link",
    )
    @app_commands.describe(
        monitor="Nome del monitor da eliminare",
    )
    async def monitor_rimuovi(
        self,
        interaction: discord.Interaction,
        monitor: str,
    ):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "Questo comando può essere eseguito solo in un server.",
                ephemeral=True,
            )
            return

        try:
            monitor_id = int(monitor)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un monitor tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        monitors = await get_monitors_by_user(interaction.user.id)
        target = next(
            (
                entry for entry in monitors
                if entry["id"] == monitor_id
                and entry["guild_id"] == guild.id
            ),
            None,
        )
        if not target:
            await interaction.response.send_message(
                "Non ho trovato il monitor selezionato nel tuo account.",
                ephemeral=True,
            )
            return

        channel_id = int(target["channel_id"])
        channel_to_delete = guild.get_channel(channel_id)
        if channel_to_delete is None:
            try:
                channel_to_delete = await guild.fetch_channel(channel_id)
            except discord.NotFound:
                channel_to_delete = None
            except discord.HTTPException as exc:
                logger.exception(
                    "Could not fetch monitor channel %s before removal",
                    channel_id,
                )
                await interaction.response.send_message(
                    f"Non posso verificare il canale selezionato (HTTP {exc.status}); "
                    "il monitor non è stato rimosso.",
                    ephemeral=True,
                )
                return

        if channel_to_delete is not None and not isinstance(
            channel_to_delete, discord.TextChannel
        ):
            await interaction.response.send_message(
                "Il canale associato al monitor non è un canale testuale.",
                ephemeral=True,
            )
            return

        if channel_to_delete is not None:
            try:
                await channel_to_delete.delete(reason="Eliminazione monitor Vinted")
            except discord.HTTPException as exc:
                logger.exception("Could not delete monitor channel %s", channel_id)
                await interaction.response.send_message(
                    f"Non ho potuto eliminare il canale (HTTP {exc.status}); "
                    "il monitor non è stato rimosso.",
                    ephemeral=True,
                )
                return

        deleted = await delete_monitor(target["id"], interaction.user.id)
        if not deleted:
            await interaction.response.send_message(
                "Il canale è stato eliminato, ma il monitor non risulta più nel database.",
                ephemeral=True,
            )
            return

        message = f"🗑️ Monitor **{target['name']}** rimosso."
        if channel_to_delete is None:
            message += " Il canale associato non esisteva più."
        else:
            message += " Anche il canale è stato eliminato."
        await interaction.response.send_message(message, ephemeral=True)

    @monitor_rimuovi.autocomplete("monitor")
    async def monitor_rimuovi_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_monitor_choices(interaction, current)

    @link_group.command(
        name="aggiungi",
        description="Aggiungi una ricerca a uno dei tuoi monitor",
    )
    async def link_aggiungi(self, interaction: discord.Interaction):
        await prompt_for_link_monitor(interaction, self.vinted_client)

    async def _owned_link_choices(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        links = await get_links_by_user(interaction.user.id)
        query = current.casefold().strip()
        choices = []
        for link in links:
            label = f"{link['monitor_name']} • {link['name']}"
            if query and query not in label.casefold():
                continue
            choices.append(
                app_commands.Choice(
                    name=label[:100],
                    value=str(link["id"]),
                )
            )
            if len(choices) == 25:
                break
        return choices

    @link_group.command(
        name="rimuovi",
        description="Rimuovi un link da un monitor",
    )
    @app_commands.describe(link="Link da rimuovere")
    async def link_rimuovi(
        self,
        interaction: discord.Interaction,
        link: str,
    ):
        try:
            link_id = int(link)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un link tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        target = await get_link_by_id(link_id, interaction.user.id)
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato il link selezionato nel tuo account.",
                ephemeral=True,
            )
            return
        if not await delete_link(link_id, interaction.user.id):
            await interaction.response.send_message(
                "Il link non esiste più o non appartiene al tuo account.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"🗑️ Link **{target['name']}** rimosso dal monitor "
            f"**{target['monitor_name']}**. Il canale del monitor resta attivo.",
            ephemeral=True,
        )

    @link_rimuovi.autocomplete("link")
    async def link_rimuovi_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_link_choices(interaction, current)

    @link_group.command(
        name="modifica",
        description="Modifica uno dei tuoi link di ricerca",
    )
    @app_commands.describe(
        link="Link da modificare",
    )
    async def link_modifica(
        self,
        interaction: discord.Interaction,
        link: str,
    ):
        try:
            link_id = int(link)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un link tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        target = await get_link_by_id(link_id, interaction.user.id)
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato il link selezionato nel tuo account.",
                ephemeral=True,
            )
            return

        monitor = await get_monitor_by_id(
            target["monitor_id"],
            interaction.user.id,
        )
        if monitor is None:
            await interaction.response.send_message(
                "Il monitor del link non esiste più.",
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(
            NewLinkModal(self.vinted_client, monitor=monitor, link=target)
        )

    @link_modifica.autocomplete("link")
    async def link_modifica_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_link_choices(interaction, current)

    @link_group.command(
        name="informazioni",
        description="Mostra le informazioni di un link",
    )
    @app_commands.describe(
        link="Link da consultare",
    )
    async def link_informazioni(
        self,
        interaction: discord.Interaction,
        link: str,
    ):
        try:
            link_id = int(link)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un link tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        target = await get_link_by_id(link_id, interaction.user.id)
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato il link selezionato nel tuo account.",
                ephemeral=True,
            )
            return

        from core.monitor_views import build_link_embed

        await interaction.response.send_message(
            embed=build_link_embed(target),
            ephemeral=True,
        )

    @link_informazioni.autocomplete("link")
    async def link_informazioni_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_link_choices(interaction, current)

    @link_group.command(
        name="dm",
        description="Attiva o disattiva i DM per un link",
    )
    @app_commands.describe(
        link="Link da configurare",
        enabled="Invio delle notifiche DM",
    )
    @app_commands.choices(
        enabled=[
            app_commands.Choice(name="Sì", value="true"),
            app_commands.Choice(name="No", value="false"),
        ],
    )
    async def link_dm(
        self,
        interaction: discord.Interaction,
        link: str,
        enabled: app_commands.Choice[str],
    ):
        try:
            link_id = int(link)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un link tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        target = await get_link_by_id(link_id, interaction.user.id)
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato il link selezionato nel tuo account.",
                ephemeral=True,
            )
            return

        dm_enabled = enabled.value == "true"
        updated = await set_link_dm_enabled(
            link_id,
            interaction.user.id,
            dm_enabled,
        )
        if not updated:
            await interaction.response.send_message(
                "Il link non esiste più o non appartiene al tuo account.",
                ephemeral=True,
            )
            return

        status = "attivate" if dm_enabled else "disattivate"
        await interaction.response.send_message(
            f"✅ Notifiche DM {status} per il link **{target['name']}**.",
            ephemeral=True,
        )

    @link_dm.autocomplete("link")
    async def link_dm_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_link_choices(interaction, current)

    @link_group.command(
        name="autocop",
        description="Attiva o disattiva Autocop per un link",
    )
    @app_commands.describe(
        link="Link da configurare",
        enabled="Attivazione dei tentativi di checkout",
    )
    @app_commands.choices(
        enabled=[
            app_commands.Choice(name="Sì", value="true"),
            app_commands.Choice(name="No", value="false"),
        ],
    )
    async def link_autocop(
        self,
        interaction: discord.Interaction,
        link: str,
        enabled: app_commands.Choice[str],
    ):
        try:
            link_id = int(link)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un link tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        target = await get_link_by_id(link_id, interaction.user.id)
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato il link selezionato nel tuo account.",
                ephemeral=True,
            )
            return

        autocop_enabled = enabled.value == "true"
        updated = await set_link_autocop_enabled(
            link_id,
            interaction.user.id,
            autocop_enabled,
        )
        if not updated:
            await interaction.response.send_message(
                "Il link non esiste più o non appartiene al tuo account.",
                ephemeral=True,
            )
            return

        status = "attivato" if autocop_enabled else "disattivato"
        await interaction.response.send_message(
            f"✅ Autocop {status} per il link **{target['name']}**.",
            ephemeral=True,
        )

    @link_autocop.autocomplete("link")
    async def link_autocop_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_link_choices(interaction, current)
