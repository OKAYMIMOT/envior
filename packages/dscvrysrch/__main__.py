"""Local development entrypoint for DscvrySrch (`python -m packages.dscvrysrch`)."""

from __future__ import annotations

import uvicorn

from packages.dscvrysrch.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "packages.dscvrysrch.app:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
