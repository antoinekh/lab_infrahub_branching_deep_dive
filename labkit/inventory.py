"""The lab inventory read by the checks and the scripts: routers, firewalls with their uplinks, and applications.

The checks repository links to this file, and its publish step copies it in, because a check can only import files of its own repository.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

# The site links every device of a site in 3 hops; it carries no traffic, so cable paths leave it out.
CABLE_PATH_EXCLUDED_NAMESPACES = ["Location"]


# The order of the members is the order of the levels: a firewall protects every level up to its own.
class Criticality(Enum):
    NON_PROD = "non_prod"
    PROD = "prod"
    RESTRICTED = "restricted"

    @property
    def rank(self) -> int:
        return list(Criticality).index(self)


@dataclass(frozen=True)
class Router:
    id: str
    name: str
    status: str
    location_id: str


@dataclass(frozen=True)
class Uplink:
    cable: str
    cable_status: str
    router: Router


@dataclass
class Firewall:
    id: str
    name: str
    criticality: Criticality
    status: str
    location_id: str
    uplinks: list[Uplink] = field(default_factory=list)


@dataclass(frozen=True)
class Application:
    id: str
    name: str
    criticality: Criticality
    device_ids: tuple[str, ...]


@dataclass(frozen=True)
class Inventory:
    routers: dict[str, Router]
    firewalls: dict[str, Firewall]
    applications: list[Application]

    def pair_of(self, firewall: Firewall) -> list[Router]:
        """The core routers of the firewall's own site: the pair it must be dual-homed to."""
        return sorted(
            (router for router in self.routers.values() if router.location_id == firewall.location_id),
            # Sorted by name, so a check can compare it with the sorted names of the uplinks.
            key=lambda router: router.name,
        )


def _location_id(node: dict[str, Any]) -> str:
    location = node["location"]["node"]
    return location["id"] if location else ""


def _uplinks(firewall: dict[str, Any], routers: dict[str, Router]) -> list[Uplink]:
    """Each cable from a firewall interface to a core router; cables to anything else are not uplinks."""
    uplinks: list[Uplink] = []
    for interface in firewall["interfaces"]["edges"]:
        cable = (interface["node"].get("connector") or {}).get("node")
        if not cable:
            continue
        for endpoint in cable["connected_endpoints"]["edges"]:
            device = endpoint["node"]["device"]["node"]
            if device["id"] in routers:
                uplinks.append(Uplink(cable["label"]["value"], cable["status"]["value"], routers[device["id"]]))
    return uplinks


def parse_inventory(data: dict[str, Any]) -> Inventory:
    """Turn the GraphQL answer into dataclasses, keyed by id, because relationships in the answer point to ids."""
    routers = {
        edge["node"]["id"]: Router(
            id=edge["node"]["id"],
            name=edge["node"]["name"]["value"],
            status=edge["node"]["status"]["value"],
            location_id=_location_id(edge["node"]),
        )
        for edge in data["DcimDevice"]["edges"]
    }
    firewalls = {
        edge["node"]["id"]: Firewall(
            id=edge["node"]["id"],
            name=edge["node"]["name"]["value"],
            criticality=Criticality(edge["node"]["criticality"]["value"]),
            status=edge["node"]["status"]["value"],
            location_id=_location_id(edge["node"]),
            uplinks=_uplinks(edge["node"], routers),
        )
        for edge in data["SecurityFirewall"]["edges"]
    }
    applications = [
        Application(
            id=edge["node"]["id"],
            name=edge["node"]["name"]["value"],
            criticality=Criticality(edge["node"]["criticality"]["value"]),
            device_ids=tuple(device["node"]["id"] for device in edge["node"]["devices"]["edges"]),
        )
        for edge in data["ServiceApplication"]["edges"]
    ]
    return Inventory(routers=routers, firewalls=firewalls, applications=applications)


# Example input, from the seed on main (ids shortened, location_id left out):
#
#   application = Application(id="app-1", name="webshop-01", criticality=Criticality.PROD, device_ids=("fw-1",))
#
#   inventory.firewalls = {  # 9 firewalls, by id
#       "fw-1": Firewall(id="fw-1", name="fw-par-p01", criticality=Criticality.PROD, status="active", uplinks=[
#           Uplink(cable="fw-par-p01--rtr-par-01", cable_status="connected",
#                  router=Router(id="rtr-1", name="rtr-par-01", status="active")),
#           Uplink(cable="fw-par-p01--rtr-par-02", cable_status="connected",
#                  router=Router(id="rtr-2", name="rtr-par-02", status="active")),
#       ]),
#       ...
#   }
#   inventory.routers = {"rtr-1": Router(...), "rtr-2": Router(...), ...}  # 6 core routers, by id
#
# A device id of the application is either a firewall id or a router id (a direct attachment).
# Here webshop-01 is reachable through both uplinks; with rtr-par-01 and rtr-par-02 in maintenance, it is not.
def is_reachable(application: Application, inventory: Inventory) -> bool:
    """The state rule: can traffic reach the application tonight?

    A path in the graph only says that the application is connected (exposed); the status of each device and cable on
    that path says whether traffic flows. So the rule reads the statuses, not the graph traversal.
    """
    # One working device is enough: an application attached to two devices survives the loss of one.
    for device_id in application.device_ids:
        # A direct attachment to a router is a bypass for the criticality check, but it carries traffic.
        router = inventory.routers.get(device_id)
        if router and router.status == "active":
            return True
        firewall = inventory.firewalls.get(device_id)
        # A firewall in maintenance carries no traffic, whatever its cables.
        if not firewall or firewall.status != "active":
            continue
        # Dual homing: one working uplink is enough, so one router in maintenance impacts nothing while its pair is up.
        # A planned cable is in the design but carries no traffic yet, so only "connected" counts.
        if any(uplink.cable_status == "connected" and uplink.router.status == "active" for uplink in firewall.uplinks):
            return True
    return False
