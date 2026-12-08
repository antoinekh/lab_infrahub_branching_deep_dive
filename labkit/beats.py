"""Run a demo step one beat at a time, from the command line."""

import argparse
import asyncio
from collections.abc import Awaitable, Callable

from infrahub_sdk import InfrahubClient

Beat = Callable[[InfrahubClient], Awaitable[None]]


def run_beats(description: str, beats: dict[str, Beat]) -> None:
    """Run the beat named on the command line: each beat is one step of a live demo, done by script."""
    # The docstring of each beat is its help line, so --help lists the beats with no other text to keep in sync.
    epilog = "beats:\n" + "\n".join(f"  {name:<14} {beat.__doc__}" for name, beat in beats.items())
    parser = argparse.ArgumentParser(
        description=description, epilog=epilog, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("beat", choices=list(beats), metavar="BEAT", help="the demo beat to run, see below")
    args = parser.parse_args()
    asyncio.run(beats[args.beat](InfrahubClient()))
