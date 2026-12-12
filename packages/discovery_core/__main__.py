"""Local development entrypoint for Discovery Core (`python -m packages.discovery_core`)."""

from __future__ import annotations

import uvicorn

from packages.discovery_core.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "packages.discovery_core.app:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
