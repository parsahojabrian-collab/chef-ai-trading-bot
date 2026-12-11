"""Write .env without editing it by hand.

    python3 -m chef.configure --port 8082 --webhook-url https://chef.example.com --admin-ids 123456789

Standard library only, so it runs before the virtualenv exists. An existing value is
replaced, a commented one is uncommented, a missing one is appended, and every other line
stays as it is. Without --token the token is asked for with hidden input, so it never
lands in the shell history.
"""

from __future__ import annotations

import argparse
import getpass
import re
import secrets
import sys
from pathlib import Path

ENV_FILE = ".env"
TEMPLATE_FILE = ".env.example"
SECRET_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,256}")
_KEY_PATTERN = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9_]*)\s*=")
_VALUE_PATTERN = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*)$")


def parse_env(text: str) -> dict[str, str]:
    """The values currently set, ignoring comments and empty ones."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = _VALUE_PATTERN.match(line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip('"').strip("'")
    return values


def set_values(text: str, values: dict[str, str]) -> str:
    """Replace or append the given keys, leaving the rest of the file untouched."""
    remaining = dict(values)
    result: list[str] = []
    for line in text.splitlines():
        match = _KEY_PATTERN.match(line)
        key = match.group(1) if match else None
        if key is not None and key in remaining:
            result.append(f"{key}={remaining.pop(key)}")
        else:
            result.append(line)
    if remaining:
        if result and result[-1].strip():
            result.append("")
        result.extend(f"{key}={value}" for key, value in remaining.items())
    return "\n".join(result) + "\n"


def new_secret() -> str:
    return secrets.token_hex(32)


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m chef.configure", description="Update the bot's .env in place.")
    parser.add_argument("--file", default=ENV_FILE, help=f"env file to write (default {ENV_FILE})")
    parser.add_argument("--port", type=int, help="http port for health and webhook")
    parser.add_argument("--webhook-url", help="public https address Telegram calls")
    parser.add_argument("--admin-ids", help="comma separated numeric Telegram ids")
    parser.add_argument("--token", help="bot token; omit it to be asked with hidden input")
    parser.add_argument("--rotate-secret", action="store_true", help="generate a fresh WEBHOOK_SECRET")
    args = parser.parse_args(argv)

    env_path = Path(args.file)
    if env_path.exists():
        text = env_path.read_text(encoding="utf-8")
    elif Path(TEMPLATE_FILE).exists():
        text = Path(TEMPLATE_FILE).read_text(encoding="utf-8")
    else:
        text = ""
    current = parse_env(text)
    values: dict[str, str] = {}

    if args.port is not None:
        if not 1 <= args.port <= 65535:
            return _fail(f"port {args.port} is out of range")
        values["PORT"] = str(args.port)

    if args.webhook_url is not None:
        url = args.webhook_url.strip().rstrip("/")
        if not url.startswith("https://") or " " in url:
            return _fail("webhook url must be an https address without spaces")
        values["WEBHOOK_BASE_URL"] = url

    if args.admin_ids is not None:
        ids = [part.strip() for part in args.admin_ids.split(",") if part.strip()]
        if not ids or not all(part.isdigit() for part in ids):
            return _fail("admin ids must be comma separated numbers")
        values["ADMIN_IDS"] = ",".join(ids)

    token = (args.token or current.get("BOT_TOKEN") or "").strip()
    if not token:
        token = getpass.getpass("BOT_TOKEN (hidden input): ").strip()
    if token:
        if ":" not in token:
            return _fail("that does not look like a Telegram bot token")
        values["BOT_TOKEN"] = token
    elif "BOT_TOKEN" not in current:
        return _fail("no bot token given")

    webhook_url = values.get("WEBHOOK_BASE_URL", current.get("WEBHOOK_BASE_URL", ""))
    secret_generated = False
    if webhook_url and (args.rotate_secret or not SECRET_PATTERN.fullmatch(current.get("WEBHOOK_SECRET", ""))):
        values["WEBHOOK_SECRET"] = new_secret()
        secret_generated = True

    new_text = set_values(text, values)
    env_path.write_text(new_text, encoding="utf-8")
    env_path.chmod(0o600)

    print(f"{env_path}: {', '.join(sorted(values)) or 'nothing to change'}")
    if secret_generated:
        print("WEBHOOK_SECRET: a fresh 64 character value is written to the file")
    print("next: restart the bot, it registers the webhook by itself")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
