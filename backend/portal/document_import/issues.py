"""Problems found while reading a document. Blocking issues stop publication until resolved."""


class Issues:
    def __init__(self):
        self.items = []

    def add(
        self, level, code, message, cell=None, *, seat=None, session=None, page=None, box=None, other=None
    ):
        source = None
        if cell is not None:
            source = cell.source()
        elif seat is not None or session is not None:
            source = (seat or session)["source"]
        elif page is not None:
            source = {"page": page, "box": box, "ref": f"Page {page}"}
        self.items.append(
            {
                "id": f"i{len(self.items) + 1}",
                "level": level,
                "code": code,
                "message": message,
                "source": source,
                "row": (seat or session or {}).get("key"),
                "detail": cell.text if cell is not None else "",
                # The class that this one clashes with. A third one at the same time is a problem of its own.
                **({"other": other["key"]} if other else {}),
            }
        )

    def block(self, code, message, cell=None, **kw):
        self.add("blocking", code, message, cell, **kw)

    def warn(self, code, message, cell=None, **kw):
        self.add("warning", code, message, cell, **kw)

    def note(self, code, message, cell=None, **kw):
        self.add("note", code, message, cell, **kw)
