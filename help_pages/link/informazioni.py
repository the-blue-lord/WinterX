from help_pages.page import HelpPage


PAGE = HelpPage(
    name="informazioni",
    description="Mostra la configurazione di un link.",
    usage="/link informazioni link:<link>",
    details="Visualizza ricerca, prezzi, parole escluse e stato di DM e Autocop.",
    options=(("link", "Link da consultare, indicato con monitor e nome."),),
)
