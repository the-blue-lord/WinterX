import discord
from discord import ui
from core.database import user_owns_monitor

class OfferModal(ui.Modal, title="Invia una Proposta al Venditore"):
    def __init__(self, item_id: int, item_title: str, item_price: float, currency_sym: str):
        super().__init__()
        self.item_id = item_id
        self.item_title = item_title
        self.currency_sym = currency_sym

        self.price_input = ui.TextInput(
            label=f"La tua proposta in {currency_sym}",
            placeholder=f"Es: {item_price * 0.8:.2f}",
            default=f"{item_price * 0.85:.2f}",
            required=True,
            min_length=1,
            max_length=10
        )
        self.add_item(self.price_input)

    async def on_submit(self, interaction: discord.Interaction):
        offer_val = self.price_input.value.strip()
        await interaction.response.send_message(
            f"Proposta di {offer_val} {self.currency_sym} non inviata: "
            "l'integrazione per inviare offerte a Vinted non è implementata.",
            ephemeral=True,
        )


class ItemActionsView(ui.View):
    def __init__(
        self,
        item_id: int,
        item_url: str,
        item_title: str,
        item_price: float,
        monitor_id: int,
        currency_sym: str = "€",
    ):
        super().__init__(timeout=None)
        self.item_id = item_id
        self.item_url = item_url
        self.item_title = item_title
        self.item_price = item_price
        self.monitor_id = monitor_id
        self.currency_sym = currency_sym

        # 1. Pulsante link diretto
        self.add_item(ui.Button(
            label="Apri Annuncio",
            style=discord.ButtonStyle.link,
            url=self.item_url,
            emoji="🔗"
        ))

    @ui.button(label="Avvia checkout", style=discord.ButtonStyle.primary, emoji="⚡", custom_id="item_autobuy")
    async def autobuy_btn(self, interaction: discord.Interaction, button: ui.Button):
        if not await user_owns_monitor(self.monitor_id, interaction.user.id):
            await interaction.response.send_message(
                "Azione bloccata: Autocop è disponibile solo al proprietario del monitor.",
                ephemeral=True,
            )
            return

        from core.vinted_actions import VintedActions
        actions = VintedActions()
        await interaction.response.defer(ephemeral=True)
        result = await actions.attempt_checkout(
            {
                "id": self.item_id,
                "title": self.item_title,
                "price": self.item_price,
                "url": self.item_url,
                "currency": "EUR" if self.currency_sym == "€" else None,
            },
            monitor_id=self.monitor_id,
            user_id=interaction.user.id,
        )

        if result.checkout_url:
            view = ui.View()
            view.add_item(ui.Button(
                label="Apri checkout (paga manualmente)",
                style=discord.ButtonStyle.success,
                url=result.checkout_url,
            ))
            await interaction.followup.send(result.message, view=view, ephemeral=True)
        else:
            await interaction.followup.send(result.message, ephemeral=True)

    @ui.button(label="Fai Offerta", style=discord.ButtonStyle.secondary, emoji="✉️", custom_id="item_send_offer")
    async def offer_btn(self, interaction: discord.Interaction, button: ui.Button):
        modal = OfferModal(self.item_id, self.item_title, self.item_price, self.currency_sym)
        await interaction.response.send_modal(modal)

    @ui.button(label="Salva nei Preferiti", style=discord.ButtonStyle.secondary, emoji="❤️", custom_id="item_favourite")
    async def fav_btn(self, interaction: discord.Interaction, button: ui.Button):
        from core.vinted_actions import VintedActions
        actions = VintedActions()
        _, message = await actions.favourite_item(self.item_id)
        await interaction.response.send_message(
            message,
            ephemeral=True
        )
