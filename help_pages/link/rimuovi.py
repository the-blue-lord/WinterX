from help_pages.page import HelpPage


PAGE = HelpPage(
    name="rimuovi",
    description="Rimuovi una ricerca da un monitor.",
    usage="/link rimuovi link:<link>",
    details=(
        "Seleziona dall'elenco il link da rimuovere. Il link viene eliminato "
        "dal database; il monitor e il suo canale restano."
    ),
    options=(("link", "Elenco dei tuoi link, indicati con monitor e nome."),),
)
