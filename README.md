# BEERSTATION – produktové feedy (Heureka, Google)

Feedy sa generujú každý deň automaticky z verejného webu beerstation.sk
(štruktúrované dáta na produktových stránkach) – bez zásahu do e-shopu CreativeSites.

- Heureka: https://feed.beerstation.sk/heureka.xml
- Google Merchant Center: https://feed.beerstation.sk/google.xml
- Report posledného behu: https://feed.beerstation.sk/report.json

## Čo je vo feede
- len produkty **skladom** (na webe „Skladom“ a počet kusov > 0 – JSON-LD dostupnosť je nespoľahlivá), s cenou > 0 a obrázkom
- Heureka **bez sudov** (KEG / KeyKeg / 10–59 L), Google aj so sudmi
- cena **s DPH** (rovnaká ako na webe)

## Nastavenia
Na začiatku `feed_generator.py`: doprava (`HEUREKA_DELIVERY`, `FREE_SHIPPING_FROM`),
vylúčenie sudov, Google kategórie.

## Spustenie ručne
    python3 feed_generator.py --out public
    python3 feed_generator.py --limit 200 --random --out test   # rýchly test

## Vlastná doména
Vo Websupporte (DNS pre beerstation.sk) pridať záznam:
    feed   CNAME   <github-ucet>.github.io.
