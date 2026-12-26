"""Global record search: each module contributes a provider (#1875)."""

from app.core.search.registry import SearchRegistry, search_registry
from app.core.search.types import SearchHandler, SearchHit, SearchProvider

__all__ = [
    "SearchHandler",
    "SearchHit",
    "SearchProvider",
    "SearchRegistry",
    "search_registry",
]
