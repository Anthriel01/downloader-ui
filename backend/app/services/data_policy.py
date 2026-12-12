"""Decides how much data a request may spend. Knows the setting and the two links, nothing else."""
from __future__ import annotations

from ..domain import DataPolicy, DataSaverMode, LinkCost, NetworkSnapshot, PeerPath, Quality
from ..ports import NetworkCostProbe, PeerPathProbe, SettingsStore

_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}


def parse_client_cost(header: str | None) -> LinkCost:
    """``X-Client-Network`` header sent by the phone app: ``cellular`` / ``metered`` / ``wifi`` / ``ethernet``."""
    value = (header or "").strip().lower()
    if value in ("cellular", "metered", "mobile"):
        return LinkCost.METERED
    if value in ("wifi", "ethernet", "free"):
        return LinkCost.FREE
    return LinkCost.UNKNOWN


class NetworkService:
    """Reads both sides of the connection for one request."""

    def __init__(self, pc_cost: NetworkCostProbe, peers: PeerPathProbe) -> None:
        self._pc = pc_cost
        self._peers = peers

    def snapshot(self, client_address: str | None, client_header: str | None) -> NetworkSnapshot:
        address = (client_address or "").strip()
        if not address or address in _LOOPBACK:
            # The PC's own browser: the "client" link is the PC's link.
            pc = self._pc.cost()
            return NetworkSnapshot(pc=pc, client=pc, path=PeerPath.LOCAL)
        path, relay = self._peers.path_to(address)
        return NetworkSnapshot(pc=self._pc.cost(), client=parse_client_cost(client_header), path=path, relay=relay)


class DataPolicyService:
    def __init__(self, settings: SettingsStore) -> None:
        self._settings = settings

    def policy(self, net: NetworkSnapshot) -> DataPolicy:
        s = self._settings.get()
        mode = DataSaverMode(s.data_saver)
        if mode == DataSaverMode.OFF:
            active, reason = False, "Data saver is off"
        elif mode == DataSaverMode.ON:
            active, reason = True, "Data saver is on"
        elif net.pc == LinkCost.METERED and net.client == LinkCost.METERED and net.path != PeerPath.LOCAL:
            active, reason = True, "The PC and the phone are both on metered links"
        elif net.pc == LinkCost.METERED:
            active, reason = True, "The PC is on a metered link"
        elif net.client == LinkCost.METERED:
            active, reason = True, "The phone is on mobile data"
        else:
            active, reason = False, "No metered link detected"
        confirm = s.confirm_above_mb * 1024 * 1024 if active and s.confirm_above_mb > 0 else None
        return DataPolicy(
            saver=active,
            reason=reason,
            quality_cap=Quality(s.saver_quality) if active else None,
            smallest_formats=active,
            previews=not active,
            confirm_above_bytes=confirm,
        )
