from dataclasses import dataclass


@dataclass(frozen=True)
class HelpPage:
    name: str
    description: str
    details: str = ""
    usage: str = ""
    options: tuple[tuple[str, str], ...] = ()
    children: tuple["HelpPage", ...] = ()


def get_help_page(path: tuple[str, ...]) -> HelpPage | None:
    from help_pages import PAGE

    page = PAGE
    for part in path:
        page = next(
            (child for child in page.children if child.name == part),
            None,
        )
        if page is None:
            return None
    return page


def iter_help_pages(
    page: HelpPage,
    path: tuple[str, ...] = (),
):
    for child in page.children:
        child_path = path + (child.name,)
        yield child_path, child
        yield from iter_help_pages(child, child_path)
