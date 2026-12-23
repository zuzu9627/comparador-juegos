import json
import os
from urllib.parse import quote
import requests

CONFIG_PATH = "data/config.json"
PRICES_PATH = "data/prices.json"
STATE_PATH = "data/alert_state.json"

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# IDs de tiendas en CheapShark que coinciden con tu colección
CHEAPSHARK_STORE_MAP = {
    "greenmangaming": "3",  # Green Man Gaming
    "fanatical": "15",      # Fanatical
}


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


def fetch_cheapshark_prices(game: str) -> dict[str, dict]:
    """Devuelve {store_id_local: {'price': float, 'url': str}} desde CheapShark."""
    found = {}
    resp = requests.get(
        "https://www.cheapshark.com/api/1.0/games",
        params={"title": game, "limit": 1},
        timeout=15,
    )
    if not resp.ok or not resp.json():
        return found

    game_id = resp.json()[0]["gameID"]
    detail = requests.get(
        "https://www.cheapshark.com/api/1.0/games",
        params={"id": game_id},
        timeout=15,
    )
    if not detail.ok:
        return found

    deals = detail.json().get("deals", [])
    reverse_map = {v: k for k, v in CHEAPSHARK_STORE_MAP.items()}

    for deal in deals:
        cs_store = str(deal.get("storeID"))
        if cs_store in reverse_map:
            local_id = reverse_map[cs_store]
            found[local_id] = {
                "price": float(deal["price"]),
                "url": f"https://www.cheapshark.com/redirect?dealID={deal['dealID']}",
            }
    return found


def main() -> None:
    config = load_json(CONFIG_PATH, {"stores": [], "alerts": []})
    state = load_json(STATE_PATH, {})
    results = []

    for alert in config.get("alerts", []):
        game = str(alert["game"]).strip()
        target = float(alert["target"])
        cs_prices = fetch_cheapshark_prices(game)

        for store in config.get("stores", []):
            store_id = store["id"]
            search_url = store["search"].replace("{q}", quote(game))
            deal = cs_prices.get(store_id)
            price = deal["price"] if deal else None
            url = deal["url"] if deal else search_url

            results.append({
                "store_id": store_id,
                "store_name": store["name"],
                "game": game,
                "price": price,
                "url": url,
            })

            key = f"{store_id}:{game.lower()}"
            if price is not None and price <= target:
                last_notified = state.get(key)
                if last_notified is None or price < float(last_notified):
                    send_telegram(
                        f"Oferta: {game} a {price:.2f} € en {store['name']} "
                        f"(objetivo <= {target:.2f} €)\n{url}"
                    )
                    state[key] = price
            else:
                state.pop(key, None)

    save_json(PRICES_PATH, results)
    save_json(STATE_PATH, state)


if __name__ == "__main__":
    main()
