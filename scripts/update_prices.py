import json
import os
from urllib.parse import quote
import requests

CONFIG_PATH = "data/config.json"
PRICES_PATH = "data/prices.json"
STATE_PATH = "data/alert_state.json"

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")


def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def send_telegram(text: str) -> None:
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    requests.post(
        url,
        json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "disable_web_page_preview": True},
        timeout=15,
    )


def fetch_price_for_store(store: dict, game: str) -> float | None:
    # Conector placeholder: devolver float si la tienda/API responde sin bloqueo.
    return None


def main() -> None:
    config = load_json(CONFIG_PATH, {"stores": [], "alerts": []})
    state = load_json(STATE_PATH, {})
    results = []

    for alert in config.get("alerts", []):
        game = str(alert["game"]).strip()
        target = float(alert["target"])

        for store in config.get("stores", []):
            store_id = store["id"]
            search_url = store["search"].replace("{q}", quote(game))
            price = fetch_price_for_store(store, game)

            results.append({
                "store_id": store_id,
                "store_name": store["name"],
                "game": game,
                "price": price,
                "url": search_url,
            })

            key = f"{store_id}:{game.lower()}"
            if price is not None and price <= target:
                last_notified = state.get(key)
                if last_notified is None or price < float(last_notified):
                    send_telegram(
                        f"Oferta: {game} a {price:.2f} € en {store['name']} "
                        f"(objetivo <= {target:.2f} €)\n{search_url}"
                    )
                    state[key] = price
            else:
                state.pop(key, None)

    save_json(PRICES_PATH, results)
    save_json(STATE_PATH, state)


if __name__ == "__main__":
    main()