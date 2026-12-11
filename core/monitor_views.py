import logging
import math

import aiomysql
import discord
from discord import ui

from core.database import (
    add_link,
    add_monitor,
    get_monitor_by_id,
    get_monitors_by_user,
    update_link,
)
from core.monitor_channels import announce_monitor_channel, ensure_monitor_channel
from core.vinted_client import VintedClient
from core.dashboard_views import monitor_channel_confirmation_embed, monitor_channel_link_view

logger = logging.getLogger(__name__)


def build_link_embed(link: dict) -> discord.Embed:
    embed = discord.Embed(
        title=f"🔗 Link: {link['name']}",
        description=(
            f"Monitor: **{link['monitor_name']}** • "
            f"Canale: <#{link['channel_id']}>"
        ),
        color=0x5865F2,
    )
    embed.add_field(name="Ricerca Vinted", value=link["url"][:1024], inline=False)
    min_price = link.get("min_price")
    max_price = link.get("max_price")
    price_range = (
        f"€{min_price:.2f}" if min_price is not None else "Nessun minimo"
    )
    price_range += " – "
    price_range += f"€{max_price:.2f}" if max_price is not None else "Nessun massimo"
    embed.add_field(name="Prezzo", value=price_range, inline=True)
    embed.add_field(
        name="DM",
        value="Attivi" if link.get("dm_enabled") else "Disattivati",
        inline=True,
    )
    embed.add_field(
        name="Autocop",
        value="Attivo" if link.get("autocop_enabled") else "Disattivato",
        inline=True,
    )
    embed.add_field(
        name="Parole escluse",
        value=str(link.get("blacklisted_words") or "Nessuna")[:1024],
        inline=False,
    )
    return embed


class NewMonitorModal(ui.Modal, title="Crea un monitor"):
    def __init__(self):
        super().__init__()
        self.name_input = ui.TextInput(
            label="Nome del monitor",
            placeholder="es. Sneakers",
            required=True,
            max_length=50,
        )
        self.add_item(self.name_input)

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message(
                "Puoi creare un monitor solo in un server.",
                ephemeral=True,
            )
            return

        name = self.name_input.value.strip()
        if not name:
            await interaction.response.send_message(
                "Inserisci un nome per il monitor.",
                ephemeral=True,
            )
            return

        try:
            channel, created = await ensure_monitor_channel(
                interaction.client,
                name,
                guild_id=guild.id,
            )
        except (discord.DiscordException, TypeError, ValueError, RuntimeError):
            logger.exception("Could not create monitor channel")
            await interaction.response.send_message(
                "Non riesco a creare il canale del monitor. Verifica categoria "
                "e permessi del bot.",
                ephemeral=True,
            )
            return

        try:
            await add_monitor(
                name=name,
                channel_id=channel.id,
                guild_id=guild.id,
                user_id=interaction.user.id,
            )
        except ValueError:
            if created:
                await channel.delete(reason="Monitor non creato: nome già usato")
            await interaction.response.send_message(
                "Hai già un monitor con questo nome.",
                ephemeral=True,
            )
            return
        except (aiomysql.Error, RuntimeError):
            logger.exception("Could not save monitor %s", name)
            if created:
                try:
                    await channel.delete(
                        reason="Database error while creating monitor"
                    )
                except discord.HTTPException:
                    logger.exception(
                        "Could not clean up channel %s after monitor creation failed",
                        channel.id,
                    )
            await interaction.response.send_message(
                "Non è stato possibile salvare il monitor. Riprova più tardi.",
                ephemeral=True,
            )
            return

        warning = None
        try:
            await announce_monitor_channel(
                channel,
                {"name": name, "user_id": interaction.user.id},
            )
        except discord.HTTPException:
            logger.exception("Could not announce monitor channel %s", channel.id)
            warning = (
                "Il monitor è stato creato, ma non ho potuto pubblicare "
                "il messaggio iniziale."
            )

        await interaction.response.send_message(
            embed=monitor_channel_confirmation_embed(
                name,
                channel.id,
                warning=warning,
            ),
            view=monitor_channel_link_view(guild.id, channel.id),
            ephemeral=True,
        )


class NewLinkModal(ui.Modal):
    def __init__(
        self,
        vinted_client: VintedClient,
        monitor: dict,
        link: dict | None = None,
    ):
        super().__init__(title="Modifica link" if link else "Aggiungi link")
        self.vinted_client = vinted_client
        self.monitor = monitor
        self.link = link
        self.name_input = ui.TextInput(
            label="Nome del link",
            placeholder="es. Sneakers bianche",
            default=link["name"] if link else None,
            required=True,
            max_length=50,
        )
        self.url_input = ui.TextInput(
            label="URL della ricerca Vinted",
            placeholder="https://www.vinted.it/catalog?...",
            default=link["url"] if link else None,
            required=True,
        )
        self.min_price_input = ui.TextInput(
            label="Prezzo minimo in € (facoltativo)",
            placeholder="Es. 10.00",
            default=(
                f"{link['min_price']:.2f}"
                if link and link.get("min_price") is not None
                else None
            ),
            required=False,
            max_length=12,
        )
        self.max_price_input = ui.TextInput(
            label="Prezzo massimo in € (facoltativo)",
            placeholder="Es. 25.00",
            default=(
                f"{link['max_price']:.2f}"
                if link and link.get("max_price") is not None
                else None
            ),
            required=False,
            max_length=12,
        )
        self.blacklist_input = ui.TextInput(
            label="Parole da escludere (separate da virgola)",
            placeholder="Es. rotto, macchia, fake",
            default=link.get("blacklisted_words") if link else None,
            required=False,
        )
        for field in (
            self.name_input,
            self.url_input,
            self.min_price_input,
            self.max_price_input,
            self.blacklist_input,
        ):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction):
        monitor = await get_monitor_by_id(
            self.monitor["id"],
            interaction.user.id,
        )
        if monitor is None:
            await interaction.response.send_message(
                "Il monitor non esiste più o non appartiene al tuo account.",
                ephemeral=True,
            )
            return

        if self.link and self.link.get("monitor_id") != monitor["id"]:
            await interaction.response.send_message(
                "Il link non appartiene al monitor selezionato.",
                ephemeral=True,
            )
            return

        name = self.name_input.value.strip()
        url = self.url_input.value.strip()
        min_price_text = self.min_price_input.value.strip()
        max_price_text = self.max_price_input.value.strip()
        try:
            min_price = float(min_price_text) if min_price_text else None
            max_price = float(max_price_text) if max_price_text else None
        except ValueError:
            await interaction.response.send_message(
                "I prezzi devono essere numeri validi, ad esempio `25.00`.",
                ephemeral=True,
            )
            return

        if any(
            not math.isfinite(price) or price < 0
            for price in (min_price, max_price)
            if price is not None
        ):
            await interaction.response.send_message(
                "I prezzi devono essere finiti e non negativi.",
                ephemeral=True,
            )
            return
        if min_price is not None and max_price is not None and min_price > max_price:
            await interaction.response.send_message(
                "Il prezzo minimo non può superare quello massimo.",
                ephemeral=True,
            )
            return
        if "vinted." not in url:
            await interaction.response.send_message(
                "Inserisci un URL di ricerca Vinted valido.",
                ephemeral=True,
            )
            return

        params = self.vinted_client.parse_vinted_url(url)
        params["order"] = "newest_first"
        params["per_page"] = 15
        initial_items = self.vinted_client.search_items(params)
        last_seen_item_id = max(
            (
                int(item["id"])
                for item in initial_items
                if item.get("id") is not None
            ),
            default=None,
        )

        try:
            if self.link:
                saved = await update_link(
                    link_id=self.link["id"],
                    monitor_id=monitor["id"],
                    user_id=interaction.user.id,
                    name=name,
                    url=url,
                    min_price=min_price,
                    max_price=max_price,
                    whitelisted_words=None,
                    blacklisted_words=self.blacklist_input.value.strip() or None,
                    last_seen_item_id=last_seen_item_id,
                )
                if not saved:
                    await interaction.response.send_message(
                        "Il link non esiste più o non appartiene al tuo account.",
                        ephemeral=True,
                    )
                    return
            else:
                await add_link(
                    monitor_id=monitor["id"],
                    user_id=interaction.user.id,
                    name=name,
                    url=url,
                    min_price=min_price,
                    max_price=max_price,
                    whitelisted_words=None,
                    blacklisted_words=self.blacklist_input.value.strip() or None,
                    last_seen_item_id=last_seen_item_id,
                )
        except ValueError as exc:
            await interaction.response.send_message(
                f"Non è stato possibile salvare il link: {exc}",
                ephemeral=True,
            )
            return
        except (aiomysql.Error, RuntimeError):
            logger.exception("Could not save link %s", name)
            await interaction.response.send_message(
                "Non è stato possibile salvare il link. Riprova più tardi.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"✅ Link **{name}** {'aggiornato' if self.link else 'aggiunto'} "
            f"al monitor **{monitor['name']}**. Gli avvisi arriveranno in "
            f"<#{monitor['channel_id']}>.",
            ephemeral=True,
        )


class LinkMonitorSelectModal(ui.Modal):
    def __init__(
        self,
        monitors: list[dict],
        vinted_client: VintedClient,
        user_id: int,
    ):
        super().__init__(title="Scegli il monitor")
        self.vinted_client = vinted_client
        self.user_id = user_id
        options = [
            discord.SelectOption(
                label=monitor["name"][:100],
                description=f"{monitor.get('link_count', 0)} link"[:100],
                value=str(monitor["id"]),
            )
            for monitor in monitors[:25]
        ]
        self.monitor_select = ui.Select(
            placeholder="Scegli il monitor in cui inserire il link",
            min_values=1,
            max_values=1,
            options=options,
        )
        self.add_item(
            ui.Label(
                text="Monitor di destinazione",
                component=self.monitor_select,
            )
        )

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "Questa selezione appartiene a un altro utente.",
                ephemeral=True,
            )
            return
        monitor = await get_monitor_by_id(
            int(self.monitor_select.values[0]),
            self.user_id,
        )
        if monitor is None:
            await interaction.response.send_message(
                "Il monitor selezionato non esiste più o non è tuo.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"Hai selezionato il monitor **{monitor['name']}**. "
            "Prosegui per configurare il link.",
            view=LinkDetailsLaunchView(
                monitor,
                self.vinted_client,
                self.user_id,
            ),
            ephemeral=True,
        )


class LinkDetailsLaunchView(ui.View):
    def __init__(
        self,
        monitor: dict,
        vinted_client: VintedClient,
        user_id: int,
    ):
        super().__init__(timeout=120)
        self.monitor = monitor
        self.vinted_client = vinted_client
        self.user_id = user_id

    @ui.button(label="Configura link", style=discord.ButtonStyle.primary)
    async def configure_link(
        self,
        interaction: discord.Interaction,
        button: ui.Button,
    ):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "Questa selezione appartiene a un altro utente.",
                ephemeral=True,
            )
            return

        monitor = await get_monitor_by_id(
            self.monitor["id"],
            self.user_id,
        )
        if monitor is None:
            await interaction.response.send_message(
                "Il monitor selezionato non esiste più o non è tuo.",
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            NewLinkModal(self.vinted_client, monitor)
        )


async def prompt_for_link_monitor(
    interaction: discord.Interaction,
    vinted_client: VintedClient,
):
    if interaction.guild is None:
        await interaction.response.send_message(
            "Aggiungi un link da un server in cui hai creato un monitor.",
            ephemeral=True,
        )
        return
    monitors = await get_monitors_by_user(
        interaction.user.id,
        interaction.guild.id,
    )
    if not monitors:
        await interaction.response.send_message(
            "Crea prima un monitor con `/monitor aggiungi`, poi potrai aggiungervi i link.",
            ephemeral=True,
        )
        return
    await interaction.response.send_modal(
        LinkMonitorSelectModal(
            monitors,
            vinted_client,
            interaction.user.id,
        )
    )
