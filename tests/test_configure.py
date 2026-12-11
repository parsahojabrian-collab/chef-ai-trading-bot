from __future__ import annotations

import re

from chef.configure import main, parse_env, set_values
from tests.conftest import TOKEN

EXISTING_SECRET = "0123456789abcdef" * 4

TEMPLATE = """# CHEF settings
# PORT example: 8082
BOT_TOKEN=
ADMIN_IDS=
PORT=8082
WEBHOOK_BASE_URL=
WEBHOOK_PATH=/telegram/webhook
WEBHOOK_SECRET=
RISK_PER_TRADE_DEFAULT=0.5
"""


def test_parse_env_ignores_comments_and_reads_values():
    values = parse_env(TEMPLATE)
    assert values["PORT"] == "8082"
    assert values["BOT_TOKEN"] == ""
    assert "# CHEF settings" not in values


def test_set_values_replaces_commented_and_missing_keys():
    text = "# PORT example: 8082\nPORT=8082\nWEBHOOK_BASE_URL=\n"
    updated = set_values(text, {"PORT": "8083", "ADMIN_IDS": "11,22"})
    assert "PORT=8083" in updated
    assert "# PORT example: 8082" in updated
    assert "ADMIN_IDS=11,22" in updated
    assert updated.count("PORT=") == 1


def test_main_writes_a_private_env_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env.example").write_text(TEMPLATE, encoding="utf-8")

    code = main(
        [
            "--port",
            "8082",
            "--webhook-url",
            "https://chef.example.com/",
            "--admin-ids",
            "11, 22",
            "--token",
            TOKEN,
        ]
    )

    assert code == 0
    text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "PORT=8082" in text
    assert "WEBHOOK_BASE_URL=https://chef.example.com" in text
    assert "ADMIN_IDS=11,22" in text
    assert f"BOT_TOKEN={TOKEN}" in text
    assert re.search(r"^WEBHOOK_SECRET=[0-9a-f]{64}$", text, re.MULTILINE)
    assert (tmp_path / ".env").stat().st_mode & 0o777 == 0o600


def test_main_keeps_an_existing_secret_until_it_is_rotated(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        f"BOT_TOKEN={TOKEN}\nWEBHOOK_BASE_URL=https://chef.example.com\nWEBHOOK_SECRET={EXISTING_SECRET}\n",
        encoding="utf-8",
    )

    assert main(["--file", str(env)]) == 0
    assert f"WEBHOOK_SECRET={EXISTING_SECRET}" in env.read_text(encoding="utf-8")

    assert main(["--file", str(env), "--rotate-secret"]) == 0
    rotated = env.read_text(encoding="utf-8")
    assert f"WEBHOOK_SECRET={EXISTING_SECRET}" not in rotated
    assert re.search(r"^WEBHOOK_SECRET=[0-9a-f]{64}$", rotated, re.MULTILINE)


def test_main_rejects_a_plain_http_webhook(tmp_path):
    env = tmp_path / ".env"
    code = main(["--file", str(env), "--webhook-url", "http://chef.example.com", "--token", TOKEN])
    assert code == 2
    assert not env.exists()


def test_main_rejects_text_admin_ids(tmp_path):
    env = tmp_path / ".env"
    assert main(["--file", str(env), "--admin-ids", "11,ali", "--token", TOKEN]) == 2
    assert not env.exists()


def test_main_shows_the_effective_values_but_hides_secrets(tmp_path, capsys):
    env = tmp_path / ".env"
    main(
        [
            "--file",
            str(env),
            "--port",
            "8082",
            "--webhook-url",
            "https://chef.example.com",
            "--admin-ids",
            "11",
            "--token",
            TOKEN,
        ]
    )
    out = capsys.readouterr().out
    assert "PORT=8082" in out
    assert "WEBHOOK_BASE_URL=https://chef.example.com" in out
    assert TOKEN not in out
    assert "characters, hidden" in out


def test_main_can_switch_back_to_polling(tmp_path):
    env = tmp_path / ".env"
    assert main(["--file", str(env), "--webhook-url", "https://chef.example.com", "--token", TOKEN]) == 0
    assert main(["--file", str(env), "--polling"]) == 0

    text = env.read_text(encoding="utf-8")
    assert "WEBHOOK_BASE_URL=\n" in text
    assert "WEBHOOK_SECRET=\n" in text


def test_main_refuses_polling_and_a_webhook_together(tmp_path):
    env = tmp_path / ".env"
    code = main(["--file", str(env), "--polling", "--webhook-url", "https://chef.example.com", "--token", TOKEN])
    assert code == 2



def test_main_sets_the_telegram_proxy(tmp_path):
    env = tmp_path / ".env"
    assert main(["--file", str(env), "--proxy", "socks5://127.0.0.1:1080", "--token", TOKEN]) == 0
    assert "TELEGRAM_PROXY=socks5://127.0.0.1:1080" in env.read_text(encoding="utf-8")


def test_main_rejects_a_proxy_without_a_scheme(tmp_path):
    env = tmp_path / ".env"
    assert main(["--file", str(env), "--proxy", "127.0.0.1:1080", "--token", TOKEN]) == 2
    assert not env.exists()
