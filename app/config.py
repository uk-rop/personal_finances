import json
import os
from pydantic_settings import BaseSettings

DEFAULT_SPREADSHEETS = [
    {
        "year": "2026",
        "label": "Витрати 2026",
        "id": "1Birvf0w942Y7tSrDL6oqDQ_ggQZeYPNpHrGDOZu3N44",
    },
    {
        "year": "2025",
        "label": "Витрати 2025",
        "id": "1138hI5DoJAr9c24yEw-1LEOXU6IWvHa3oDUZRb_tCSQ",
    },
    {
        "year": "2024",
        "label": "Витрати 2024",
        "id": "11rkJSywVBNjX8WdM5LRQLEgEkKb8P-2s8pnFYUOeolA",
    },
    {
        "year": "2022–2023",
        "label": "Витрати і залишки",
        "id": "1Ktp07-Lrep1PeDNCO00KApAPb-OXhN6dCMI2TsSZtjA",
    },
]

CUSTOM_SPREADSHEETS_PATH = "/app/credentials/spreadsheets.json"


def load_spreadsheets() -> list[dict[str, str]]:
    items = list(DEFAULT_SPREADSHEETS)
    if os.path.exists(CUSTOM_SPREADSHEETS_PATH):
        try:
            with open(CUSTOM_SPREADSHEETS_PATH, "r", encoding="utf-8") as f:
                custom = json.load(f)
            existing_ids = {s["id"] for s in items}
            for entry in custom:
                if entry.get("id") and entry["id"] not in existing_ids:
                    items.insert(0, entry)
                    existing_ids.add(entry["id"])
        except Exception:  # noqa: BLE001
            pass
    return items


def save_custom_spreadsheet(entry: dict[str, str]) -> list[dict[str, str]]:
    custom: list[dict[str, str]] = []
    if os.path.exists(CUSTOM_SPREADSHEETS_PATH):
        try:
            with open(CUSTOM_SPREADSHEETS_PATH, "r", encoding="utf-8") as f:
                custom = json.load(f)
        except Exception:  # noqa: BLE001
            custom = []
    custom = [c for c in custom if c.get("id") != entry["id"]]
    custom.append(entry)
    os.makedirs(os.path.dirname(CUSTOM_SPREADSHEETS_PATH), exist_ok=True)
    with open(CUSTOM_SPREADSHEETS_PATH, "w", encoding="utf-8") as f:
        json.dump(custom, f, ensure_ascii=False, indent=2)
    return load_spreadsheets()


SPREADSHEETS = load_spreadsheets()


class Settings(BaseSettings):
    spreadsheet_id: str = "1Birvf0w942Y7tSrDL6oqDQ_ggQZeYPNpHrGDOZu3N44"
    google_credentials_path: str = "/app/credentials/service_account.json"
    cache_ttl_seconds: int = 15
    app_username: str = ""
    app_password: str = ""
    totp_secret: str = ""
    session_secret: str = ""

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
