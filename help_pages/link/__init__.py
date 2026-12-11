from help_pages.page import HelpPage
from help_pages.link.aggiungi import PAGE as aggiungi
from help_pages.link.autocop import PAGE as autocop
from help_pages.link.dm import PAGE as dm
from help_pages.link.elenco import PAGE as elenco
from help_pages.link.informazioni import PAGE as informazioni
from help_pages.link.modifica import PAGE as modifica
from help_pages.link.rimuovi import PAGE as rimuovi


PAGE = HelpPage(
    name="link",
    description="Gestisci le ricerche Vinted dentro i monitor.",
    details=(
        "Ogni link contiene una ricerca Vinted e i suoi filtri. Quando lo aggiungi, "
        "scegli prima il monitor/canale in cui pubblicare gli annunci. DM e Autocop "
        "sono impostazioni separate per ogni link e sono disattivati inizialmente."
    ),
    usage="/link",
    children=(aggiungi, rimuovi, elenco, modifica, informazioni, dm, autocop),
)
