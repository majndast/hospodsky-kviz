# Trénink hospodského kvízu

Procvičování na Hospodský kvíz. Formát jako v hospodě: **10 témat × 5 otázek = 50**, první téma jsou
**aktuality z minulého týdne** (část otázek s výběrem A–D jako ve skutečném kvízu). Web: složka `web/` (statický web na Vercelu, Root Directory = `web`).

## Algoritmus
- **Archiv skutečných kvízů:** `kviz/archiv/stahni_archiv.js` prochází veřejné stránky „Odehrané kvízy“ týmů na
  hospodskykviz.cz. Celá republika hraje v týdnu stejnou sadu, takže stačí pár pravidelných týmů (`kviz/archiv/tymy.json`).
  Z každého týdne uloží 50 otázek: začátek znění (web ukazuje ~30 znaků), správnou odpověď a **celostátní úspěšnost**
  (kolik % týmů odpověď znalo). Data: `kviz/data/archiv/otazky*.jsonl`.
- **Rozbor:** `kviz/analyza.py` → `web/archiv.json`: zastoupení a obtížnost kategorií, typy otázek, úspěšnost podle
  pořadí otázky, odpovědi, které se v různých týdnech opakují, nejtěžší otázky, poslední skutečný kvíz.
- **Tréninkové otázky z archivu:** ze „semínek“ (začátek otázky + odpověď + úspěšnost) vznikají plnohodnotné otázky na
  stejná fakta (`python kviz/stahni.py archiv`, s API klíčem). Přednost mají otázky, které znalo 20–70 % týmů, a odpovědi,
  které se opakují. Po vyhodnocení se ukáže, kolik % týmů to na skutečném kvízu vědělo.
- **Výběr témat:** váha = jak často kategorie padá ve skutečných kvízech × jak moc vám nejde.
- **Opakování:** Leitnerovy krabičky – chyba se vrací hned, správná odpověď za 1, 3, 7, 21 a 60 dní.
- **Odhad skóre:** vaše úspěšnost po kategoriích vážená jejich četností v archivu, srovnaná s průměrným týmem.

## Automatika (GitHub Actions → „Trénink hospodského kvízu“)
- 2× denně stáhne titulky z RSS českých zpravodajských webů (`kviz/zdroje.json`) do `kviz/data/zpravy.json`.
- V pondělí vytvoří aktuality za minulý týden (`web/aktuality/<týden>.json`) + přehled zpráv k pročtení.
- V úterý stáhne poslední odehraný kvíz do archivu, přepočítá rozbor a vygeneruje nové tréninkové otázky.
- Bez klíče: aktuality jako doplňovačky z titulků (polovina s možnostmi A–D). S tajným klíčem **`ANTHROPIC_API_KEY`**
  (Settings → Secrets → Actions) píše otázky Claude – aktuality i tréninkové otázky z archivu.
- Ruční spuštění: Actions → **Trénink hospodského kvízu** → Run workflow (`auto` / `aktuality` / `archiv` / `banka`).

## Ruční práce s archivem
```
node kviz/archiv/stahni_archiv.js profily            # historie kvízů týmů z tymy.json
node kviz/archiv/stahni_archiv.js otazky --detail-od 2025-06-01   # otázky po týdnech (s úspěšností od data)
python kviz/analyza.py                               # rozbor → web/archiv.json
python kviz/stahni.py archiv --pocet 100             # tréninkové otázky z archivu (API klíč)
```

## Zařazení archivu do témat
`python kviz/stahni.py temata` (s API klíčem) zařadí všechny otázky archivu do témat; bez klíče se témata odhadují
z klíčových slov a modelu naučeného na archivu. V Actions: Run workflow → `temata`.

## Nasazení
Vercel: nový projekt z tohoto repozitáře, **Root Directory = `web`**, bez build příkazu. Každý push dat se nasadí sám.

Neoficiální tréninková pomůcka, není spojená s pořadateli Hospodského kvízu.
