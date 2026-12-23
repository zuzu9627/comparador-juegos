import json
import os
from urllib.parse import quote
import requests

CONFIG_PATH = "data/config.json"
PRICES_PATH = "data/prices.json"
STATE_PATH = "data/alert_state.json"

TELEGRAM_TOKEN = (os.getenv("TELEGRAM_TOKEN") or "").strip()
TELEGRAM_CHAT_ID = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()

CHEAPSHARK_BASE = "https://www.cheapshark.com/api/1.0"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; GamePriceTracker/1.0)"}

KEY_STORES = [
    {"id": "g2a", "name": "G2A", "search": "https://www.g2a.com/es/search?query={q}"},
    {"id": "kinguin", "name": "Kinguin", "search": "https://www.kinguin.net/es/listing?phrase={q}"},
    {"id": "instant-gaming", "name": "Instant Gaming", "search": "https://www.instant-gaming.com/es/busquedas/?query={q}"},
    {"id": "gamivo", "name": "Gamivo", "search": "https://www.gamivo.com/es/search/{q}"},
    {"id": "loaded", "name": "Loaded", "search": "https://www.loaded.com/es_es/?q={q}"},
    {"id": "hrkgame", "name": "HRK Game", "search": "https://www.hrkgame.com/es/games/products/?search={q}"},
    {"id": "krakenkeys", "name": "KrakenKeys", "search": "https://krakenkeys.com/"},
    {"id": "itad", "name": "IsThereAnyDeal", "search": "https://isthereanydeal.com/search/?q={q}"},
    {"id": "nexarda", "name": "NEXARDA", "search": "https://www.nexarda.com/search?q={q}"},
]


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
    try:
        requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
    except requests.RequestException as exc:
        print(f"[WARN TELEGRAM] {exc}")


def fetch_cheapshark_stores() -> dict[str, str]:
    try:
        r = requests.get(f"{CHEAPSHARK_BASE}/stores", headers=HEADERS, timeout=15)
        r.raise_for_status()
        return {
            str(s["storeID"]): s.get("storeName", f"Store #{s['storeID']}")
            for s in r.json()
            if s.get("isActive") == 1
        }
    except Exception as exc:
        print(f"[WARN CHEAPSHARK STORES] {exc}")
        return {}


def fetch_cheapshark(game: str, stores_map: dict[str, str]) -> list[dict]:
    items = []
    try:
        r = requests.get(
            f"{CHEAPSHARK_BASE}/games",
            params={"title": game, "limit": 1},
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        matches = r.json()
        if not matches:
            print(f"[INFO CHEAPSHARK] Sin coincidencias para '{game}'")
            return items

        best = matches[0]
        d = requests.get(
            f"{CHEAPSHARK_BASE}/games",
            params={"id": best["gameID"]},
            headers=HEADERS,
            timeout=15,
        )
        d.raise_for_status()
        detail = d.json()
        title = detail.get("info", {}).get("title") or best.get("external") or game

        for deal in detail.get("deals") or []:
            sid = str(deal.get("storeID"))
            if stores_map and sid not in stores_map:
                continue
            items.append({
                "query": game,
                "game": title,
                "store_id": f"cs-{sid}",
                "store_name": stores_map.get(sid, f"Tienda #{sid}"),
                "price": float(deal["price"]),
                "currency": "USD",
                "retail_price": float(deal.get("retailPrice") or deal["price"]),
                "savings": round(float(deal.get("savings") or 0)),
                "source": "cheapshark",
                "url": f"https://www.cheapshark.com/redirect?dealID={deal['dealID']}",
            })
        print(f"[OK CHEAPSHARK] {game}: {len(items)} ofertas")
    except Exception as exc:
        print(f"[ERROR CHEAPSHARK] {game}: {exc}")
    return items


def main() -> None:
    config = load_json(CONFIG_PATH, {"alerts": []})
    alerts = config.get("alerts", [])
    print(f"[INFO] Alertas leídas de {CONFIG_PATH}: {len(alerts)}")

    state = load_json(STATE_PATH, {})
    cs_stores = fetch_cheapshark_stores()
    all_results = []

    for alert in alerts:
        game_query = str(alert["game"]).strip()
        target = float(alert["target"])
        q_enc = quote(game_query)

        game_offers = fetch_cheapshark(game_query, cs_stores)
        all_results.extend(game_offers)

        for offer in game_offers:
            price = offer["price"]
            key = f"{offer['store_id']}:{game_query.lower()}"
            if price <= target:
                last_notified = state.get(key)
                if last_notified is None or price < float(last_notified):
                    extra_links = "\n".join(
                        f"- {s['name']}: {s['search'].format(q=q_enc)}" for s in KEY_STORES
                    )
                    send_telegram(
                        f"[CHEAPSHARK] {offer['game']} a ${price:.2f} USD "
                        f"en {offer['store_name']} (objetivo <= ${target:.2f})\n{offer['url']}\n\n"
                        f"Comparar también en:\n{extra_links}"
                    )
                    state[key] = price
            else:
                state.pop(key, None)

        for store in KEY_STORES:
            all_results.append({
                "query": game_query,
                "game": game_query,
                "store_id": store["id"],
                "store_name": store["name"],
                "price": None,
                "currency": "",
                "retail_price": None,
                "savings": 0,
                "source": "direct_link",
                "url": store["search"].format(q=q_enc),
            })

    all_results.sort(key=lambda r: (r["price"] is None, r["price"] if r["price"] is not None else 0))
    save_json(PRICES_PATH, all_results)
    save_json(STATE_PATH, state)
    print(f"[DONE] Guardadas {len(all_results)} filas en {PRICES_PATH}")


if __name__ == "__main__":
    main()
