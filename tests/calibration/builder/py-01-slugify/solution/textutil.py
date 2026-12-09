"""Small text helpers used by the site generator."""
import re
import unicodedata


def normalize_space(text):
    """Collapse runs of whitespace to one space and strip the ends."""
    return re.sub(r"\s+", " ", text).strip()


def slugify(text, max_len=60):
    """Turn a title into a URL slug."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(text) > max_len:
        text = text[:max_len].rstrip("-")
    return text


def word_count(text):
    return len(normalize_space(text).split(" ")) if text.strip() else 0
