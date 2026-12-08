"""Pagination for list endpoints. Pages are numbered from 1."""


class PageError(ValueError):
    pass


def page_count(total, size):
    if size <= 0:
        raise PageError("size must be positive")
    return (total + size - 1) // size


def page_slice(items, page, size):
    """Return the items on `page` (1-based) and whether a next page exists."""
    if size <= 0:
        raise PageError("size must be positive")
    if page < 1:
        raise PageError("page must be 1 or more")
    start = (page - 1) * size
    end = start + size
    return items[start:end], end < len(items)
