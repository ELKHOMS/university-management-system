from django import template

register = template.Library()


@register.filter
def pct(value, digits=0):
    """0.873 -> '87%'; None -> '–'."""
    if value is None or value == "":
        return "–"
    return f"{float(value) * 100:.{int(digits)}f}%"


@register.filter
def dash(value):
    return "–" if value is None or value == "" else value


@register.filter
def boolicon(value):
    return "Yes" if value is True else ("No" if value is False else value)


@register.filter
def grade_class(letter):
    if not letter:
        return "secondary"
    return {"A": "success", "B": "primary", "C": "info", "D": "warning", "F": "danger"}.get(letter[0], "secondary")


@register.filter
def rate_class(rate):
    if rate is None:
        return "secondary"
    return "success" if rate >= 0.9 else ("warning" if rate >= 0.75 else "danger")
