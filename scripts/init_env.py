"""Create .env from .env.example with random passwords. Never overwrites an existing .env."""

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RANDOM = {
    "POSTGRES_PASSWORD": lambda: secrets.token_hex(16),
    "AIRFLOW_ADMIN_PASSWORD": lambda: secrets.token_hex(8),
    "AIRFLOW_JWT_SECRET": lambda: secrets.token_hex(32),
}


def main() -> None:
    env = ROOT / ".env"
    if env.exists():
        sys.exit(".env already exists; not touching it (delete it first to start over).")
    lines = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0]
        lines.append(f"{key}={RANDOM[key]()}" if key in RANDOM and "=" in line else line)
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)  # only you can read it
    print(f"Created {env.name} with random passwords.")
    print(
        "Airflow login: user from AIRFLOW_ADMIN_USER, password from AIRFLOW_ADMIN_PASSWORD in .env"
    )


if __name__ == "__main__":
    main()
