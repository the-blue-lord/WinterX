from help_pages.page import HelpPage
from help_pages.autocop import PAGE as autocop
from help_pages.link import PAGE as link
from help_pages.monitor import PAGE as monitor


PAGE = HelpPage(
    name="WinterX",
    description=(
        "WinterX controlla le ricerche Vinted che configuri e ti avvisa quando "
        "trova nuovi annunci compatibili."
    ),
    details=(
        "WinterX controlla le ricerche Vinted, applica i filtri e pubblica i nuovi "
        "annunci nei canali dedicati: un monitor è un canale e può contenere "
        "più link di ricerca. I DM sono facoltativi. Autocop può tentare di "
        "aprire il checkout, ma non effettua pagamenti. La dashboard offre "
        "pannelli di gestione. Usa `/autocop imposta` per configurare il tuo "
        "token e `/link autocop` per scegliere quali ricerche possono fare "
        "un tentativo. `/setup` verifica la configurazione e `/test` invia un "
        "annuncio di prova. Usa il menu o `command` per aprire una pagina."
    ),
    usage="/help [command]",
    options=(
        (
            "command (facoltativo)",
            "Scrivi o scegli un percorso come `monitor`, `link aggiungi` o "
            "`autocop imposta` per aprire direttamente quella pagina della guida.",
        ),
    ),
    children=(monitor, link, autocop),
)
