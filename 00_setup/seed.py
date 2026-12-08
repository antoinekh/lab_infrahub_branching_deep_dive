"""Seed the lab: router pairs per site, firewalls dual-homed to their pair, and the applications behind them."""

import argparse
import asyncio
import itertools
import time
from dataclasses import dataclass
from enum import Enum

from infrahub_sdk import Config, InfrahubClient
from infrahub_sdk.node import InfrahubNode

SITE_NAMES = ["par", "lys", "mrs", "bdx", "lil", "nte", "stg", "tls", "nce", "ren"]
PAIR_LINK_PORT = "et-0/0/0"
NEXT_SITE_PORT = "et-0/0/1"
PREVIOUS_SITE_PORT = "et-0/0/2"
FIREWALL_PORTS = ("eth1", "eth2")


class Criticality(Enum):
    NON_PROD = "non_prod"
    PROD = "prod"
    RESTRICTED = "restricted"


@dataclass(frozen=True)
class Level:
    criticality: Criticality
    firewall_suffix: str
    router_port: str
    ip_octet: int
    applications: tuple[str, str]


LEVELS = (
    Level(Criticality.NON_PROD, "np01", "et-0/0/10", 1, ("staging", "sandbox")),
    Level(Criticality.PROD, "p01", "et-0/0/11", 2, ("webshop", "crm")),
    Level(Criticality.RESTRICTED, "r01", "et-0/0/12", 3, ("payments", "cardvault")),
)


@dataclass(frozen=True)
class Site:
    index: int
    name: str

    @property
    def routers(self) -> tuple[str, str]:
        return f"rtr-{self.name}-01", f"rtr-{self.name}-02"


@dataclass(frozen=True)
class Link:
    a_device: str
    a_port: str
    b_device: str
    b_port: str

    @property
    def label(self) -> str:
        return f"{self.a_device}--{self.b_device}"


def site_name(index: int) -> str:
    base = SITE_NAMES[index % len(SITE_NAMES)]
    return base if index < len(SITE_NAMES) else f"{base}{index // len(SITE_NAMES)}"


def backbone_links(sites: list[Site]) -> list[Link]:
    """One link inside each pair, and two planes (odd and even routers) that chain the sites in order.

    A chain, not a ring: a later run with more sites only appends links, so the seed stays idempotent.
    """
    links = [Link(site.routers[0], PAIR_LINK_PORT, site.routers[1], PAIR_LINK_PORT) for site in sites]
    for site, following in itertools.pairwise(sites):
        for plane in (0, 1):
            links.append(Link(site.routers[plane], NEXT_SITE_PORT, following.routers[plane], PREVIOUS_SITE_PORT))
    return links


def firewall_name(site: Site, level: Level) -> str:
    return f"fw-{site.name}-{level.firewall_suffix}"


def firewall_links(site: Site) -> list[Link]:
    return [
        Link(firewall_name(site, level), firewall_port, router, level.router_port)
        for level in LEVELS
        for firewall_port, router in zip(FIREWALL_PORTS, site.routers)
    ]


async def save_all(client: InfrahubClient, nodes: list[InfrahubNode]) -> None:
    batch = await client.create_batch()
    for node in nodes:
        batch.add(task=node.save, node=node, allow_upsert=True)
    async for _ in batch.execute():
        pass


async def main(sites_count: int, branch: str) -> None:
    client = InfrahubClient(config=Config(default_branch=branch))
    sites = [Site(index=index, name=site_name(index)) for index in range(sites_count)]
    started = time.monotonic()

    locations = {site.name: await client.create(kind="LocationSite", name=site.name) for site in sites}
    await save_all(client, list(locations.values()))

    devices: dict[str, InfrahubNode] = {}
    for site in sites:
        for router in site.routers:
            devices[router] = await client.create(
                kind="DcimDevice", name=router, role="core", status="active", location=locations[site.name]
            )
        for level in LEVELS:
            name = firewall_name(site, level)
            devices[name] = await client.create(
                kind="SecurityFirewall",
                name=name,
                criticality=level.criticality.value,
                status="active",
                location=locations[site.name],
            )
    await save_all(client, list(devices.values()))

    links = backbone_links(sites) + [link for site in sites for link in firewall_links(site)]
    interfaces: dict[tuple[str, str], InfrahubNode] = {}
    for link in links:
        for device, port in ((link.a_device, link.a_port), (link.b_device, link.b_port)):
            interfaces[(device, port)] = await client.create(
                kind="InterfacePhysical", name=port, device=devices[device], status="active"
            )
    await save_all(client, list(interfaces.values()))

    cables = [
        await client.create(
            kind="DcimCable",
            label=link.label,
            status="connected",
            connected_endpoints=[interfaces[(link.a_device, link.a_port)], interfaces[(link.b_device, link.b_port)]],
        )
        for link in links
    ]
    await save_all(client, cables)

    applications: list[InfrahubNode] = []
    for site in sites:
        for level in LEVELS:
            for host, base in enumerate(level.applications, start=1):
                applications.append(
                    await client.create(
                        kind="ServiceApplication",
                        name=f"{base}-{site.index + 1:02d}",
                        criticality=level.criticality.value,
                        service_ip=f"10.{site.index + 1}.{level.ip_octet}.{host}/32",
                        devices=[devices[firewall_name(site, level)]],
                    )
                )
    await save_all(client, applications)

    routers = sum(len(site.routers) for site in sites)
    print(
        f"sites={len(sites)} routers={routers} firewalls={len(devices) - routers} "
        f"applications={len(applications)} cables={len(cables)} seconds={time.monotonic() - started:.1f}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sites", type=int, default=3, help="number of sites, from par (default: 3)")
    parser.add_argument("--branch", default="main")
    args = parser.parse_args()
    asyncio.run(main(sites_count=args.sites, branch=args.branch))
