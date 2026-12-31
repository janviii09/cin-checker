"""The registry interface. The data.gov.in adapter and cache are not built yet."""

from typing import Protocol

from .models import RegistryResult


class RegistryUnavailable(Exception):
    """The source could not answer, so nothing is known about the CIN."""


class Registry(Protocol):
    async def lookup(self, cin: str) -> RegistryResult:
        """Look up a canonical, well-formed CIN, or raise RegistryUnavailable."""
        ...


class UnconfiguredRegistry:
    """Stands in until the real adapter exists. It never claims NOT_FOUND."""

    async def lookup(self, cin: str) -> RegistryResult:
        raise RegistryUnavailable("no registry source is configured")
