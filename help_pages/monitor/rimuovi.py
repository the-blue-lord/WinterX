from help_pages.page import HelpPage


PAGE = HelpPage(
    name="rimuovi",
    description="Elimina monitor, canale e link.",
    usage="/monitor rimuovi monitor:<nome>",
    details=(
        "Scegli il monitor da eliminare. Il bot rimuove il canale Discord e "
        "tutti i link di ricerca associati; l'operazione non si può annullare."
    ),
    options=(
        (
            "monitor",
            "Scegli dall'elenco dei monitor che hai creato in questo server.",
        ),
    ),
)
