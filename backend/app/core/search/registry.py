"""Registry of search providers collected from the active modules."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.core.search.types import SearchProvider

if TYPE_CHECKING:
    from app.core.plugins.base import BaseModule

logger = logging.getLogger(__name__)


class SearchRegistryError(Exception):
    """Raised when two modules register the same provider key."""


class SearchRegistry:
    """Providers keyed by ``key``, filled when a module is mounted.

    Same lifecycle as the tool and erasure registries: written at boot by
    the loader, read per request, rebuilt on restart after an uninstall.
    """

    def __init__(self) -> None:
        self._providers: dict[str, SearchProvider] = {}
        self._owners: dict[str, str] = {}

    def register_from(self, module: BaseModule) -> None:
        for provider in module.get_search_providers():
            if provider.key in self._providers:
                raise SearchRegistryError(
                    f"Search provider '{provider.key}' is already registered "
                    f"(owner: {self._owners[provider.key]})"
                )
            self._providers[provider.key] = provider
            self._owners[provider.key] = module.name
            logger.info("Registered search provider: %s", provider.key)

    def providers(self) -> list[SearchProvider]:
        return sorted(self._providers.values(), key=lambda p: (p.order, p.key))

    def clear(self) -> None:
        """Reset the registry. Test-only."""
        self._providers.clear()
        self._owners.clear()


search_registry = SearchRegistry()
