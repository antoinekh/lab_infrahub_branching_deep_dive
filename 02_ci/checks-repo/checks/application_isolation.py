"""Tonight's state: every application keeps an active firewall with a connected uplink to an active router."""

from typing import Any

from infrahub_sdk.checks import InfrahubCheck

# Relative: Infrahub loads a check as commits.<sha>.checks.<file>, where `checks` alone is not a package.
from .inventory import is_reachable, parse_inventory


# Infrahub finds this class through class_name in .infrahub.yml.
class ApplicationIsolation(InfrahubCheck):
    # The same query as the two design checks: one inventory, read once per check.
    query = "lab_inventory"
    # The whole run, query included: the default of 60 s is tight on a busy laptop.
    timeout = 300

    def validate(self, data: dict[str, Any]) -> None:
        # The return value is ignored: any log_error() call fails the check.
        inventory = parse_inventory(data)
        for application in inventory.applications:
            # A state rule, shared with step 3: planned cables and firewalls in maintenance do not count here.
            # One error per application, linked to it, so the Checks tab names each isolated application.
            if not is_reachable(application, inventory):
                self.log_error(
                    message=f"{application.name}: isolated, no active firewall with a connected uplink to an active router",
                    object_id=application.id,
                    object_type="ServiceApplication",
                )
