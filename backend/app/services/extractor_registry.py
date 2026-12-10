"""Ordered chain of extractors (Chain of Responsibility + fallback)."""
from __future__ import annotations

import logging
from typing import Callable

from ..domain import ExtractionError, NoMediaFound, OperationCancelled, ResolvedSource, ResolveOptions, UnsupportedUrl
from ..domain.errors import humanize
from ..ports import Extractor

log = logging.getLogger(__name__)

# Errors with these codes are "soft": another extractor may do better, and if every
# extractor fails we prefer to report a more specific error from someone else.
_SOFT_CODES = {"unsupported", "no_media", "error"}


class ExtractorRegistry:
    """Tries extractors in registration order; the first that supports the URL *and*
    resolves at least one item wins. Adding a site = ``registry.register(NewExtractor())``
    in the composition root; nothing else changes."""

    def __init__(self, extractors: list[Extractor] | None = None) -> None:
        self._extractors: list[Extractor] = []
        for ex in extractors or []:
            self.register(ex)

    def register(self, extractor: Extractor, *, first: bool = False) -> None:
        if any(e.name == extractor.name for e in self._extractors):
            raise ValueError(f"extractor {extractor.name!r} already registered")
        if first:
            self._extractors.insert(0, extractor)
        else:
            self._extractors.append(extractor)

    @property
    def names(self) -> list[str]:
        return [e.name for e in self._extractors]

    def get(self, name: str) -> Extractor:
        for e in self._extractors:
            if e.name == name:
                return e
        raise KeyError(name)

    def resolve(self, url: str, opts: ResolveOptions,
                cancelled: Callable[[], bool] = lambda: False) -> tuple[Extractor, ResolvedSource]:
        errors: list[ExtractionError] = []
        tried = 0
        for extractor in self._extractors:
            if cancelled():
                raise OperationCancelled()
            try:
                if not extractor.supports(url):
                    continue
            except Exception:  # a buggy supports() must not break the chain
                log.exception("supports() failed in %s", extractor.name)
                continue
            tried += 1
            try:
                source = extractor.resolve(url, opts, cancelled)
            except OperationCancelled:
                raise
            except ExtractionError as exc:
                log.info("%s could not resolve %s: %s", extractor.name, url, exc)
                errors.append(exc)
                continue
            except Exception as exc:  # library blew up: treat like an extraction error
                log.info("%s crashed on %s: %r", extractor.name, url, exc)
                errors.append(ExtractionError(humanize(str(exc))))
                continue
            if cancelled():
                raise OperationCancelled()
            if not source.items:
                errors.append(NoMediaFound())
                continue
            return extractor, source
        if not tried:
            raise UnsupportedUrl()
        specific = [e for e in errors if e.code not in _SOFT_CODES]
        if specific:
            raise specific[0]
        generic = [e for e in errors if e.code == "error"]
        if generic:
            raise generic[0]
        raise errors[0] if errors else NoMediaFound()
