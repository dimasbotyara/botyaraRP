"""Helpers for literal substring searches with SQL LIKE."""


def escape_like(term):
    """Escape the escape character and SQL LIKE wildcards in a search term."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
