# Weihnachtsboard
Planung der Weihnachtsfeiertage 2026

## Hotelpreis-Wächter Dresden (07.–10.01.2027)

Ein GitHub-Actions-Workflow (`.github/workflows/hotelpreise.yml`) prüft 3× täglich
über die SerpApi (Google Hotels) die Preise von 5-Sterne-Hotels in Dresden für
2 Erwachsene und ein Kleinkind, nur mit kostenloser Stornierung. Er meldet sich, sobald ein
Hotel mit Frühstück unter **130 € pro Nacht** liegt.

**Einrichtung (einmalig):**
1. Kostenlosen Schlüssel auf serpapi.com holen (250 Suchen/Monat reichen).
2. Im Repo unter *Settings → Secrets and variables → Actions* das Secret `SERPAPI_KEY` anlegen.
3. Optional: Secret `NTFY_TOPIC` (geheimer Name, z. B. `dresden-hotel-x7k2q`) anlegen und
   in der ntfy-App abonnieren. Dann kommt eine Push-Nachricht aufs Handy.
4. Unter *Actions → Hotelpreise Dresden prüfen → Run workflow* einmal testweise starten.

Bei einem Treffer wird zusätzlich ein GitHub-Issue angelegt, über das GitHub eine E-Mail schickt.
Wenn sich das günstigste Angebot ändert, kommt ein neuer Kommentar dazu.
Optionale Repository-Variablen: `MAX_PRICE_PER_NIGHT`, `CHECK_IN`, `CHECK_OUT`,
`REQUIRE_BREAKFAST` (`false` = auch Treffer ohne erkennbares Frühstück melden).
