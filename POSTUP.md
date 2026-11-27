# Postup: Heureka + Google Nákupy pre BEERSTATION

Adresy feedov (generujú sa automaticky každú noc):

| Feed | Dočasná adresa (funguje hneď) | Po nastavení DNS |
|---|---|---|
| Heureka | https://artemboldyrev-ui.github.io/beerstation-feed/heureka.xml | https://feed.beerstation.sk/heureka.xml |
| Google | https://artemboldyrev-ui.github.io/beerstation-feed/google.xml | https://feed.beerstation.sk/google.xml |
| Report | https://artemboldyrev-ui.github.io/beerstation-feed/report.json | https://feed.beerstation.sk/report.json |

Na registráciu stačí dočasná adresa. Vlastnú doménu môžete doplniť kedykoľvek neskôr.

---

## 1. (Voliteľné) Vlastná doména feed.beerstation.sk – Websupport, 5 min
1. Prihláste sa do WebAdminu Websupportu → doména **beerstation.sk** → **DNS**.
2. Pridajte záznam:
   - Typ: **CNAME**
   - Názov: **feed**
   - Hodnota: **artemboldyrev-ui.github.io.**
   - TTL: predvolené
3. Napíšte mi – zapnem doménu na GitHube (CNAME + HTTPS) a zmením adresy.

## 2. Heureka – asi 30 min + schválenie ~2 pracovné dni
1. Otvorte **https://sluzby.heureka.sk** → **Registrácia obchodu**.
2. Vyplňte firmu: GROWLER s.r.o., IČO 50881825, adresa Zámocká 5, 811 01 Bratislava, web https://www.beerstation.sk, kontakt.
3. Zvoľte bezplatný režim (bez platby za preklik). PPC sa dá zapnúť neskôr.
4. Do poľa **URL XML feedu** vložte adresu Heureka feedu z tabuľky hore.
5. Po schválení v administrácii Heureky:
   - skontrolujte **Chyby vo feede** a **Párovanie kategórií** (naše kategórie ako „Pivo | Štýl piva | IPA“ priradíte ku kategórii Heureky),
   - Overené zákazníkmi (verzia Start je zadarmo) – vyžaduje meraný kód po objednávke; dá sa vložiť cez Google Tag Manager, ak k nemu máte prístup.

## 3. Google Merchant Center – asi 1 h + kontrola produktov 3–7 dní
1. Otvorte **https://merchants.google.com** a prihláste sa firemným Google účtom.
2. Údaje o firme: GROWLER s.r.o., krajina **Slovensko**, web **https://www.beerstation.sk**.
3. **Overenie webu**: zvoľte overenie cez **Google Search Console** alebo **DNS (TXT záznam vo Websupporte)**. Doména už má TXT záznamy google-site-verification – ak je Search Console na tomto účte, stačí potvrdiť.
4. **Doprava**: Nastavenia → Doprava a vrátenie → pridať pravidlo pre Slovensko (cena dopravy, zadarmo nad 70 €, doba doručenia).
5. **Vrátenie tovaru**: 14 dní (podľa obchodných podmienok).
6. **Produkty** → Pridať produkty → **Zo súboru** → **Pridať adresu URL** (plánované načítanie) → vložte adresu Google feedu z tabuľky, frekvencia **denne**.
7. **Programy** / Marketing → zapnite **Bezplatné záznamy** (free listings). Platené reklamy nezapínajte.
8. Po pár dňoch skontrolujte Produkty → Diagnostika (zamietnuté položky).

## Pred spustením ešte doplniť
- Stránka **Doprava a platby** na webe je prázdna – Heureka aj Google ju kontrolujú.
- Ceny dopravy pošlite – upravím ich vo feede (teraz zástupná hodnota 3,90 €, zadarmo nad 70 €).
- Odporúčaná veková brána 18+ na webe (alkohol).
