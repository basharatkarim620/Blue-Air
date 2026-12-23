"""Blue Air Link: PC <-> Android cross-device pairing, command routing, mDNS, and WS server."""

from .mdns import DISCOVER_MAGIC, MDNSAdvertiser, discover_lan
from .protocol import (
    DEFAULT_DISCOVERY_PORT,
    DEFAULT_LINK_PORT,
    LINK_EVENTS,
    LINK_WS_PATH,
    MDNS_SERVICE_TYPE,
    PairingInfo,
    build_link_frame,
    generate_device_id,
    generate_pin,
    parse_pairing_uri,
)
from .router import RouteDecision, route_command
from .server import LinkPeer, LinkServer

__all__ = [
    "DEFAULT_DISCOVERY_PORT",
    "DEFAULT_LINK_PORT",
    "DISCOVER_MAGIC",
    "LINK_EVENTS",
    "LINK_WS_PATH",
    "LinkPeer",
    "LinkServer",
    "MDNSAdvertiser",
    "MDNS_SERVICE_TYPE",
    "PairingInfo",
    "RouteDecision",
    "build_link_frame",
    "discover_lan",
    "generate_device_id",
    "generate_pin",
    "parse_pairing_uri",
    "route_command",
]
