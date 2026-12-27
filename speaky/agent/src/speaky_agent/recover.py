"""Close a crashed turn only after the operator has confirmed its worker stopped."""

import argparse
import asyncio
from uuid import UUID

from speaky_agent.config import Settings, TextSettings
from speaky_agent.infrastructure.persistence import Postgres


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stopped-owner", type=UUID, required=True)
    args = parser.parse_args()
    settings = TextSettings.model_validate({})
    store = Postgres(
        Settings.model_validate({}).database_url.get_secret_value(),
        settings.agent_io_timeout,
        settings.agent_lease_seconds,
    )
    if not asyncio.run(store.recover(args.stopped_owner)):
        parser.error("No expired running turn for this owner")


if __name__ == "__main__":
    main()
