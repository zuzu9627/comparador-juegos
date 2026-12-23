import json
import os
from urllib.parse import quote
import requests

API_BASE = "https://www.cheapshark.com/api/1.0"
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


def fetch_stores_map() -> dict[str, dict]:
    """Obtiene todas las tiendas activas de CheapShark indexadas por storeID."""
    resp = requests.get(f"{API_BASE}/stores", timeout=15)
    resp.raise_for_status()
    stores_map = {}
    for s in resp.json():
        if s.get("isActive") == 1:
            stores_map[str(s["storeID"])] = {
                "name": s.get("storeName", f"Tienda #{s['storeID']}"),
                "icon": f"https://www.cheapshark.com{s['images']['icon']}"
                if s.get("images", {}).get("icon")
                else "",
            }
    return stores_map


def fetch_deals_for_game(game: str) -> tuple[str, list[dict]]:
    """Devuelve (titulo_encontrado, lista_de_ofertas) desde CheapShark."""
    resp = requests.get(
        f"{API_BASE}/games",
        params={"title": game, "limit": 1},
        timeout=15,
    )
    resp.raise_for_status()
    matches = resp.json()
    if not matches:
        return game, []

    best = matches[0]
    game_id = best["gameID"]
    detail_resp = requests.get(f"{API_BASE}/games", params={"id": game_id}, timeout=15)
    detail_resp.raise_for_status()
    detail = detail_resp.json()

    title = detail.get("info", {}).get("title") or best.get("external") or game
    deals = detail.get("deals") or []
    return title, deals


def main() -> None:
    config = load_json(CONFIG_PATH, {"alerts": []})
    alerts = config.get("alerts", [])
    state = load_json(STATE_PATH, {})
    stores_map = fetch_stores_map()
    results = []

    for alert in alerts:
        game_query = str(alert["game"]).strip()
        target = float(alert["target"])

        matched_title, deals = fetch_deals_for_game(game_query)

        # Nos quedamos con la mejor oferta por tienda activa
        best_by_store: dict[str, dict] = {}
        for deal in deals:
            store_id = str(deal.get("storeID"))
            if store_id not in stores_map:
                continue
            price = float(deal["price"])
            if store_id not in best_by_store or price < best_by_store[store_id]["price"]:
                best_by_store[store_id] = {
                    "price": price,
                    "retail_price": float(deal.get("retailPrice") or price),
                    "savings": round(float(deal.get("savings") or 0)),
                    "url": f"https://www.cheapshark.com/redirect?dealID={deal['dealID']}",
                }

        for store_id, info in best_by_store.items():
            store_name = stores_map[store_id]["name"]
            price = info["price"]
            url = info["url"]

            results.append({
                "query": game_query,
                "game": matched_title,
                "store_id": store_id,
                "store_name": store_name,
                "price": price,
                "retail_price": info["retail_price"],
                "savings": info["savings"],
                "url": url,
            })

            key = f"{store_id}:{game_query.lower()}"
            if price <= target:
                last_notified = state.get(key)
                if last_notified is None or price < float(last_notified):
                    send_telegram(
                        f"Oferta: {matched_title} a ${price:.2f} USD en {store_name} "
                        f"(objetivo <= ${target:.2f} USD)\n{url}"
                    )
                    state[key] = price
            else:
                state.pop(key, None)

        # Si el juego no tuvo ofertas en ninguna tienda, dejamos un enlace de respaldo
        if not best_by_store:
            results.append({
                "query": game_query,
                "game": matched_title,
                "store_id": None,
                "store_name": None,
                "price": None,
                "retail_price": None,
                "savings": 0,
                "url": f"https://www.cheapshark.com/games?title={quote(game_query)}",
            })

    results.sort(key=lambda r: (r["price"] is None, r["price"] if r["price"] is not None else 0))
    save_json(PRICES_PATH, results)
    save_json(STATE_PATH, state)


if __name__ == "__main__":
    main()
