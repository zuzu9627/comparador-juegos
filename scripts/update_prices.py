import json
import os
from urllib.parse import quote
import requests

CONFIG_PATH = "data/config.json"
PRICES_PATH = "data/prices.json"
STATE_PATH = "data/alert_state.json"

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

ITAD_API_KEY = os.getenv("ITAD_API_KEY")
KRAKENKEYS_API_KEY = os.getenv("KRAKENKEYS_API_KEY")
NEXARDA_API_KEY = os.getenv("NEXARDA_API_KEY")

CHEAPSHARK_BASE = "https://www.cheapshark.com/api/1.0"
ITAD_BASE = "https://api.isthereanydeal.com"
KRAKENKEYS_BASE = "https://api.krakenkeys.com/v1"
NEXARDA_BASE = "https://www.nexarda.com/api/v3"

KEY_STORES = [
    {"id": "g2a", "name": "G2A", "search": "https://www.g2a.com/es/search?query={q}"},
    {"id": "kinguin", "name": "Kinguin", "search": "https://www.kinguin.net/es/listing?phrase={q}"},
    {"id": "instant-gaming", "name": "Instant Gaming", "search": "https://www.instant-gaming.com/es/busquedas/?query={q}"},
    {"id": "gamivo", "name": "Gamivo", "search": "https://www.gamivo.com/es/search/{q}"},
    {"id": "loaded", "name": "Loaded", "search": "https://www.loaded.com/es_es/?q={q}"},
    {"id": "hrkgame", "name": "HRK Game", "search": "https://www.hrkgame.com/es/games/products/?search={q}"},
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
    except requests.RequestException:
        pass


def fetch_cheapshark_stores() -> dict[str, str]:
    try:
        r = requests.get(f"{CHEAPSHARK_BASE}/stores", timeout=15)
        r.raise_for_status()
        return {str(s["storeID"]): s.get("storeName", f"Store #{s['storeID']}") for s in r.json() if s.get("isActive") == 1}
    except requests.RequestException:
        return {}


def fetch_cheapshark(game: str, stores_map: dict[str, str]) -> list[dict]:
    items = []
    try:
        r = requests.get(f"{CHEAPSHARK_BASE}/games", params={"title": game, "limit": 1}, timeout=15)
        r.raise_for_status()
        matches = r.json()
        if not matches:
            return items
        best = matches[0]
        d = requests.get(f"{CHEAPSHARK_BASE}/games", params={"id": best["gameID"]}, timeout=15)
        d.raise_for_status()
        detail = d.json()
        title = detail.get("info", {}).get("title") or best.get("external") or game
        for deal in detail.get("deals") or []:
            sid = str(deal.get("storeID"))
            if sid not in stores_map:
                continue
            items.append({
                "query": game,
                "game": title,
                "store_id": f"cs-{sid}",
                "store_name": stores_map[sid],
                "price": float(deal["price"]),
                "currency": "USD",
                "retail_price": float(deal.get("retailPrice") or deal["price"]),
                "savings": round(float(deal.get("savings") or 0)),
                "source": "cheapshark",
                "url": f"https://www.cheapshark.com/redirect?dealID={deal['dealID']}",
            })
    except requests.RequestException:
        pass
    return items


def fetch_itad(game: str) -> list[dict]:
    if not ITAD_API_KEY:
        return []
    items = []
    try:
        s = requests.get(
            f"{ITAD_BASE}/games/search/v1",
            params={"key": ITAD_API_KEY, "title": game, "results": 1},
            timeout=15,
        )
        s.raise_for_status()
        hits = s.json()
        if not hits:
            return items
        game_id = hits[0]["id"]
        title = hits[0].get("title", game)

        p = requests.post(
            f"{ITAD_BASE}/games/prices/v3",
            params={"key": ITAD_API_KEY, "country": "ES"},
            json=[game_id],
            timeout=15,
        )
        p.raise_for_status()
        data = p.json()
        if not data:
            return items
        for deal in data[0].get("deals", []):
            price_info = deal.get("price", {})
            reg_info = deal.get("regular", {})
            shop = deal.get("shop", {})
            items.append({
                "query": game,
                "game": title,
                "store_id": f"itad-{shop.get('id', 'unknown')}",
                "store_name": shop.get("name", "ITAD Store"),
                "price": float(price_info.get("amount", 0)),
                "currency": price_info.get("currency", "EUR"),
                "retail_price": float(reg_info.get("amount", price_info.get("amount", 0))),
                "savings": int(deal.get("cut", 0)),
                "source": "itad",
                "url": deal.get("url", ""),
            })
    except requests.RequestException:
        pass
    return items


def fetch_krakenkeys(game: str) -> list[dict]:
    if not KRAKENKEYS_API_KEY:
        return []
    items = []
    try:
        r = requests.get(
            f"{KRAKENKEYS_BASE}/games/search",
            params={"q": game},
            headers={"Authorization": f"Bearer {KRAKENKEYS_API_KEY}"},
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()
        games = data.get("results") or data.get("data") or []
        if not games:
            return items
        top = games[0]
        title = top.get("title") or top.get("name") or game
        for offer in top.get("offers", []):
            price = offer.get("price")
            if price is None:
                continue
            items.append({
                "query": game,
                "game": title,
                "store_id": f"kk-{offer.get('store', 'store').lower()}",
                "store_name": offer.get("store", "KrakenKeys Store"),
                "price": float(price),
                "currency": offer.get("currency", "EUR"),
                "retail_price": float(offer.get("retail_price") or price),
                "savings": int(offer.get("discount", 0)),
                "source": "krakenkeys",
                "url": offer.get("url", ""),
            })
    except requests.RequestException:
        pass
    return items


def fetch_nexarda(game: str) -> list[dict]:
    if not NEXARDA_API_KEY:
        return []
    items = []
    try:
        r = requests.get(
            f"{NEXARDA_BASE}/search",
            params={"q": game, "type": "games", "currency": "EUR", "key": NEXARDA_API_KEY},
            timeout=15,
        )
        r.raise_for_status()
        results = r.json().get("results", {}).get("items", [])
        if not results:
            return items
        top = results[0]
        title = top.get("title", game)
        for offer in top.get("offers", []):
            price = offer.get("price")
            if price is None:
                continue
            items.append({
                "query": game,
                "game": title,
                "store_id": f"nx-{offer.get('store_slug', 'store')}",
                "store_name": offer.get("store_name", "NEXARDA Store"),
                "price": float(price),
                "currency": "EUR",
                "retail_price": float(offer.get("retail_price") or price),
                "savings": int(offer.get("discount", 0)),
                "source": "nexarda",
                "url": offer.get("url", ""),
            })
    except requests.RequestException:
        pass
    return items


def main() -> None:
    config = load_json(CONFIG_PATH, {"alerts": []})
    alerts = config.get("alerts", [])
    state = load_json(STATE_PATH, {})
    cs_stores = fetch_cheapshark_stores()
    all_results = []

    for alert in alerts:
        game_query = str(alert["game"]).strip()
        target = float(alert["target"])
        q_enc = quote(game_query)

        game_offers = []
        game_offers.extend(fetch_cheapshark(game_query, cs_stores))
        game_offers.extend(fetch_itad(game_query))
        game_offers.extend(fetch_krakenkeys(game_query))
        game_offers.extend(fetch_nexarda(game_query))

        all_results.extend(game_offers)

        for offer in game_offers:
            price = offer["price"]
            key = f"{offer['source']}:{offer['store_id']}:{game_query.lower()}"
            if price <= target:
                last_notified = state.get(key)
                if last_notified is None or price < float(last_notified):
                    extra_links = "\n".join(
                        f"- {s['name']}: {s['search'].format(q=q_enc)}" for s in KEY_STORES
                    )
                    send_telegram(
                        f"[{offer['source'].upper()}] {offer['game']} a {price:.2f} {offer['currency']} "
                        f"en {offer['store_name']} (objetivo <= {target:.2f})\n{offer['url']}\n\n"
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


if __name__ == "__main__":
    main()
