from help_pages.page import HelpPage


PAGE = HelpPage(
    name="autocop",
    description="Attiva o disattiva Autocop per un link.",
    usage="/link autocop link:<link> enabled:<Sì|No>",
    details=(
        "Autocop è disattivato di default. Attivandolo, il bot può tentare di "
        "aprire il checkout per gli annunci corrispondenti, se token e limiti "
        "utente lo consentono. Una risposta positiva di Vinted non garantisce "
        "prenotazione o acquisto; il pagamento resta manuale."
    ),
    options=(
        ("link", "Link per cui abilitare o disabilitare Autocop."),
        ("enabled", "Sì per attivare i tentativi, No per disattivarli."),
    ),
)
