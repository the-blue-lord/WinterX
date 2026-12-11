from help_pages.page import HelpPage
from help_pages.monitor.aggiungi import PAGE as aggiungi
from help_pages.monitor.rimuovi import PAGE as rimuovi


PAGE = HelpPage(
    name="monitor",
    description="Crea e rimuovi i canali monitor.",
    details=(
        "Un monitor è un canale Discord che può raccogliere più link di ricerca. "
        "Crearlo non avvia ricerche: aggiungi poi i link con `/link aggiungi`. "
        "Rimuovere un monitor elimina il suo canale e tutti i link contenuti."
    ),
    usage="/monitor",
    children=(aggiungi, rimuovi),
)
