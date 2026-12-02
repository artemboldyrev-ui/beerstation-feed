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
EXCLUDE_KEGS = True                # sudy (KEG/KeyKeg) do feedu nedávať
ONLY_IN_STOCK = True
WORKERS = 3                        # počet súbežných stiahnutí (šetrne k webu)
DELAY = 0.25                       # pauza medzi požiadavkami na jedno vlákno (s)

# Google kategórie (https://www.google.com/basepages/producttype/taxonomy-with-ids.sk-SK.txt)
GOOGLE_CATEGORY_BY_TOP = {
    "pivo": 414,    # Jedlo, nápoje a tabak > Nápoje > Alkoholické nápoje > Pivo
    "víno": 421,    # ... > Alkoholické nápoje > Víno
}
GOOGLE_CATEGORY_DEFAULT = 413      # Jedlo, nápoje a tabak > Nápoje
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


def keep(p: dict) -> tuple[bool, str]:
    if not p["id"] or not p["name"]:
        return False, "chýba ID/názov"
    if p["price"] <= 0:
        return False, "nulová cena"
    if not p["image"]:
        return False, "chýba obrázok"
    if ONLY_IN_STOCK and not p["in_stock"]:
        return False, "nie je skladom"
    if EXCLUDE_KEGS and (KEG_RE.search(p["name"]) or any("sud" in c.lower() for c in p["categories"])):
        return False, "sud"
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


def write_heureka(products: list[dict], path: Path) -> None:
    out = ['<?xml version="1.0" encoding="utf-8"?>', "<SHOP>"]
    for p in products:
        out.append("  <SHOPITEM>")
        out.append(f"    <ITEM_ID>{x(p['id'])}</ITEM_ID>")
        out.append(f"    <PRODUCTNAME>{x(p['name'])}</PRODUCTNAME>")
        out.append(f"    <PRODUCT>{x(p['name'])}</PRODUCT>")
        out.append(f"    <DESCRIPTION>{x(description_for(p))}</DESCRIPTION>")
        out.append(f"    <URL>{x(p['url'])}</URL>")
        out.append(f"    <IMGURL>{x(p['image'])}</IMGURL>")
        out.append(f"    <PRICE_VAT>{p['price']:.2f}</PRICE_VAT>")
        if p["brand"]:
            out.append(f"    <MANUFACTURER>{x(p['brand'])}</MANUFACTURER>")
        if p["categories"]:
            out.append(f"    <CATEGORYTEXT>{x(' | '.join(p['categories']))}</CATEGORYTEXT>")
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
        top = p["categories"][0].lower() if p["categories"] else ""
        gcat = GOOGLE_CATEGORY_BY_TOP.get(top, GOOGLE_CATEGORY_DEFAULT)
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

    write_heureka(kept, out_dir / "heureka.xml")
    write_google(kept, out_dir / "google.xml")

    report = {
        "vygenerovane": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "v_sitemap": len(urls),
        "nacitane": len(parsed),
        "vo_feede": len(kept),
        "vynechane": skipped,
        "dostupnost_na_webe": {k: sum(1 for p in parsed if p["avail_text"] == k) for k in sorted({p["avail_text"] for p in parsed})},
        "chyby": len(errors),
        "ukazka_chyb": errors[:10],
    }
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
