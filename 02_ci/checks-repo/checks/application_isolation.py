"""Tonight's state: every application keeps an active firewall with a connected uplink to an active router."""

from typing import Any

from infrahub_sdk.checks import InfrahubCheck

from .inventory import is_reachable, parse_inventory


class ApplicationIsolation(InfrahubCheck):
    query = "lab_inventory"
    timeout = 300

    def validate(self, data: dict[str, Any]) -> None:
        inventory = parse_inventory(data)
        for application in inventory.applications:
            # One error per application, linked to it, so the Checks tab names each isolated application.
            if not is_reachable(application, inventory):
                self.log_error(
                    message=f"{application.name}: isolated, no active firewall with a connected uplink to an active router",
                    object_id=application.id,
                    object_type="ServiceApplication",
                )
