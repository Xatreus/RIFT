"""Generate credentials for a new, isolated single-host deployment."""

import json
import os
import secrets
from pathlib import Path


def create(path: Path) -> None:
    def key() -> str:
        return secrets.token_hex(32)

    values = {
        "RIFT_PORT": "18160",
        "RIFT_WEB_PORT": "18161",
        "POSTGRES_PASSWORD": key(),
        "RIFT_REDIS_PASSWORD": key(),
        "RIFT_METRICS_KEY": key(),
        "RIFT_NAMESPACE_KEYS": json.dumps({"demo": key(), "other": key()}, separators=(",", ":")),
    }
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8"
    ) as f:
        for name, value in values.items():
            f.write(f"{name}='{value}'\n")


if __name__ == "__main__":
    try:
        create(Path(".env.production"))
    except FileExistsError:
        raise SystemExit("Existing .env.production retained") from None
    print(
        "Created .env.production. Store these credentials privately and keep them with your database backup."
    )
