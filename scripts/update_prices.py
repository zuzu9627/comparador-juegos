import json
import os
from urllib.parse import quote
import requests

CONFIG_PATH = "data/config.json"
PRICES_PATH = "data/prices.json"
STATE_PATH = "data/alert_state.json"

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

ITAD_API_KEY = (os.getenv("ITAD_API_KEY") or "").strip()
KRAKENKEYS_API_KEY = (os.getenv("KRAKENKEYS_API_KEY") or "").strip()
NEXARDA_API_KEY = (os.getenv("NEXARDA_API_KEY") or "").strip()

CHEAPSHARK_BASE = "https://www.cheapshark.com/api/1.0"
ITAD_BASE = "https://api.isthereanydeal.com"
KRAKENKEYS_BASE = "https://krakenkeys.com/api/v1/developer"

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
    except requests.RequestException as exc:
        print(f"[WARN TELEGRAM] {exc}")


def build_bearer_header(raw_key: str) -> str:
    if not raw_key:
        return ""
    if raw_key.lower().startswith("bearer "):
        return raw_key
    return f"Bearer {raw_key}"


def fetch_cheapshark_stores() -> dict[str, str]:
    try:
        r = requests.get(f"{CHEAPSHARK_BASE}/stores", timeout=15)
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
        print(f"[OK CHEAPSHARK] {game}: {len(items)} ofertas")
    except Exception as exc:
        print(f"[ERROR CHEAPSHARK] {game}: {exc}")
    return items


def fetch_itad(game: str) -> list[dict]:
    if not ITAD_API_KEY:
        return []
    items = []
    headers = {"ITAD-API-Key": ITAD_API_KEY}
    try:
        s = requests.get(
            f"{ITAD_BASE}/games/search/v1",
            params={"title": game, "results": 5},
            headers=headers,
            timeout=15,
        )
        s.raise_for_status()
        hits = s.json()
        if not hits:
            print(f"[INFO ITAD] Sin coincidencias para '{game}'")
            return items

        game_uuid = hits[0]["id"]
        title = hits[0].get("title", game)

        p = requests.post(
            f"{ITAD_BASE}/games/prices/v3",
            params={"country": "ES"},
            headers=headers,
            json=[game_uuid],
            timeout=15,
        )
        p.raise_for_status()
        data = p.json()
        if not data:
            return items

        for deal in data[0].get("deals", []):
            price_info = deal.get("price") or {}
            reg_info = deal.get("regular") or {}
            shop = deal.get("shop") or {}
            amount = price_info.get("amount")
            if amount is None:
                continue
            items.append({
                "query": game,
                "game": title,
                "store_id": f"itad-{shop.get('id', 'unknown')}",
                "store_name": shop.get("name", "ITAD Store"),
                "price": float(amount),
                "currency": price_info.get("currency", "EUR"),
                "retail_price": float(reg_info.get("amount") or amount),
                "savings": int(deal.get("cut") or 0),
                "source": "itad",
                "url": deal.get("url", ""),
            })
        print(f"[OK ITAD] {game}: {len(items)} ofertas")
    except Exception as exc:
        print(f"[ERROR ITAD] {game}: {exc}")
    return items


def fetch_krakenkeys(game: str) -> list[dict]:
    if not KRAKENKEYS_API_KEY:
        return []
    items = []
    headers = {"Authorization": build_bearer_header(KRAKENKEYS_API_KEY)}
    try:
        r = requests.get(
            f"{KRAKENKEYS_BASE}/games/search",
            params={"query": game},
            headers=headers,
            timeout=15,
        )
        r.raise_for_status()
        payload = r.json()
        games = payload.get("results") or payload.get("data") or (payload if isinstance(payload, list) else [])
        if not games:
            print(f"[INFO KRAKENKEYS] Sin coincidencias para '{game}'")
            return items

        top = games[0]
        igdb_id = top.get("igdb_id") or top.get("id")
        title = top.get("title") or top.get("name") or game
        if not igdb_id:
            return items

        detail_resp = requests.get(
            f"{KRAKENKEYS_BASE}/games/{igdb_id}",
            params={"currency": "EUR", "keyshops": "true"},
            headers=headers,
            timeout=15,
        )
        detail_resp.raise_for_status()
        detail = detail_resp.json()

        offers = detail.get("deals") or detail.get("offers") or detail.get("prices") or []
        for offer in offers:
            price = offer.get("price")
            if price is None:
                continue
            link = offer.get("direct_link") or offer.get("url") or ""
            store_name = offer.get("store_name") or offer.get("store") or "KrakenKeys"
            items.append({
                "query": game,
                "game": title,
                "store_id": f"kk-{str(store_name).lower().replace(' ', '-')}",
                "store_name": store_name,
                "price": float(price),
                "currency": offer.get("currency", "EUR"),
                "retail_price": float(offer.get("retail_price") or price),
                "savings": int(offer.get("discount") or offer.get("savings") or 0),
                "source": "krakenkeys",
                "url": link,
            })
        print(f"[OK KRAKENKEYS] {game}: {len(items)} ofertas")
    except Exception as exc:
        print(f"[ERROR KRAKENKEYS] {game}: {exc}")
    return items


def fetch_nexarda(game: str) -> list[dict]:
    # Endpoint oficial pendiente de confirmar en el repositorio NEXARDA/NEXARDA.
    if NEXARDA_API_KEY:
        print(f"[INFO NEXARDA] Omitido para '{game}': falta confirmar ruta oficial del API.")
    return []


def main() -> None:
    print(
        "Secrets cargados -> "
        f"ITAD={bool(ITAD_API_KEY)} (len={len(ITAD_API_KEY)}), "
        f"KRAKENKEYS={bool(KRAKENKEYS_API_KEY)} (len={len(KRAKENKEYS_API_KEY)}), "
        f"NEXARDA={bool(NEXARDA_API_KEY)} (len={len(NEXARDA_API_KEY)})"
    )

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
