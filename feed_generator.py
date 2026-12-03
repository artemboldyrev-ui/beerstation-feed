#!/usr/bin/env python3
"""
Generátor produktových feedov pre Heureku a Google Merchant Center
priamo z verejného webu beerstation.sk – bez zásahu do e-shopu (CreativeSites).

Ako to funguje:
  1. načíta zoznam produktov zo sitemap-products.xml,
  2. z každej produktovej stránky prečíta štruktúrované dáta schema.org (JSON-LD):
     názov, značka, SKU, obrázok, cena, dostupnosť, kategórie (breadcrumb),
  3. vyfiltruje produkty (len skladom, bez sudov),
  4. zapíše heureka.xml a google.xml.

Použitie:
  python3 feed_generator.py                 # všetky produkty
  python3 feed_generator.py --limit 50      # test na 50 produktoch
  python3 feed_generator.py --out ./public  # kam uložiť feedy
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import html
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

SITE = "https://www.beerstation.sk"
SITEMAP = f"{SITE}/sitemap-products.xml"
USER_AGENT = "BeerStation-FeedGenerator/1.0 (+https://www.beerstation.sk)"

# --- Nastavenia, ktoré treba overiť / doplniť ------------------------------
FREE_SHIPPING_FROM = 70.0          # doprava zdarma od (EUR s DPH)
HEUREKA_DELIVERY = [               # podľa objednávkového procesu na webe (kontrola Heureky 1.12.2026)
    # (ID prepravcu podľa Heureky, cena s DPH, cena pri dobierke)
    ("DPD", 4.99, None),           # Kuriér DPD 4,99 €, od 70 € zdarma
]
HEUREKA_KEGS = False               # sudy (KEG/KeyKeg) na Heureku nedávať; v Google feede sú
ONLY_IN_STOCK = True
WORKERS = 3                        # počet súbežných stiahnutí (šetrne k webu)
DELAY = 0.25                       # pauza medzi požiadavkami na jedno vlákno (s)

# Google kategórie podľa poslednej úrovne kategórie Heureky; bez zhody si kategóriu určí Google sám.
# (https://www.google.com/basepages/producttype/taxonomy-with-ids.sk-SK.txt)
GOOGLE_CATEGORY = {
    "Pivá": 414, "Vína": 421, "Šumivé vína a šampanské": 421, "Vermuty": 421, "Cidery": 6761,
    "Rumy": 2605, "Giny": 1671, "Vodky": 2107, "Whisky": 1926, "Likéry": 2933, "Tequily": 2220,
    "Brandy": 2364, "Absinthy": 505761, "Pálenky": 417, "Miešané nápoje": 5887,
    # darčekové sady a kalendáre obsahujú alkohol – pre Google musia byť označené ako alkohol
    "Darčekové koše": 499676, "Adventné kalendáre": 499676,
    "Šťavy a sirupy": 413, "Limonády": 413, "Poháre": 674, "Darčekové poukazy": 53,
    "Dámske tričká": 212, "Dámske mikiny": 212, "Pánske tričká": 212, "Pánske mikiny": 212,
    "Výčapné zariadenie": 1817, "Príslušenstvo k výčapným zariadeniam": 1817, "Gastro chladničky": 686,
}

# Výrobca podľa názvu, keď na webe nie je vyplnený (len nápoje a zariadenia PEGAS)
KNOWN_BRANDS = [
    "9 Mile", "Absolut", "Amaretto Disaronno", "Ballantine's", "Beefeater", "Belvedere", "Božkov", "Bushmills", "Campari",
    "Captain Morgan", "Citadelle", "Cointreau", "Diplomático", "Dos Maderas", "El Jimador", "Fernet Stock", "Gin Mare",
    "Gordon's", "Havana Club", "Hennessy", "Herradura", "Chateau Freistadt", "Jack Daniel's", "Jameson", "Jim Beam",
    "Johnnie Walker", "Jose Cuervo", "Larios", "Malfy", "Martini", "Metaxa", "Millonario", "Monin", "Monkey 47",
    "Mr. Black", "Nikka", "Olmeca", "Passoa", "PEGAS", "Planteray", "Plantation", "Pútec", "R.Jelínek", "Ron Espero",
    "Slane", "Smirnoff", "Tatratea", "The Demon's Share", "Tia Maria", "Tullamore Dew", "Unicum", "Vinberg",
    "Vladár a syn", "Žufánek",
]

# Kategórie Heureky (https://www.heureka.sk/direct/xml-export/shops/heureka-sekce.xml)
_ALKO = "Heureka.sk | Jedlo a nápoje | Alkoholické nápoje | "
_NEALKO = "Heureka.sk | Jedlo a nápoje | Nealkoholické nápoje | "
_DARCEKY = "Heureka.sk | Hobby | Zábava | Originálne darčeky | "
_SPOTREBICE = "Heureka.sk | Domáce a osobné spotrebiče | Kuchynské spotrebiče | "
_DAMSKE = "Heureka.sk | Oblečenie, obuv a doplnky | Dámske oblečenie | "
_PANSKE = "Heureka.sk | Oblečenie, obuv a doplnky | Pánske oblečenie | "
# (kategória na webe, názov produktu, kategória Heureky) – regulárne výrazy bez diakritiky, malými písmenami.
# Platí prvé pravidlo, ktoré sedí; bez zhody ostane kategória z webu (zoznam je v report.json).
HEUREKA_CATEGORY_RULES = [
    (r"", r"poukazk", _DARCEKY + "Darčekové poukazy"),
    (r"", r"adventny kalendar", "Heureka.sk | Bývanie a doplnky | Bytové dekorácie | Sviatočné dekorácie | Vianoce | Adventné kalendáre"),
    # prázdne krabice, prepravky a fľaše nemajú na Heureke vhodnú kategóriu
    (r"", r"prazdna|^(bs|stern) darcekova krabica|prepravka|zalohovan|plastov[ae] flas", None),
    (r"^(doplnkovy produkt|pivovar|vianoce|pivo)", r"\b(sada|set)\b|darcekove balenie", _DARCEKY + "Darčekové koše"),
    (r"^doplnkovy produkt", r"^pohar", "Heureka.sk | Bývanie a doplnky | Bytové doplnky | Doplnky do kuchyne | Stolovanie | Poháre"),
    (r"merch", r"damsk.*mikina", _DAMSKE + "Dámské mikiny a svetry | Dámske mikiny"),
    (r"merch", r"damsk.*tricko", _DAMSKE + "Dámske tričká a tielka | Dámske tričká"),
    (r"merch", r"pansk.*mikina", _PANSKE + "Pánske mikiny a svetre | Pánske mikiny"),
    (r"merch", r"pansk.*tricko", _PANSKE + "Pánske tričká a tielka | Pánske tričká"),
    (r"pochutiny", r"lupienky|chips", "Heureka.sk | Jedlo a nápoje | Trvanlivé potraviny | Slané snacky | Chipsy a lupienky"),
    (r"^limonady|^pivovar", r"sirup|monin", _NEALKO + "Šťavy a sirupy"),
    (r"^limonady|^pivovar", r"limonad", _NEALKO + "Limonády"),
    (r"^pivo( |$)", r"", _ALKO + "Pivá"),
    (r"^pivovar|^vianoce", r"\d\s*°|suchy februar", _ALKO + "Pivá"),
    (r"^alkohol", r"absinth", _ALKO + "Absinthy"),
    (r"^alkohol", r"vermuth|vermut", _ALKO + "Vermuty"),
    (r"^alkohol", r"tequila|herradura", _ALKO + "Tequily"),
    (r"^alkohol", r"brandy|konak", _ALKO + "Brandy"),
    (r"^alkohol", r"borovicka|slivovica", _ALKO + "Pálenky"),
    (r"^alkohol \| gin", r"", _ALKO + "Giny"),
    (r"^alkohol \| rum", r"", _ALKO + "Rumy"),
    (r"^alkohol \| vodka", r"", _ALKO + "Vodky"),
    (r"^alkohol \| whisky", r"", _ALKO + "Whisky"),
    (r"^alkohol \| likery", r"", _ALKO + "Likéry"),
    (r"^alkohol \| ovocne destilaty", r"", _ALKO + "Pálenky"),
    (r"^alkohol \| sampanske|^vino \| sumive", r"", _ALKO + "Šumivé vína a šampanské"),
    (r"^vino", r"frizzante", _ALKO + "Šumivé vína a šampanské"),
    (r"^vino \| cider", r"", _ALKO + "Cidery"),
    (r"^vino \| spritz", r"", _ALKO + "Miešané nápoje"),
    (r"^vino", r"", _ALKO + "Vína"),
    (r"^zariadenia \| chladiace boxy", r"", "Heureka.sk | Veľké spotrebiče | Spotrebiče do kuchyne | Varenie a ohrievanie | Vybavenie profesionálnych kuchýň | Gastro chladničky"),
    (r"^zariadenia \| prenosne vycapy", r"", _SPOTREBICE + "Príprava nápojov | Výčapné zariadenie"),
    (r"^zariadenia", r"podstolovy chladic", _SPOTREBICE + "Príprava nápojov | Výčapné zariadenie"),
    (r"^zariadenia", r"", _SPOTREBICE + "Príslušenstvo ku kuchynským spotrebičom | Príslušenstvo k výčapným zariadeniam"),
]
# služby a zálohy – do produktových feedov nepatria
SERVICE_RE = re.compile(r"^(pren[aá]jom\b|z[aá]lohovan)", re.I)
# ---------------------------------------------------------------------------

LD_RE = re.compile(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
# Dostupnosť z HTML stránky – JSON-LD na webe uvádza „InStock“ aj pri vypredaných produktoch (zistila Heureka 1.12.2026).
STOCK_RE = re.compile(r'class="\s*prod_in_stock_info"[^>]*data-stock="(-?[\d.,]+)"')
AVAIL_RE = re.compile(r'class="shop_product_availability_value[^"]*"\s+title="([^"]*)"')
META_DESC_RE = re.compile(r'<meta\s+name="description"\s+content="([^"]*)"', re.I)
# sudy: KEG, KeyKeg, preklep "KeKeg", alebo objem 10–59 litrov v názve (napr. "30L")
KEG_RE = re.compile(r'(key\s?keg|kekeg|\bkeg\b|\b[1-5][0-9]\s?l\b)', re.I)


def fetch(url: str, retries: int = 5) -> str:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            last = e
            # 429 = web je preťažený -> počkať dlhšie (15, 30, 45, 60 s)
            time.sleep(15 * (attempt + 1) if e.code == 429 else 2 * (attempt + 1))
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{url}: {last}")


def product_urls() -> list[str]:
    xml = fetch(SITEMAP)
    return [html.unescape(u.strip()) for u in re.findall(r"<loc>([^<]+)</loc>", xml)]


def parse_product(url: str) -> dict | None:
    time.sleep(DELAY)
    page = fetch(url)
    product, crumbs = None, []
    for block in LD_RE.findall(page):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        for d in data if isinstance(data, list) else [data]:
            t = d.get("@type")
            if t == "Product":
                product = d
            elif t == "BreadcrumbList":
                items = sorted(d.get("itemListElement", []), key=lambda x: x.get("position", 0))
                crumbs = [i.get("item", {}).get("name", "") for i in items]
    if not product:
        return None
    offers = product.get("offers") or [{}]
    offer = offers[0] if isinstance(offers, list) else offers
    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    image = product.get("image")
    if isinstance(image, list):
        image = image[0] if image else None
    desc = (product.get("description") or "").strip()
    if not desc:
        m = META_DESC_RE.search(page)
        generic = m.group(1) if m else ""
        # meta description je na webe často všeobecná – vtedy radšej poskladáme vlastný popis
        desc = generic if generic and product.get("name", "") in generic else ""
    categories = [c for c in crumbs[:-1] if c]  # posledná položka = samotný produkt
    sm, am = STOCK_RE.search(page), AVAIL_RE.search(page)
    stock = float(sm.group(1).replace(",", ".")) if sm else None
    avail_text = html.unescape(am.group(1)).strip() if am else ""
    # skladom len vtedy, keď web ukazuje „Skladom“ a kladný počet kusov (bez týchto údajov radšej nie)
    in_stock = stock is not None and stock > 0 and avail_text.lower().startswith("skladom")
    return {
        "id": str(product.get("sku") or "").strip(),
        "name": html.unescape(product.get("name", "")).strip(),
        "brand": html.unescape(brand or "").strip(),
        "description": html.unescape(desc),
        "url": offer.get("url") or url,
        "image": image,
        "price": float(offer.get("price") or 0),
        "currency": offer.get("priceCurrency", "EUR"),
        "in_stock": in_stock,
        "stock": stock,
        "avail_text": avail_text,
        "categories": categories,
    }


def brand_for(p: dict) -> str:
    top = p["categories"][0] if p["categories"] else ""
    if p["brand"] or top not in ("Alkohol", "Víno", "Limonády / Nealko", "Zariadenia"):
        return p["brand"]
    name = plain(p["name"]).replace("’", "'")
    return next((b for b in KNOWN_BRANDS if re.search(rf"(?<!\w){re.escape(plain(b))}(?!\w)", name)), "")


def is_keg(p: dict) -> bool:
    return bool(KEG_RE.search(p["name"])) or any("sud" in c.lower() for c in p["categories"])


def keep(p: dict) -> tuple[bool, str]:
    if not p["id"] or not p["name"]:
        return False, "chýba ID/názov"
    if p["price"] <= 0:
        return False, "nulová cena"
    if not p["image"]:
        return False, "chýba obrázok"
    if ONLY_IN_STOCK and not p["in_stock"]:
        return False, "nie je skladom"
    if SERVICE_RE.search(p["name"]):
        return False, "služba"
    return True, ""


def description_for(p: dict) -> str:
    if p["description"]:
        return p["description"]
    cat = p["categories"][-1] if p["categories"] else ""
    parts = [p["name"]]
    if p["brand"]:
        parts.append(f"od pivovaru {p['brand']}" if p["categories"][:1] == ["Pivo"] else f"– {p['brand']}")
    if cat:
        parts.append(f"({cat})")
    return " ".join(parts) + ". Remeselné nápoje v maximálnej čerstvosti z BEER STATION."


def x(s) -> str:
    return escape(str(s), {'"': "&quot;"})


def plain(s: str) -> str:
    """malé písmená bez diakritiky (° ostáva)"""
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


def heureka_category(p: dict) -> str | None:
    path, name = plain(" | ".join(c.strip() for c in p["categories"])), plain(p["name"])
    for cat_re, name_re, target in HEUREKA_CATEGORY_RULES:
        if re.search(cat_re, path) and re.search(name_re, name):
            return target
    return None


def heureka_name(p: dict) -> str:
    # zákazníci hľadajú „Funky Fluid“, na webe je skratka „FF“
    return re.sub(r"^FF\b", "Funky Fluid", p["name"]) if p["brand"] == "Funky Fluid" else p["name"]


def write_heureka(products: list[dict], path: Path) -> None:
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<SHOP>"]
    for p in products:
        out.append("  <SHOPITEM>")
        out.append(f"    <ITEM_ID>{x(p['id'])}</ITEM_ID>")
        out.append(f"    <PRODUCTNAME>{x(heureka_name(p))}</PRODUCTNAME>")
        out.append(f"    <PRODUCT>{x(heureka_name(p))}</PRODUCT>")
        out.append(f"    <DESCRIPTION>{x(description_for(p))}</DESCRIPTION>")
        out.append(f"    <URL>{x(p['url'])}</URL>")
        out.append(f"    <IMGURL>{x(p['image'])}</IMGURL>")
        out.append(f"    <PRICE_VAT>{p['price']:.2f}</PRICE_VAT>")
        if p["brand"]:
            out.append(f"    <MANUFACTURER>{x(p['brand'])}</MANUFACTURER>")
        category = heureka_category(p) or " | ".join(p["categories"])
        if category:
            out.append(f"    <CATEGORYTEXT>{x(category)}</CATEGORYTEXT>")
        out.append("    <DELIVERY_DATE>0</DELIVERY_DATE>")
        for carrier, price, cod in HEUREKA_DELIVERY:
            dp = 0.0 if p["price"] >= FREE_SHIPPING_FROM else price
            out.append("    <DELIVERY>")
            out.append(f"      <DELIVERY_ID>{x(carrier)}</DELIVERY_ID>")
            out.append(f"      <DELIVERY_PRICE>{dp:.2f}</DELIVERY_PRICE>")
            if cod is not None:
                out.append(f"      <DELIVERY_PRICE_COD>{cod:.2f}</DELIVERY_PRICE_COD>")
            out.append("    </DELIVERY>")
        out.append("  </SHOPITEM>")
    out.append("</SHOP>")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def write_google(products: list[dict], path: Path) -> None:
    out = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<rss version="2.0" xmlns:g="http://base.google.com/ns/1.0">',
        "  <channel>",
        "    <title>BEER STATION</title>",
        f"    <link>{SITE}/</link>",
        "    <description>Remeselné pivo, víno a doplnky</description>",
    ]
    for p in products:
        gcat = GOOGLE_CATEGORY.get((heureka_category(p) or "").split(" | ")[-1])
        out.append("    <item>")
        out.append(f"      <g:id>{x(p['id'])}</g:id>")
        out.append(f"      <g:title>{x(p['name'][:150])}</g:title>")
        out.append(f"      <g:description>{x(description_for(p)[:5000])}</g:description>")
        out.append(f"      <g:link>{x(p['url'])}</g:link>")
        out.append(f"      <g:image_link>{x(p['image'])}</g:image_link>")
        out.append(f"      <g:availability>{'in_stock' if p['in_stock'] else 'out_of_stock'}</g:availability>")
        out.append(f"      <g:price>{p['price']:.2f} {x(p['currency'])}</g:price>")
        out.append("      <g:condition>new</g:condition>")
        if p["brand"]:
            out.append(f"      <g:brand>{x(p['brand'])}</g:brand>")
        out.append("      <g:identifier_exists>no</g:identifier_exists>")
        if gcat:
            out.append(f"      <g:google_product_category>{gcat}</g:google_product_category>")
        if p["categories"]:
            out.append(f"      <g:product_type>{x(' > '.join(p['categories']))}</g:product_type>")
        out.append("    </item>")
    out += ["  </channel>", "</rss>"]
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="spracovať len prvých N produktov (test)")
    ap.add_argument("--out", default=".", help="adresár pre výstupné feedy")
    ap.add_argument("--random", action="store_true", help="s --limit: náhodná vzorka namiesto prvých N")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    urls = product_urls()
    if args.random and args.limit:
        import random
        urls = random.sample(urls, min(args.limit, len(urls)))
    elif args.limit:
        urls = urls[: args.limit]
    print(f"Produktov v sitemap: {len(urls)}", file=sys.stderr)

    parsed, errors = [], []
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(parse_product, u): u for u in urls}
        for i, f in enumerate(cf.as_completed(futs), 1):
            try:
                p = f.result()
                if p:
                    parsed.append(p)
                else:
                    errors.append((futs[f], "bez štruktúrovaných dát"))
            except Exception as e:  # noqa: BLE001
                errors.append((futs[f], str(e)))
            if i % 200 == 0:
                print(f"  {i}/{len(urls)}", file=sys.stderr)

    for p in parsed:
        p["brand"] = brand_for(p)
    kept, skipped = [], {}
    seen = set()
    for p in parsed:
        ok, why = keep(p)
        if ok and p["id"] in seen:
            ok, why = False, "duplicitné ID"
        if ok:
            kept.append(p)
            seen.add(p["id"])
        else:
            skipped[why] = skipped.get(why, 0) + 1
    kept.sort(key=lambda p: p["name"])

    heureka = kept if HEUREKA_KEGS else [p for p in kept if not is_keg(p)]
    write_heureka(heureka, out_dir / "heureka.xml")
    write_google(kept, out_dir / "google.xml")

    report = {
        "vygenerovane": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "v_sitemap": len(urls),
        "nacitane": len(parsed),
        "vo_feede_heureka": len(heureka),
        "vo_feede_google": len(kept),
        "heureka_bez_kategorie": [p["name"] for p in heureka if not heureka_category(p)],
        "vynechane": skipped,
        "skladom_ale_chyba_cena_alebo_obrazok": sorted(
            f"{p['name']} – {keep(p)[1]}" for p in parsed
            if p["in_stock"] and keep(p)[1] in ("nulová cena", "chýba obrázok")
        ),
        "dostupnost_na_webe": {k: sum(1 for p in parsed if p["avail_text"] == k) for k in sorted({p["avail_text"] for p in parsed})},
        "chyby": len(errors),
        "ukazka_chyb": errors[:10],
    }
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
    if len(errors) > 0.05 * len(urls):
        # web bol preťažený – radšej nechať zverejnený včerajší feed než stratiť časť produktov
        print(f"Príliš veľa chýb ({len(errors)}/{len(urls)}), feed sa nezverejní.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
