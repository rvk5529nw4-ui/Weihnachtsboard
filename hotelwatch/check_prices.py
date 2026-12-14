#!/usr/bin/env python3
"""Hotelpreis-Wächter: 5-Sterne-Hotels in Dresden.

Sucht über die SerpApi (Google Hotels) nach Angeboten und meldet sich,
sobald ein 5-Sterne-Hotel unter den Schwellwert pro Nacht fällt.

Konfiguration über Umgebungsvariablen (Defaults = gewünschte Reise):
  SERPAPI_KEY            (Pflicht) API-Schlüssel von serpapi.com
  HOTEL_QUERY            Suchbegriff, Default "Hotels in Dresden"
  CHECK_IN / CHECK_OUT   Default 2027-01-07 / 2027-01-10
  ADULTS                 Default 2
  CHILDREN_AGES          Komma-Liste, Default "1" (Google kennt kein Alter 0;
                         1 ist das kleinste wählbare Alter = Kleinkind)
  MAX_PRICE_PER_NIGHT    Default 130 (EUR, ganzes Zimmer, alle Personen)
  REQUIRE_BREAKFAST      "true" (Default): nur Hotels, bei denen Google
                         kostenloses Frühstück ausweist
  MAX_PAGES              Default 2 (jede Seite = 1 SerpApi-Suche)
  NTFY_TOPIC             optional: Push-Nachricht über ntfy.sh
  GITHUB_TOKEN, GITHUB_REPOSITORY  optional: GitHub-Issue als Benachrichtigung
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

SERPAPI_URL = "https://serpapi.com/search.json"
ISSUE_TITLE = "Hotelpreis-Alarm: 5-Sterne-Hotel in Dresden unter Zielpreis"


def env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "").strip()
    return value or default


def http_json(url: str, data: dict | None = None, headers: dict | None = None,
              method: str | None = None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def search_hotels(cfg: dict) -> list[dict]:
    params = {
        "engine": "google_hotels",
        "q": cfg["query"],
        "check_in_date": cfg["check_in"],
        "check_out_date": cfg["check_out"],
        "adults": cfg["adults"],
        "currency": "EUR",
        "gl": "de",
        "hl": "en",  # englische Ausstattungs-Bezeichnungen -> zuverlässig auswertbar
        "hotel_class": "5",
        "free_cancellation": "true",
        "sort_by": "3",  # niedrigster Preis zuerst
        "api_key": cfg["api_key"],
    }
    if cfg["children_ages"]:
        params["children"] = len(cfg["children_ages"])
        params["children_ages"] = ",".join(str(a) for a in cfg["children_ages"])

    properties: list[dict] = []
    for _ in range(cfg["max_pages"]):
        result = http_json(SERPAPI_URL + "?" + urllib.parse.urlencode(params))
        if result.get("error"):
            # "Google hasn't returned any results" ist kein echter Fehler
            if "hasn't returned any results" in result["error"]:
                break
            raise RuntimeError(f"SerpApi-Fehler: {result['error']}")
        properties.extend(result.get("properties", []))
        token = (result.get("serpapi_pagination") or {}).get("next_page_token")
        if not token:
            break
        params["next_page_token"] = token
    return properties


def has_free_breakfast(prop: dict) -> bool:
    amenities = [a.lower() for a in prop.get("amenities", []) if isinstance(a, str)]
    return any("breakfast" in a and ("free" in a or "included" in a) for a in amenities)


def is_five_star(prop: dict) -> bool:
    stars = prop.get("extracted_hotel_class")
    if stars is not None:
        return int(stars) == 5
    return str(prop.get("hotel_class", "")).startswith("5")


def find_matches(properties: list[dict], cfg: dict) -> list[dict]:
    nights = (dt.date.fromisoformat(cfg["check_out"]) - dt.date.fromisoformat(cfg["check_in"])).days
    seen: set[str] = set()
    matches = []
    for prop in properties:
        if prop.get("type", "hotel") != "hotel" or not is_five_star(prop):
            continue
        key = prop.get("property_token") or prop.get("name", "")
        if key in seen:
            continue
        seen.add(key)

        price = (prop.get("rate_per_night") or {}).get("extracted_lowest")
        if price is None:
            total = (prop.get("total_rate") or {}).get("extracted_lowest")
            price = total / nights if total is not None else None
        if price is None or float(price) >= cfg["max_price"]:
            continue

        breakfast = has_free_breakfast(prop)
        if cfg["require_breakfast"] and not breakfast:
            continue
        matches.append({
            "name": prop.get("name", "?"),
            "price": float(price),
            "total": float(price) * nights,
            "breakfast": breakfast,
            "link": prop.get("link") or "",
        })
    return sorted(matches, key=lambda m: m["price"])


def build_message(matches: list[dict], cfg: dict) -> str:
    kids = ", ".join(f"{a} J." for a in cfg["children_ages"]) or "keine"
    lines = [
        f"Zeitraum {cfg['check_in']} bis {cfg['check_out']}, {cfg['adults']} Erwachsene, Kinder: {kids}",
        f"Filter: 5 Sterne, kostenlose Stornierung, Preis < {cfg['max_price']:.0f} € pro Nacht",
        "",
    ]
    for m in matches:
        bf = "Frühstück inklusive (laut Google)" if m["breakfast"] else "Frühstück unklar"
        lines.append(f"- {m['name']}: {m['price']:.0f} € / Nacht (ca. {m['total']:.0f} € gesamt), {bf}")
        if m["link"]:
            lines.append(f"  {m['link']}")
    lines += [
        "",
        "Bitte vor dem Buchen auf der Seite prüfen, dass genau dieser Tarif Frühstück "
        "und kostenlose Stornierung enthält und das Baby mit angegeben ist.",
    ]
    return "\n".join(lines)


def notify_ntfy(topic: str, title: str, message: str) -> None:
    req = urllib.request.Request(
        f"https://ntfy.sh/{urllib.parse.quote(topic)}",
        data=message.encode(),
        headers={"Title": title.encode("utf-8").decode("latin-1", "ignore"), "Priority": "high", "Tags": "hotel"},
        method="POST",
    )
    urllib.request.urlopen(req, timeout=30).read()


def notify_github(token: str, repo: str, message: str, matches: list[dict]) -> None:
    api = f"https://api.github.com/repos/{repo}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
    }
    issues = http_json(f"{api}/issues?state=open&per_page=100", headers=headers) or []
    existing = next((i for i in issues if i.get("title") == ISSUE_TITLE), None)
    if existing is None:
        http_json(f"{api}/issues", {"title": ISSUE_TITLE, "body": message}, headers)
        return
    # Nur kommentieren, wenn sich das günstigste Angebot geändert hat (kein Spam).
    marker = f"<!-- best:{matches[0]['name']}:{matches[0]['price']:.0f} -->"
    comments = http_json(f"{existing['comments_url']}?per_page=100", headers=headers) or []
    last_body = comments[-1]["body"] if comments else existing.get("body", "")
    if marker not in (last_body or ""):
        http_json(existing["comments_url"], {"body": f"{message}\n\n{marker}"}, headers)


def main() -> int:
    cfg = {
        "api_key": env("SERPAPI_KEY"),
        "query": env("HOTEL_QUERY", "Hotels in Dresden"),
        "check_in": env("CHECK_IN", "2027-01-07"),
        "check_out": env("CHECK_OUT", "2027-01-10"),
        "adults": int(env("ADULTS", "2")),
        "children_ages": [int(a) for a in env("CHILDREN_AGES", "1").split(",") if a.strip()],
        "max_price": float(env("MAX_PRICE_PER_NIGHT", "130")),
        "require_breakfast": env("REQUIRE_BREAKFAST", "true").lower() == "true",
        "max_pages": int(env("MAX_PAGES", "2")),
    }
    if dt.date.today() >= dt.date.fromisoformat(cfg["check_in"]):
        print("Anreisetag erreicht – keine Suche mehr nötig.")
        return 0
    if not cfg["api_key"]:
        print("SERPAPI_KEY fehlt.", file=sys.stderr)
        return 1

    properties = search_hotels(cfg)
    matches = find_matches(properties, cfg)
    five_star = [p for p in properties if is_five_star(p)]
    print(f"{len(properties)} Unterkünfte gefunden, davon {len(five_star)} mit 5 Sternen.")
    for p in sorted(five_star, key=lambda p: (p.get("rate_per_night") or {}).get("extracted_lowest") or 1e9):
        rate = (p.get("rate_per_night") or {}).get("lowest", "–")
        bf = "Frühstück inkl." if has_free_breakfast(p) else "Frühstück ?"
        print(f"  {p.get('name')}: {rate} / Nacht, {bf}")

    if not matches:
        print("Kein Angebot unter dem Zielpreis.")
        return 0

    message = build_message(matches, cfg)
    print("\nTREFFER!\n" + message)
    if env("NTFY_TOPIC"):
        notify_ntfy(env("NTFY_TOPIC"), "Hotelpreis-Alarm Dresden", message)
    if env("GITHUB_TOKEN") and env("GITHUB_REPOSITORY"):
        notify_github(env("GITHUB_TOKEN"), env("GITHUB_REPOSITORY"), message, matches)
    return 0


if __name__ == "__main__":
    sys.exit(main())
