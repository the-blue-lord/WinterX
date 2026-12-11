from help_pages.page import HelpPage


PAGE = HelpPage(
    name="imposta",
    description="Imposta o aggiorna il token Vinted.",
    usage="/autocop imposta",
    details=(
        "Il modulo mostra il token già salvato, se disponibile, e puoi "
        "modificarlo prima di inviare. Il token è cifrato nel database e "
        "associato al tuo account Discord; la sua validità non viene verificata. "
        "Servono solo le credenziali Vinted: spedizione e pagamento restano "
        "da controllare manualmente su Vinted."
    ),
    options=(
        ("Token Vinted", "Token personale usato per autorizzare i tentativi Autocop."),
    ),
)
