import discord
from discord import app_commands
from discord.ext import commands
import logging
from core.database import (
    delete_monitor,
    get_all_monitors,
    get_monitors_by_user,
    set_monitor_dm_enabled,
)
from core.channel_config import get_configured_category, get_configured_text_channel
from core.monitor_channels import build_monitor_channel_embed
from core.vinted_client import VintedClient
from core.dashboard_views import (
    AutocopLaunchView,
    FiltersPanelView,
    NewFilterModal,
    VintedAccountView,
    build_monitor_list_embed,
)

logger = logging.getLogger(__name__)


class CommandsCog(commands.Cog):
    dashboard_group = app_commands.Group(
        name="dashboard",
        description="Pubblica i pannelli della dashboard",
    )
    monitor_group = app_commands.Group(
        name="monitor",
        description="Gestisce i monitor Vinted",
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
                "Il token Vinted serve per i tentativi di checkout Autocop. "
                "Il pannello non verifica la sessione o i dati di consegna e non invia pagamenti.\n\n"
                "• **Token**: configurabile dagli amministratori Autocop\n"
                "• **Checkout**: tentativo non garantito; verifica manualmente su Vinted\n"
                "• **Pagamento**: sempre manuale"
            ),
            color=0x3498db
        )

        # 2. Panel 2: Filters
        embed2 = discord.Embed(
            title="📋 V. 1 Monitor - Filtri",
            description=(
                "Crea i tuoi filtri e ricevi i nuovi annunci corrispondenti nei canali dedicati. "
                "Le notifiche DM sono opzionali e si gestiscono con `/monitor dm`.\n\n"
                "• **Nuovo Filtro**: Incolla il link di ricerca Vinted e imposta prezzo e parole chiave.\n"
                "• **I Miei Filtri**: Visualizza o modifica i filtri salvati."
            ),
            color=0x2ecc71
        )

        # 3. Panel 3: Autocop matching Resell Vault
        embed3 = discord.Embed(
            title="V. 1 Monitor - Autocop",
            description=(
                "Autocop può tentare di aprire il checkout per gli annunci corrispondenti ai filtri abilitati. "
                "Non conferma prenotazioni e non invia pagamenti.\n\n"
                "• **Configura**: scegli i filtri e abilita o disabilita Autocop.\n"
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
        name="add",
        description="Aggiungi una ricerca Vinted tramite il modulo di creazione",
    )
    async def monitor_add(self, interaction: discord.Interaction):
        await interaction.response.send_modal(NewFilterModal(self.vinted_client))

    @monitor_group.command(
        name="list",
        description="Elenca tutti i monitor Vinted configurati",
    )
    async def monitor_list(self, interaction: discord.Interaction):
        monitors = await get_monitors_by_user(interaction.user.id)
        await interaction.response.send_message(
            embed=build_monitor_list_embed(monitors),
            ephemeral=True,
        )

    async def _owned_monitor_channel_choices(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []

        monitors = await get_monitors_by_user(interaction.user.id)
        query = current.casefold().strip()
        choices = []
        for monitor in monitors:
            channel_id = int(monitor["channel_id"])
            monitor_name = monitor["name"]
            if query and query not in monitor_name.casefold():
                continue
            choices.append(
                app_commands.Choice(
                    name=monitor_name[:100],
                    value=str(channel_id),
                )
            )
            if len(choices) == 25:
                break
        return choices

    @monitor_group.command(
        name="remove",
        description="Rimuovi un monitor selezionandolo per nome",
    )
    @app_commands.describe(
        channel="Nome del monitor da eliminare",
    )
    async def monitor_remove(
        self,
        interaction: discord.Interaction,
        channel: str,
    ):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "Questo comando può essere eseguito solo in un server.",
                ephemeral=True,
            )
            return

        try:
            channel_id = int(channel)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un canale tra le opzioni dei tuoi monitor.",
                ephemeral=True,
            )
            return

        monitors = await get_monitors_by_user(interaction.user.id)
        target = next(
            (monitor for monitor in monitors if monitor["channel_id"] == channel_id),
            None,
        )
        if not target:
            await interaction.response.send_message(
                "Non ho trovato un tuo monitor associato al canale selezionato.",
                ephemeral=True,
            )
            return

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

        deleted = await delete_monitor(target["name"])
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

    @monitor_remove.autocomplete("channel")
    async def monitor_remove_channel_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_monitor_channel_choices(interaction, current)

    @monitor_group.command(
        name="edit",
        description="Modifica un monitor selezionandolo per nome",
    )
    @app_commands.describe(
        channel="Nome del monitor da modificare",
    )
    async def monitor_edit(
        self,
        interaction: discord.Interaction,
        channel: str,
    ):
        if interaction.guild is None:
            await interaction.response.send_message(
                "Questo comando può essere eseguito solo in un server.",
                ephemeral=True,
            )
            return

        try:
            channel_id = int(channel)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un canale tra le opzioni dei tuoi monitor.",
                ephemeral=True,
            )
            return

        monitors = await get_monitors_by_user(interaction.user.id)
        target = next(
            (monitor for monitor in monitors if monitor["channel_id"] == channel_id),
            None,
        )
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato un tuo monitor associato al canale selezionato.",
                ephemeral=True,
            )
            return

        await interaction.response.send_modal(
            NewFilterModal(self.vinted_client, monitor=target)
        )

    @monitor_edit.autocomplete("channel")
    async def monitor_edit_channel_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_monitor_channel_choices(interaction, current)

    @monitor_group.command(
        name="info",
        description="Mostra le informazioni di un monitor",
    )
    @app_commands.describe(
        channel="Nome del monitor da consultare",
    )
    async def monitor_info(
        self,
        interaction: discord.Interaction,
        channel: str,
    ):
        if interaction.guild is None:
            await interaction.response.send_message(
                "Questo comando può essere eseguito solo in un server.",
                ephemeral=True,
            )
            return

        try:
            channel_id = int(channel)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un monitor tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        monitors = await get_monitors_by_user(interaction.user.id)
        target = next(
            (monitor for monitor in monitors if monitor["channel_id"] == channel_id),
            None,
        )
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato un tuo monitor associato al canale selezionato.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=build_monitor_channel_embed(target),
            ephemeral=True,
        )

    @monitor_info.autocomplete("channel")
    async def monitor_info_channel_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_monitor_channel_choices(interaction, current)

    @monitor_group.command(
        name="dm",
        description="Attiva o disattiva i DM per un monitor",
    )
    @app_commands.describe(
        channel="Nome del monitor",
        enabled="Invio delle notifiche DM",
    )
    @app_commands.choices(
        enabled=[
            app_commands.Choice(name="Sì", value="true"),
            app_commands.Choice(name="No", value="false"),
        ],
    )
    async def monitor_dm(
        self,
        interaction: discord.Interaction,
        channel: str,
        enabled: app_commands.Choice[str],
    ):
        if interaction.guild is None:
            await interaction.response.send_message(
                "Questo comando può essere eseguito solo in un server.",
                ephemeral=True,
            )
            return

        try:
            channel_id = int(channel)
        except ValueError:
            await interaction.response.send_message(
                "Seleziona un monitor tra le opzioni disponibili.",
                ephemeral=True,
            )
            return

        monitors = await get_monitors_by_user(interaction.user.id)
        target = next(
            (monitor for monitor in monitors if monitor["channel_id"] == channel_id),
            None,
        )
        if target is None:
            await interaction.response.send_message(
                "Non ho trovato un tuo monitor associato al canale selezionato.",
                ephemeral=True,
            )
            return

        dm_enabled = enabled.value == "true"
        updated = await set_monitor_dm_enabled(
            target["id"],
            interaction.user.id,
            dm_enabled,
        )
        if not updated:
            await interaction.response.send_message(
                "Il monitor non esiste più o non appartiene al tuo account.",
                ephemeral=True,
            )
            return

        status = "attivate" if dm_enabled else "disattivate"
        await interaction.response.send_message(
            f"✅ Notifiche DM {status} per il monitor **{target['name']}**.",
            ephemeral=True,
        )

    @monitor_dm.autocomplete("channel")
    async def monitor_dm_channel_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        return await self._owned_monitor_channel_choices(interaction, current)
