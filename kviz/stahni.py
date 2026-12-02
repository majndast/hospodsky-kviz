#!/usr/bin/env python3
"""Hospodský trénink – scraper zpráv a generátor otázek.

Použití:
  python kviz/stahni.py sber                 # stáhne RSS a přidá zprávy do kviz/data/zpravy.json
  python kviz/stahni.py aktuality [--tyden 2026-W48]
                                             # z minulého týdne udělá sadu Aktuality
  python kviz/stahni.py banka --pocet 5      # (s API klíčem) přidá do banky nové otázky ke každé kategorii
  python kviz/stahni.py archiv --pocet 60    # (s API klíčem) tréninkové otázky z archivu skutečných kvízů
  python kviz/stahni.py temata               # (s API klíčem) přesné zařazení celého archivu do témat
  python kviz/stahni.py --auto               # sběr vždy; aktuality, když chybí soubor za minulý týden

Bez ANTHROPIC_API_KEY se aktuality skládají z titulků (doplň chybějící slovo).
S klíčem je vymyslí Claude jako opravdové kvízové otázky s krátkou odpovědí.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import random
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from zoneinfo import ZoneInfo

KOREN = Path(__file__).resolve().parent.parent
ZDROJE = KOREN / "kviz" / "zdroje.json"
ZPRAVY = KOREN / "kviz" / "data" / "zpravy.json"
WEB = KOREN / "web"
AKT_DIR = WEB / "aktuality"
BANKA = WEB / "otazky.json"
PRAHA = ZoneInfo("Europe/Prague")
DRZET_DNI = 21
MODEL = os.environ.get("KVIZ_MODEL", "claude-sonnet-5-5")  # levnější než Opus, na kvízové otázky stačí
SOUBEH = int(os.environ.get("SOUBEH", "6"))  # kolik dávek posílat Claudovi najednou
POCET_AKTUALIT = 15  # v kvízu se z nich náhodně vybere 5

KATEGORIE = {
    "historie": "Historie",
    "zemepis": "Zeměpis",
    "priroda": "Příroda",
    "veda": "Věda a technika",
    "sport": "Sport",
    "film": "Film a seriály",
    "hudba": "Hudba",
    "literatura": "Literatura",
    "umeni": "Umění a architektura",
    "jidlo": "Jídlo a pití",
    "cesko": "Česko a Slovensko",
    "spolecnost": "Společnost a celebrity",
    "hadanky": "Hádanky a slovní hrátky",
}
SEMINKA = KOREN / "kviz" / "data" / "archiv" / "seminka.json"
POUZITA = KOREN / "kviz" / "data" / "archiv" / "pouzita_seminka.json"


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def nacti_json(cesta: Path, vychozi):
    try:
        return json.loads(cesta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return vychozi


def uloz_json(cesta: Path, data, indent=1):
    cesta.parent.mkdir(parents=True, exist_ok=True)
    tmp = cesta.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")
    tmp.replace(cesta)


# ---------------------------------------------------------------- sběr RSS

def bez_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parsuj_datum(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    text = text.strip()
    try:
        d = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        try:
            d = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=PRAHA)
    return d.astimezone(dt.timezone.utc)


def parsuj_feed(xml_bytes: bytes, zdroj: str) -> list[dict]:
    """RSS 2.0 i Atom. Vrací seznam zpráv {titulek, popis, odkaz, cas, zdroj}."""
    koren = ET.fromstring(xml_bytes)
    zpravy = []

    def text(el, *jmena):
        for j in jmena:
            for x in el.iter():
                if x.tag.split("}")[-1] == j and (x.text or "").strip():
                    return x.text
        return ""

    polozky = [e for e in koren.iter() if e.tag.split("}")[-1] in ("item", "entry")]
    for p in polozky:
        titulek = bez_html(text(p, "title"))
        if not titulek:
            continue
        odkaz = ""
        for x in p:
            if x.tag.split("}")[-1] == "link":
                odkaz = (x.get("href") or x.text or "").strip()
                if odkaz:
                    break
        cas = parsuj_datum(text(p, "pubDate", "published", "updated", "date"))
        zpravy.append({
            "titulek": titulek,
            "popis": bez_html(text(p, "description", "summary", "content"))[:400],
            "odkaz": odkaz,
            "cas": (cas or dt.datetime.now(dt.timezone.utc)).isoformat(timespec="minutes"),
            "zdroj": zdroj,
        })
    return zpravy


def stahni(url: str) -> bytes:
    if url.startswith("file://"):
        return Path(url[7:]).read_bytes()
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; kviz-trenink/1.0)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
    })
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read()


def klic_zpravy(z: dict) -> str:
    return hashlib.sha1((z.get("odkaz") or z["titulek"]).encode()).hexdigest()[:16]


def sber() -> int:
    kanaly = nacti_json(ZDROJE, {"kanaly": []})["kanaly"]
    db = {z["id"]: z for z in nacti_json(ZPRAVY, [])}
    nove = 0
    for k in kanaly:
        try:
            zpravy = parsuj_feed(stahni(k["url"]), k["nazev"])
        except Exception as e:  # jeden rozbitý kanál nesmí shodit celý běh
            log(f"  ! {k['nazev']}: {e}")
            continue
        pridano = 0
        for z in zpravy:
            z["id"] = klic_zpravy(z)
            if z["id"] not in db:
                db[z["id"]] = z
                pridano += 1
        nove += pridano
        log(f"  {k['nazev']}: {len(zpravy)} zpráv, nových {pridano}")
    hranice = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DRZET_DNI)
    drzet = [z for z in db.values() if dt.datetime.fromisoformat(z["cas"]) >= hranice]
    drzet.sort(key=lambda z: z["cas"], reverse=True)
    uloz_json(ZPRAVY, drzet, indent=0)
    log(f"Sběr hotov: nových {nove}, v databázi {len(drzet)}")
    return nove


# ---------------------------------------------------------------- týdny

def iso_tyden(d: dt.date) -> str:
    r, t, _ = d.isocalendar()
    return f"{r}-W{t:02d}"


def hranice_tydne(tyden: str) -> tuple[dt.datetime, dt.datetime]:
    pondeli = dt.date.fromisocalendar(int(tyden[:4]), int(tyden[6:]), 1)
    od = dt.datetime.combine(pondeli, dt.time(), PRAHA)
    return od, od + dt.timedelta(days=7)


def minuly_tyden(ted: dt.datetime | None = None) -> str:
    ted = ted or dt.datetime.now(PRAHA)
    return iso_tyden((ted - dt.timedelta(days=7)).date())


def zpravy_tydne(tyden: str) -> list[dict]:
    od, do = hranice_tydne(tyden)
    vys = []
    for z in nacti_json(ZPRAVY, []):
        cas = dt.datetime.fromisoformat(z["cas"])
        if od <= cas < do:
            vys.append(z)
    return vys


# ---------------------------------------------------------------- důležitost zpráv

STOP = set("""a i o u v k s z na do od po za ze se je to ten ta ty by byl byla bylo jsou být má mají
který která které kteří jak kde kdy proč co už ještě jen než pro při nad pod před mezi podle
the and of in""".split())


def slova(text: str) -> set[str]:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {w[:6] for w in re.findall(r"[a-z0-9]{3,}", t) if w not in STOP}


def serad_podle_dulezitosti(zpravy: list[dict]) -> list[dict]:
    """Zpráva je důležitá, když o stejné věci píše víc různých redakcí."""
    mnoziny = [slova(z["titulek"]) for z in zpravy]
    skore = []
    for i, z in enumerate(zpravy):
        jine = {zpravy[j]["zdroj"] for j, m in enumerate(mnoziny)
                if j != i and zpravy[j]["zdroj"] != z["zdroj"] and len(m & mnoziny[i]) >= 2}
        skore.append((len(jine), z["cas"], z))
    skore.sort(key=lambda x: (x[0], x[1]), reverse=True)
    vys, videno = [], []
    for s, _, z in skore:
        m = slova(z["titulek"])
        if any(len(m & v) >= 3 for v in videno):  # stejná událost už vybraná
            continue
        videno.append(m)
        z = dict(z, vaha=s)
        vys.append(z)
    return vys


# ---------------------------------------------------------------- otázky bez AI (doplňovačka z titulku)

CISLO = re.compile(r"\b\d[\d  ,.]*\d?\s?(?:%|procent\w*|milion\w*|miliard\w*|tisíc\w*|Kč|korun\w*|let|lidí|metrů|km|stupňů|°C)?")
VLASTNI = re.compile(r"(?<![.!?:]\s)(?<!^)\b([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][a-záčďéěíňóřšťúůýž]+(?:\s+[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][a-záčďéěíňóřšťúůýž]+)*)")


def doplnovacka(z: dict) -> dict | None:
    t = z["titulek"]
    kandidati = [(m.group(1), m.start(1)) for m in VLASTNI.finditer(t) if m.start(1) > 0]
    kandidati += [(m.group(0).strip(), m.start()) for m in CISLO.finditer(t) if len(m.group(0).strip()) >= 2]
    kandidati = [k for k in kandidati if len(k[0]) >= 2]
    if not kandidati:
        return None
    # delší víceslovná jména a čísla jsou lepší odpověď než jedno obecné slovo
    odpoved, _ = max(kandidati, key=lambda k: (" " in k[0], any(c.isdigit() for c in k[0]), len(k[0])))
    otazka = t.replace(odpoved, "_____", 1)
    den = dt.datetime.fromisoformat(z["cas"]).astimezone(PRAHA)
    return {
        "q": f"Doplňte titulek z minulého týdne: „{otazka}“",
        "a": odpoved,
        "alt": [],
        "info": f"{z['zdroj']}, {den.day}. {den.month}.",
        "odkaz": z.get("odkaz", ""),
    }


def typ_odpovedi(a: str) -> tuple:
    """Hrubý typ odpovědi, aby distraktory dávaly smysl: číslo s jednotkou, víceslovné jméno, jedno slovo."""
    if any(c.isdigit() for c in a):
        return ("cislo", re.sub(r"[\d\s,.]+", "", a)[:4])
    return ("jmeno", min(len(a.split()), 2))


def aktuality_bez_ai(vybrane: list[dict]) -> list[dict]:
    kandidati = [o for o in (doplnovacka(z) for z in vybrane) if o]
    vys = kandidati[:POCET_AKTUALIT]
    # jako ve skutečném kvízu: část otázek je výběr ze 4 možností, špatné odpovědi z jiných titulků téhož týdne
    rng = random.Random(len(vybrane))
    for i, o in enumerate(vys):
        if i % 2:
            continue
        jine = list({k["a"] for k in kandidati if k["a"] != o["a"] and typ_odpovedi(k["a"]) == typ_odpovedi(o["a"])
                     and k["a"].lower() not in o["q"].lower()})
        if len(jine) >= 3:
            moznosti = rng.sample(jine, 3) + [o["a"]]
            rng.shuffle(moznosti)
            o["moznosti"] = moznosti
            o["a"] = "ABCD"[moznosti.index(o["a"])]
    return vys


# ---------------------------------------------------------------- otázky s Claude

SCHEMA_OTAZEK = {
    "type": "object",
    "properties": {
        "otazky": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "q": {"type": "string"},
                    "a": {"type": "string"},
                    "alt": {"type": "array", "items": {"type": "string"}},
                    "info": {"type": "string"},
                    "moznosti": {"type": "array", "items": {"type": "string"}},
                    "kat": {"type": "string", "enum": list(KATEGORIE)},
                    "zprava": {"type": "integer"},
                },
                "required": ["q", "a", "alt", "info", "moznosti", "kat", "zprava"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["otazky"],
    "additionalProperties": False,
}

STYL = """Píšeš otázky pro český hospodský kvíz (týmová soutěž v hospodě, odpovědi se píšou na papír).
Pravidla dobré otázky:
- jednoznačná, s jednou krátkou odpovědí (jméno, číslo, místo, slovo), kterou lze napsat na papír,
- česky, gramaticky správně, jedna až dvě věty, bez možností a/b/c,
- odpověď nesmí být obsažena v otázce,
- přiměřeně těžká: ne triviální, ale tým se všeobecným přehledem má šanci,
- do „alt“ dej jiné přijatelné tvary odpovědi (příjmení samotné, jiný pravopis, zkratka),
- do „info“ jedna věta kontextu, která se ukáže po vyhodnocení,
- otázka s výběrem: přesně 4 možnosti v poli „moznosti“ (bez písmen), do „a“ jen písmeno správné možnosti (A–D);
  u otevřené otázky je „moznosti“ prázdné pole,
- „kat“ je kategorie, do které otázka nejlépe patří."""


def zavolej_clauda(system: str, prompt: str, schema: dict = SCHEMA_OTAZEK, klic: str = "otazky") -> list[dict]:
    import anthropic  # instaluje se jen ve workflow, lokálně není potřeba

    client = anthropic.Anthropic()
    parametry = dict(
        model=MODEL,
        max_tokens=16000,
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema}},
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    try:
        # když model žádost odmítne, API ji samo zopakuje na záložním modelu
        resp = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **parametry)
    except TypeError:  # starší SDK parametr fallbacks nezná
        resp = client.messages.create(**parametry)
    if resp.stop_reason == "refusal":
        raise RuntimeError("model odmítl odpovědět")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("odpověď se nevešla do max_tokens")
    text = "".join(b.text for b in resp.content if b.type == "text")
    return json.loads(text)[klic]


def uprav_moznosti(o: dict):
    """Výběr A–D: v datech zůstane jen písmeno; otevřená otázka moznosti nemá."""
    m = [x for x in o.get("moznosti") or [] if x.strip()]
    if len(m) == 4 and re.fullmatch(r"\(?[A-Da-d]\)?", o["a"].strip()):
        o["moznosti"] = m
        o["a"] = o["a"].strip().strip("()").upper()
        o["alt"] = []
    else:
        o.pop("moznosti", None)


def aktuality_s_ai(vybrane: list[dict], tyden: str) -> list[dict]:
    od, do = hranice_tydne(tyden)
    radky = []
    for i, z in enumerate(vybrane[:250]):
        den = dt.datetime.fromisoformat(z["cas"]).astimezone(PRAHA)
        radky.append(f"[{i}] {den.day}. {den.month}. | {z['zdroj']} | {z['titulek']} — {z['popis'][:220]}")
    prompt = (
        f"Toto jsou titulky českých zpravodajských webů z týdne {od:%-d. %-m.}–{(do - dt.timedelta(days=1)):%-d. %-m. %Y} "
        f"(seřazené od nejvýznamnějších, podle počtu redakcí, které o věci psaly):\n\n" + "\n".join(radky) +
        f"\n\nVytvoř {POCET_AKTUALIT} otázek do kola „Aktuality z minulého týdne“ ve stylu Hospodského kvízu. "
        "Skutečné aktuality začínají třeba „Minulý týden…“, „Ve středu…“, „Česká média minulý týden informovala…“ a asi "
        "polovina z nich je výběr ze čtyř možností A–D (záludné, věrohodné distraktory), zbytek otevřené otázky "
        "(jméno, místo, číslo). Pokryj různé oblasti: domácí politika, zahraničí, sport, kultura a showbyznys, věda "
        "a technika, kuriozity. Ptej se jen na fakta, která v titulcích nebo popisech opravdu jsou – nic si nedomýšlej. "
        "„kat“ je vždy „aktuality“. V poli „zprava“ uveď číslo zprávy v hranatých závorkách, ze které otázka vychází."
    )
    otazky = zavolej_clauda(STYL, prompt)
    for o in otazky:
        uprav_moznosti(o)
        i = o.pop("zprava", -1)
        o["odkaz"] = vybrane[i]["odkaz"] if 0 <= i < len(vybrane) else ""
    return otazky


# ---------------------------------------------------------------- sestavení sady aktualit

def vytvor_aktuality(tyden: str, pouzij_ai: bool | None = None) -> Path | None:
    zpravy = zpravy_tydne(tyden)
    if not zpravy:
        log(f"Za týden {tyden} nejsou v databázi žádné zprávy – nejdřív spusť sběr.")
        return None
    vybrane = serad_podle_dulezitosti(zpravy)
    if pouzij_ai is None:
        pouzij_ai = bool(os.environ.get("ANTHROPIC_API_KEY"))
    zpusob = "titulky"
    otazky = []
    if pouzij_ai:
        try:
            otazky = aktuality_s_ai(vybrane, tyden)
            zpusob = "ai"
        except Exception as e:
            log(f"  ! generování přes Claude selhalo ({e}), použiji doplňovačky z titulků")
    if not otazky:
        otazky = aktuality_bez_ai(vybrane)
    for o in otazky:
        o["id"] = "akt-" + hashlib.sha1((tyden + o["q"]).encode()).hexdigest()[:8]
        o["kat"] = "aktuality"
    od, do = hranice_tydne(tyden)
    data = {
        "tyden": tyden,
        "od": od.date().isoformat(),
        "do": (do - dt.timedelta(days=1)).date().isoformat(),
        "vytvoreno": dt.datetime.now(PRAHA).isoformat(timespec="minutes"),
        "zpusob": zpusob,
        "otazky": otazky,
        "prehled": [
            {k: z[k] for k in ("titulek", "zdroj", "odkaz", "cas")} for z in vybrane[:60]
        ],
    }
    cesta = AKT_DIR / f"{tyden}.json"
    uloz_json(cesta, data)
    aktualizuj_index()
    log(f"Aktuality {tyden}: {len(otazky)} otázek ({zpusob}), ze {len(zpravy)} zpráv → {cesta.relative_to(KOREN)}")
    return cesta


def aktualizuj_index():
    tydny = []
    for p in sorted(AKT_DIR.glob("20*-W*.json"), reverse=True):
        d = nacti_json(p, {})
        tydny.append({"tyden": d.get("tyden", p.stem), "od": d.get("od"), "do": d.get("do"),
                      "pocet": len(d.get("otazky", [])), "zpusob": d.get("zpusob")})
    uloz_json(AKT_DIR / "index.json", {"tydny": tydny})


# ---------------------------------------------------------------- rozšíření banky otázek

def rozsir_banku(pocet: int, kategorie: list[str] | None = None):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log("Pro rozšíření banky je potřeba ANTHROPIC_API_KEY.")
        return
    banka = nacti_json(BANKA, {"verze": 1, "otazky": []})
    existujici = {o["q"] for o in banka["otazky"]}
    for kat in kategorie or list(KATEGORIE):
        stare = [o["q"] for o in banka["otazky"] if o["kat"] == kat]
        prompt = (
            f"Kategorie: {KATEGORIE[kat]}.\nVytvoř {pocet} nových otázek. Tyto už v bance jsou, neopakuj je "
            f"ani jejich obměny:\n- " + "\n- ".join(random.sample(stare, min(len(stare), 150))) +
            "\n\nZhruba třetinu otázek věnuj Česku a Slovensku. Uváděj jen fakta, kterými si jsi jistý. "
            "Pole „zprava“ vyplň hodnotou -1."
        )
        try:
            nove = zavolej_clauda(STYL, prompt)
        except Exception as e:
            log(f"  ! {kat}: {e}")
            continue
        pridano = 0
        for o in nove:
            o.pop("zprava", None)
            uprav_moznosti(o)
            if o["q"] in existujici:
                continue
            o.update(id=kat[:3] + "-" + hashlib.sha1(o["q"].encode()).hexdigest()[:8], kat=kat, zdroj="AI")
            banka["otazky"].append(o)
            existujici.add(o["q"])
            pridano += 1
        log(f"  {KATEGORIE[kat]}: +{pridano}")
    uloz_json(BANKA, banka, indent=0)


# ---------------------------------------------------------------- otázky z archivu skutečných kvízů

def otazky_z_archivu(pocet: int, davka: int = 30):
    """Ze „semínek“ (začátek skutečné otázky + správná odpověď + úspěšnost) napíše plnohodnotné tréninkové otázky.
    Fakta, na která se Hospodský kvíz už ptal, se často vracejí – trénink na nich má nejvyšší výtěžnost."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log("Pro otázky z archivu je potřeba ANTHROPIC_API_KEY.")
        return
    seminka = nacti_json(SEMINKA, [])
    pouzita = set(nacti_json(POUZITA, []))
    fronta = [x for x in seminka if f"{x['tyden']}-{x['c']}" not in pouzita][:pocet]
    if not fronta:
        log("Žádná nová semínka – spusť kviz/analyza.py po stažení archivu.")
        return
    banka = nacti_json(BANKA, {"verze": 1, "otazky": []})
    existujici = {o["q"] for o in banka["otazky"]}
    pridano = 0

    def zpracuj(i):
        cast = fronta[i:i + davka]
        radky = [f"[{j}] začátek: „{x['q']}“ | správná odpověď: {x['a']} | znalo {x.get('uspesnost') or '?'} % týmů"
                 for j, x in enumerate(cast)]
        prompt = (
            "Níže jsou útržky skutečných otázek z Hospodského kvízu (web zobrazuje jen prvních ~30 znaků) a jejich správné "
            "odpovědi. Ke každému napiš jednu samostatnou tréninkovou otázku, jejíž správná odpověď je ta uvedená "
            "(nebo její podstatná část) a která prověřuje stejnou znalost. Když útržek nestačí k rekonstrukci původní "
            "otázky, zeptej se jinak, ale na stejný fakt/osobu/místo. Pokud odpověď bez kontextu nedává smysl "
            "(např. jen „A“, slovo z přesmyčky, poznávačka obrázku), položku vynech. Používej jen fakta, kterými "
            "si jsi jistý. V poli „zprava“ uveď číslo položky v hranatých závorkách.\n\n" + "\n".join(radky)
        )
        return cast, zavolej_clauda(STYL, prompt)

    davky = list(range(0, len(fronta), davka))
    log(f"Semínek k zpracování: {len(fronta)} v {len(davky)} dávkách, souběžně {SOUBEH}.")
    with ThreadPoolExecutor(max_workers=SOUBEH) as ex:
        budouci = {ex.submit(zpracuj, i): i for i in davky}
        for hotovo, f in enumerate(as_completed(budouci), 1):
            try:
                cast, nove = f.result()
            except Exception as e:
                log(f"  ! dávka {budouci[f] // davka + 1}: {e}")
                continue
            for o in nove:
                j = o.pop("zprava", -1)
                uprav_moznosti(o)
                if o["q"] in existujici or o.get("kat") not in KATEGORIE or o["kat"] == "aktuality":
                    continue
                if 0 <= j < len(cast):
                    x = cast[j]
                    if x.get("uspesnost") is not None:
                        o["uspesnost"] = x["uspesnost"]
                    o["puvod"] = f"HK {x['datum']}"
                o.update(id=o["kat"][:3] + "-" + hashlib.sha1(o["q"].encode()).hexdigest()[:8], zdroj="archiv")
                banka["otazky"].append(o)
                existujici.add(o["q"])
                pridano += 1
            pouzita.update(f"{x['tyden']}-{x['c']}" for x in cast)
            uloz_json(POUZITA, sorted(pouzita), indent=0)
            uloz_json(BANKA, banka, indent=0)
            log(f"  dávka {hotovo}/{len(davky)} hotová, celkem přidáno {pridano}")
    log(f"Z archivu přidáno {pridano} otázek.")


# ---------------------------------------------------------------- zařazení archivu do témat

TEMATA = KOREN / "kviz" / "data" / "archiv" / "temata.json"


def zarad_archiv(davka: int = 120, max_davek: int = 1000):
    """Claude zařadí každou otázku archivu do tématu (podle začátku znění a odpovědi).
    Výsledek se uloží do kviz/data/archiv/temata.json a analyza.py ho použije místo odhadu z klíčových slov."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log("Pro zařazení do témat je potřeba ANTHROPIC_API_KEY.")
        return
    temata = nacti_json(TEMATA, {})
    polozky = []
    for soubor in sorted((KOREN / "kviz" / "data" / "archiv").glob("otazky*.jsonl")):
        for l in soubor.read_text(encoding="utf-8").splitlines():
            if not l.strip():
                continue
            t = json.loads(l)
            for o in t["otazky"]:
                klic = f"{t['tyden']}-{o['c']}"
                if o["c"] > 5 and klic not in temata:
                    polozky.append((klic, o["q"], o.get("odp") if o.get("ok") else ""))
    kat = [k for k in KATEGORIE if k != "aktuality"] + ["mix"]
    schema = {"type": "object", "additionalProperties": False, "required": ["zarazeni"], "properties": {
        "zarazeni": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["i", "kat"],
                                               "properties": {"i": {"type": "integer"}, "kat": {"type": "string", "enum": kat}}}}}}
    popis = ", ".join(f"{k} = {KATEGORIE.get(k, 'nelze určit')}" for k in kat)
    log(f"K zařazení {len(polozky)} otázek, souběžně {SOUBEH}.")

    def zpracuj(i):
        cast = polozky[i:i + davka]
        prompt = ("Zařaď otázky z Hospodského kvízu do témat. Máš jen začátek znění (~30 znaků) a správnou odpověď. "
                  f"Témata: {popis}. Použij „mix“ jen tehdy, když opravdu nejde odhadnout.\n\n" +
                  "\n".join(f"[{j}] {q} → {a or '?'}" for j, (_, q, a) in enumerate(cast)))
        return cast, zavolej_clauda("Jsi pečlivý redaktor kvízových otázek.", prompt, schema, "zarazeni")

    davky = list(range(0, len(polozky), davka))[:max_davek]
    with ThreadPoolExecutor(max_workers=SOUBEH) as ex:
        budouci = {ex.submit(zpracuj, i): i for i in davky}
        for hotovo, f in enumerate(as_completed(budouci), 1):
            try:
                cast, vys = f.result()
            except Exception as e:
                log(f"  ! dávka {budouci[f] // davka + 1}: {e}")
                continue
            for z in vys:
                if 0 <= z["i"] < len(cast):
                    temata[cast[z["i"]][0]] = z["kat"]
            uloz_json(TEMATA, temata, indent=0)
            log(f"  dávka {hotovo}/{len(davky)}: zařazeno {len(temata)}")


# ---------------------------------------------------------------- CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("prikaz", nargs="?", choices=["sber", "aktuality", "banka", "archiv", "temata"])
    ap.add_argument("--auto", action="store_true", help="sběr + aktuality za minulý týden, pokud ještě nejsou")
    ap.add_argument("--tyden", help="ISO týden, např. 2026-W48 (výchozí: minulý týden)")
    ap.add_argument("--bez-ai", action="store_true", help="nepoužívat Claude ani s klíčem")
    ap.add_argument("--pocet", type=int, default=5, help="kolik nových otázek na kategorii (příkaz banka)")
    ap.add_argument("--kategorie", nargs="*", choices=list(KATEGORIE))
    ap.add_argument("--davek", type=int, default=1000, help="temata: max. počet dávek po 120 otázkách")
    a = ap.parse_args(argv)

    if a.auto:
        sber()
        tyden = minuly_tyden()
        if not (AKT_DIR / f"{tyden}.json").exists():
            vytvor_aktuality(tyden, False if a.bez_ai else None)
        else:
            log(f"Aktuality za {tyden} už existují.")
    elif a.prikaz == "sber":
        sber()
    elif a.prikaz == "aktuality":
        vytvor_aktuality(a.tyden or minuly_tyden(), False if a.bez_ai else None)
    elif a.prikaz == "banka":
        rozsir_banku(a.pocet, a.kategorie)
    elif a.prikaz == "archiv":
        otazky_z_archivu(a.pocet)
    elif a.prikaz == "temata":
        zarad_archiv(max_davek=a.davek)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
