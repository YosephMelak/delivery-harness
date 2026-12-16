"""Entrypoint for running the Front Door MCP server on $PORT."""

from __future__ import annotations

import uvicorn

from harness.config import load_config


def main() -> None:
    cfg = load_config()
    uvicorn.run(
        "harness.front_door.app:app",
        host=cfg.host,
        port=cfg.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
