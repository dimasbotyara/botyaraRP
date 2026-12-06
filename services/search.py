"""Fuzzy search helpers backed by the locally vendored botyaramatch library."""
import sys
from pathlib import Path

# Keep the library available in offline deployments without a separate pip install.
_VENDOR_LIBRARY = Path(__file__).resolve().parents[1] / "vendor" / "botyaramatch"
if str(_VENDOR_LIBRARY) not in sys.path:
    sys.path.insert(0, str(_VENDOR_LIBRARY))

from botyaramatch import closest_n  # noqa: E402

CHARACTER_SEARCH_THRESHOLD = 0.65


def escape_like(term):
    """Escape the escape character and SQL LIKE wildcards in a search term."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def rank_characters(query, characters, *, limit=None):
    """Rank visible characters by best fuzzy match across their searchable fields.

    Character name is the primary field; behavior and appearance allow discovery
    by descriptive text. Stable input ordering breaks score ties.
    """
    if not query:
        return list(characters)

    candidates = list(characters)
    if not candidates:
        return []
    scored = []
    for index, character in enumerate(candidates):
        fields = [character.name or "", character.behavior or "", character.appearance or ""]
        score = max(
            (closest_n(query, [field], n=1, method="trigram", threshold=0.0, layout_fix=True)[0][1]
             for field in fields if field.strip()),
            default=0.0,
        )
        # Trigram scores on long descriptions can dominate; names also benefit
        # from the library's name-oriented Jaro-Winkler algorithm.
        name_score = closest_n(query, [character.name or ""], n=1, method="jaro", threshold=0.0, layout_fix=True)
        if name_score:
            score = max(score, name_score[0][1])
        if score >= CHARACTER_SEARCH_THRESHOLD:
            scored.append((score, index, character))
    scored.sort(key=lambda item: (-item[0], item[1]))
    ranked = [item[2] for item in scored]
    return ranked[:limit] if limit is not None else ranked
