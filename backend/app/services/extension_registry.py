"""Registry of extensions. Adding one = new class + one ``register`` call in the container."""
from __future__ import annotations

from ..domain import ExtensionManifest, NotFound
from ..ports import Extension


class ExtensionRegistry:
    def __init__(self, extensions: list[Extension] | None = None) -> None:
        self._items: dict[str, Extension] = {}
        for ext in extensions or []:
            self.register(ext)

    def register(self, ext: Extension) -> None:
        ext_id = ext.manifest.id
        if ext_id in self._items:
            raise ValueError(f"extension {ext_id!r} already registered")
        self._items[ext_id] = ext

    def get(self, ext_id: str) -> Extension:
        try:
            return self._items[ext_id]
        except KeyError:
            raise NotFound("Extension not found") from None

    def manifests(self) -> list[ExtensionManifest]:
        return [e.manifest for e in self._items.values()]
