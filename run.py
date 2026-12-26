from __future__ import annotations

import os

from aiohttp import web

from backend.server import create_app


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    seed_demo = os.environ.get("SEED_DEMO", "1").strip().lower() not in {"0", "false", "no"}
    print(f"LinguaRead dang chay tai: http://{host}:{port}")
    web.run_app(create_app(seed_data=seed_demo), host=host, port=port)


if __name__ == "__main__":
    main()
