from help_pages.page import HelpPage


PAGE = HelpPage(
    name="aggiungi",
    description="Aggiungi una ricerca a un monitor.",
    usage="/link aggiungi",
    details=(
        "Un primo modal ti fa scegliere il monitor che hai creato nel server; "
        "con **Configura link** si apre poi il modulo della ricerca. Gli annunci "
        "corrispondenti verranno pubblicati nel canale del monitor selezionato."
    ),
    options=(
        ("Monitor", "Canale in cui pubblicare gli annunci del link."),
        ("Nome del link", "Nome breve per distinguere questa ricerca."),
        ("URL della ricerca Vinted", "Link Vinted con i filtri di ricerca desiderati."),
        ("Prezzi", "Prezzo minimo e massimo facoltativi, in euro."),
        ("Parole da escludere", "Parole separate da virgole; facoltativo."),
    ),
)
