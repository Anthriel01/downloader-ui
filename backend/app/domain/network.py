"""Network and data-saving vocabulary. Pure values, no I/O.

The PC and the phone can each be on any kind of link (home Wi-Fi, a phone hotspot, a metered
office network...). Nothing here assumes a particular setup: the policy only looks at what the
probes report about each side and at the user's setting.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .models import Quality


class LinkCost(str, Enum):
    """How expensive a network link is for the user."""

    FREE = "free"          # unmetered (home / campus Wi-Fi, Ethernet)
    METERED = "metered"    # mobile data, a hotspot, or a link the OS marks as metered
    UNKNOWN = "unknown"


class PeerPath(str, Enum):
    """How the phone reaches the PC through the VPN."""

    DIRECT = "direct"      # peer-to-peer: bytes go straight between the two devices
    RELAY = "relay"        # through a relay server: every byte crosses the internet
    LOCAL = "local"        # the request came from this PC itself
    UNKNOWN = "unknown"


class DataSaverMode(str, Enum):
    AUTO = "auto"   # on while the PC or the phone is on a metered link
    ON = "on"
    OFF = "off"


@dataclass(frozen=True)
class NetworkSnapshot:
    pc: LinkCost
    client: LinkCost
    path: PeerPath
    relay: str | None = None  # relay region, e.g. "fra", when path is RELAY

    @property
    def any_metered(self) -> bool:
        return LinkCost.METERED in (self.pc, self.client)


@dataclass(frozen=True)
class DataPolicy:
    """What a request should do to save data. Computed by ``DataPolicyService``."""

    saver: bool
    reason: str
    quality_cap: Quality | None      # never download above this quality
    smallest_formats: bool           # among equal resolutions, prefer the smallest file
    previews: bool                   # load thumbnails / frame strips
    confirm_above_bytes: int | None  # ask before a transfer bigger than this

    def cap(self, requested: Quality) -> Quality:
        """``requested`` lowered to the cap (audio stays audio; "best" becomes the cap)."""
        cap = self.quality_cap
        if not self.saver or cap is None or requested == Quality.AUDIO:
            return requested
        if cap == Quality.AUDIO:
            return Quality.AUDIO
        want = requested.max_height
        limit = cap.max_height or 0
        return cap if want is None or want > limit else requested

    def to_public(self) -> dict:
        return {
            "saver": self.saver,
            "reason": self.reason,
            "quality_cap": self.quality_cap.value if self.quality_cap else None,
            "smallest_formats": self.smallest_formats,
            "previews": self.previews,
            "confirm_above_bytes": self.confirm_above_bytes,
        }
