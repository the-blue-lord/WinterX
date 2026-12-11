from help_pages.page import HelpPage


PAGE = HelpPage(
    name="aggiungi",
    description="Crea un monitor vuoto e il suo canale.",
    usage="/monitor aggiungi",
    details=(
        "Inserisci il nome del monitor. Il bot crea un canale dedicato, ancora "
        "vuoto: usa `/link aggiungi` per aggiungere una o più ricerche."
    ),
    options=(
        ("Nome", "Nome breve mostrato nei comandi e nel canale Discord."),
    ),
)
