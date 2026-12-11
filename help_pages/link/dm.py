from help_pages.page import HelpPage


PAGE = HelpPage(
    name="dm",
    description="Attiva o disattiva i DM per un link.",
    usage="/link dm link:<link> enabled:<Sì|No>",
    details=(
        "I DM sono facoltativi e disattivati di default. Le notifiche nel canale "
        "del monitor continuano indipendentemente da questa impostazione."
    ),
    options=(
        ("link", "Link per cui modificare le notifiche."),
        ("enabled", "Sì per attivare i DM, No per disattivarli."),
    ),
)
