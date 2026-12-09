"""Every firewall has an uplink to each of the two core routers of its own site, and to no other router."""

from typing import Any

from infrahub_sdk.checks import InfrahubCheck

# Relative: Infrahub loads a check as commits.<sha>.checks.<file>, where `checks` alone is not a package.
from .inventory import parse_inventory

# A planned cable counts: this rule checks the design, not tonight's state.
UPLINK_CABLE_STATUSES = {"connected", "planned"}


# Infrahub finds this class through class_name in .infrahub.yml.
class FirewallDualHoming(InfrahubCheck):
    # Infrahub runs this query on the branch of the proposed change and gives the result to validate().
    query = "lab_inventory"
    # The whole run, query included: the default of 60 s is tight on a busy laptop.
    timeout = 300

    def validate(self, data: dict[str, Any]) -> None:
        # The return value is ignored: any log_error() call fails the check.
        inventory = parse_inventory(data)
        for firewall in inventory.firewalls.values():
            pair = inventory.pair_of(firewall)
            uplinks = [uplink for uplink in firewall.uplinks if uplink.cable_status in UPLINK_CABLE_STATUSES]
            uplink_routers = sorted(uplink.router.name for uplink in uplinks)
            expected = [router.name for router in pair]
            # One sorted list catches a single uplink, two uplinks to one router and a router of another pair.
            if len(pair) != 2 or uplink_routers != expected:
                # Linked to the firewall for the Checks tab; the loop goes on, so one run reports every faulty firewall.
                self.log_error(
                    message=f"{firewall.name}: {len(uplinks)} uplink(s) to {', '.join(uplink_routers) or 'nothing'}, expected one to each of {', '.join(expected) or 'a router pair in its site'}",
                    object_id=firewall.id,
                    object_type="SecurityFirewall",
                )
                continue
            planned = sum(uplink.cable_status == "planned" for uplink in uplinks)
            # A pass that still deserves a look: an information message shows in the Checks tab without a failure.
            if planned:
                self.log_info(
                    message=f"{firewall.name}: {len(uplinks)} uplinks ({planned} planned)",
                    object_id=firewall.id,
                    object_type="SecurityFirewall",
                )
