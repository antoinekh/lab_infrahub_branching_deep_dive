"""Every path from an application to a core router crosses a firewall of at least the application's criticality."""

import asyncio
from typing import Any

from infrahub_sdk.checks import InfrahubCheck

# Relative: Infrahub loads a check as commits.<sha>.checks.<file>, where `checks` alone is not a package.
from .inventory import CABLE_PATH_EXCLUDED_NAMESPACES, Application, Inventory, parse_inventory

# Application, firewall, firewall interface, cable, router interface, router.
APPLICATION_TO_ROUTER_DEPTH = 5
# The highest max_paths that Path mode accepts; at the cap it stops without saying so, and a dropped path could break the rule.
PATH_CAP = 100
# Traversal calls in flight at once: enough to hide the latency, few enough for one API worker.
CONCURRENT_APPLICATIONS = 8


# Infrahub finds this class through class_name in .infrahub.yml.
class ApplicationCriticality(InfrahubCheck):
    # The query gives the inventory; the paths come from traversal calls, which a GraphQL query cannot express.
    query = "lab_inventory"
    # The first traversal queries on a fresh branch take tens of seconds.
    timeout = 300

    # Async, so the traversal calls of several applications overlap; the SDK awaits a coroutine validate().
    async def validate(self, data: dict[str, Any]) -> None:
        # The return value is ignored: any log_error() call fails the check.
        inventory = parse_inventory(data)
        semaphore = asyncio.Semaphore(CONCURRENT_APPLICATIONS)

        async def check(application: Application) -> None:
            async with semaphore:
                await self._check_paths(application, inventory)

        await asyncio.gather(*(check(application) for application in inventory.applications))

    @staticmethod
    def _candidate_routers(application: Application, inventory: Inventory) -> set[str]:
        """Routers within the depth: attached directly, or uplinks and pair of an attached firewall.

        Taken from the inventory, not from Dependencies mode, which may not list every router it can reach.
        """
        routers: set[str] = set()
        for device_id in application.device_ids:
            if device_id in inventory.routers:
                routers.add(device_id)
            firewall = inventory.firewalls.get(device_id)
            if firewall:
                routers.update(uplink.router.id for uplink in firewall.uplinks)
                routers.update(router.id for router in inventory.pair_of(firewall))
        return routers

    async def _check_paths(self, application: Application, inventory: Inventory) -> None:
        level = application.criticality
        if not application.device_ids:
            self._error(application, f"{application.name}: not attached to the backbone")
            return
        paths_found = 0
        for router_id in sorted(self._candidate_routers(application, inventory)):
            router = inventory.routers[router_id]
            # Every path counts: the shortest one alone would hide a longer path through a weaker firewall.
            result = await self.client.traverse_paths(
                application.id,
                router_id,
                max_depth=APPLICATION_TO_ROUTER_DEPTH,
                max_paths=PATH_CAP,
                shortest_paths_only=False,
                # Through the site, every application would reach every router of the site without a cable.
                excluded_namespaces=CABLE_PATH_EXCLUDED_NAMESPACES,
                # The branch of the proposed change: without it, the check would judge main.
                branch=self.branch_name,
            )
            paths_found += len(result.paths)
            # A search cut short by the server may miss the path that breaks the rule.
            if result.truncated_at_depth is not None or len(result.paths) >= PATH_CAP:
                self._error(
                    application,
                    f"{application.name} to {router.name}: the path search was cut short, so the rule cannot be confirmed",
                )
            # The rule holds when one firewall on the path is at the level of the application or above.
            for path in result.paths:
                firewalls = [
                    inventory.firewalls[hop.node.id] for hop in path.hops if hop.node.id in inventory.firewalls
                ]
                if any(firewall.criticality.rank >= level.rank for firewall in firewalls):
                    continue
                hops = " > ".join(hop.node.display_label for hop in path.hops)
                self._error(
                    application,
                    f"{application.name} ({level.value}) reaches {router.name} without a firewall of level {level.value} or above: {hops}",
                )
        # Zero paths would pass the rule silently, so an application with no cable path to a router is an error too.
        if paths_found == 0:
            self._error(
                application,
                f"{application.name}: no cable path to a core router within {APPLICATION_TO_ROUTER_DEPTH} hops",
            )

    # Linked to the application, so the Checks tab names it; every error of one run is reported, not only the first.
    def _error(self, application: Application, message: str) -> None:
        self.log_error(message=message, object_id=application.id, object_type="ServiceApplication")
