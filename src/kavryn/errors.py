"""Exceptions shown to people. Messages must say what to do next."""

from __future__ import annotations


class KavrynError(Exception):
    """Base class for every expected Kavryn failure."""


class ConfigError(KavrynError):
    """``kavryn.toml`` is missing, unreadable or invalid."""


class BlockedError(KavrynError):
    """The action was refused before anything ran."""
