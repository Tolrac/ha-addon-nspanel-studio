"""Petits outils partagés."""
import re
import unicodedata


def slugify(text: str, separator: str = "_") -> str:
    """Même résultat que `homeassistant.util.slugify` pour les noms d'appareils (minuscules, sans accents, `_`)."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", separator, text).strip(separator)
