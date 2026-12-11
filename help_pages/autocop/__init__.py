from help_pages.page import HelpPage
from help_pages.autocop.imposta import PAGE as imposta


PAGE = HelpPage(
    name="autocop",
    description="Configura Autocop: token personale.",
    details=(
        "Autocop usa il tuo token Vinted per tentare di aprire il checkout degli "
        "annunci trovati dai link che hai attivato. Il bot non completa "
        "l'acquisto né il pagamento. Configura il token qui; l'attivazione "
        "per ciascun link si gestisce con `/link autocop`."
    ),
    usage="/autocop",
    children=(imposta,),
)
