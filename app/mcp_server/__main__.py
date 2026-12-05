"""Run the server: `python -m app.mcp_server` (stdio transport).

With stdio the client talks to this process through stdin/stdout, so stdout belongs to the protocol:
anything printed there breaks the connection. All logging goes to stderr.
"""

import logging
import sys

from app.mcp_server.api import ReadOnlyApi
from app.mcp_server.server import build_server


def main() -> None:
    logging.basicConfig(
        stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    build_server(ReadOnlyApi()).run("stdio")


if __name__ == "__main__":
    main()
