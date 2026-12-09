"""Language negotiation for public HTML, independent of API defaults."""
from app.i18n import SUPPORTED_LANGS


def web_language(query: str | None, accept: str = "", preference: str | None = None) -> str:
    def base(value):
        return value.strip().lower().split("-", 1)[0]
    if query is not None:
        value = base(query)
        return value if value in SUPPORTED_LANGS else "en"
    if preference and base(preference) in SUPPORTED_LANGS:
        return base(preference)
    choices = []
    for index, item in enumerate(accept.split(",")):
        parts = item.split(";")
        quality = 1.0
        try:
            for part in parts[1:]:
                if part.strip().startswith("q="):
                    quality = float(part.strip()[2:])
        except ValueError:
            continue
        value = base(parts[0])
        if value in SUPPORTED_LANGS and 0 < quality <= 1:
            choices.append((-quality, index, value))
    return min(choices)[2] if choices else "en"
