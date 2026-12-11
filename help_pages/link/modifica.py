from help_pages.page import HelpPage


PAGE = HelpPage(
    name="modifica",
    description="Modifica un link di ricerca.",
    usage="/link modifica link:<link>",
    details=(
        "Scegli uno dei tuoi link per aprire il modulo precompilato. Le preferenze "
        "Autocop e DM restano invariate."
    ),
    options=(("link", "Link da modificare, indicato con monitor e nome."),),
)
