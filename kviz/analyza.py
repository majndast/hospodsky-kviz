#!/usr/bin/env python3
"""Rozbor archivu skutečných kvízů (kviz/data/archiv/otazky*.jsonl) → web/archiv.json.

Co z archivu vytáhne:
- každý týden má 10 témat po 5 otázkách; téma se zařadí do kategorie podle klíčových slov,
- typ otázky (výběr A–D, přiřazování, obrázek, poslech/video, otevřená),
- celostátní úspěšnost → obtížnost kategorií, typů a pozic v kvízu,
- „evergreeny“: odpovědi, které se v různých týdnech opakují,
- semínka pro generování tréninkových otázek (začátek znění + správná odpověď + úspěšnost).
"""
from __future__ import annotations

import json
import re
import statistics as st
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
ARCHIV = KOREN / "kviz" / "data" / "archiv"
SEMINKA = KOREN / "kviz" / "data" / "archiv" / "seminka.json"
VYSTUP = KOREN / "web" / "archiv.json"

KAT_NAZVY = {
    "aktuality": "Aktuality", "film": "Film a seriály", "hudba": "Hudba", "historie": "Historie",
    "zemepis": "Zeměpis", "sport": "Sport", "jidlo": "Jídlo a pití", "veda": "Věda a technika",
    "priroda": "Příroda", "literatura": "Literatura", "umeni": "Umění a architektura",
    "spolecnost": "Společnost a celebrity", "hadanky": "Hádanky a slovní hrátky", "cesko": "Česko a Slovensko",
    "mix": "Ostatní / mix",
}

# Klíčová slova (bez diakritiky, začátky slov). Váha = kolikrát se objeví v textu tématu.
KLICOVA = {
    "film": "film serial herec herecka rezis oscar postav scen kino komedi hollywood disney pixar marvel netflix "
            "hbo bond trilogi sitcom animovan pohad",
    "hudba": "pisen pisni skladb kapel zpev zpiv album hudb hudeb koncert skupin rapper singl hit opera symfoni "
             "skladatel melodi eurovizi kytar",
    "historie": "stoleti panovnik kral kralov cisar valk bitv revoluc staroveke stredovek dynasti rimsk rimane "
                "egypt habsburk premysl husit tisicilet letopoc historie historick 1. svetov druhe svetov",
    "zemepis": "mest stat hlavni mest ostrov rek hor pohori jezer more ocean kontinent zem hranic vlajk "
               "region kraj obyvatel poust prulav mapa map",
    "sport": "sport fotbal hokej tenis olympi mistrovstv zapas hrac trener tym ligu ligy gol medail zavod "
             "formul f1 cyklist atlet lyz plavan basket box turnaj",
    "jidlo": "jidl pokrm potravin kuchyn recept piv vin koktejl napoj ovoce zelenin syr maso chut koren "
             "omacc dezert restaurac pecen varen sladk",
    "veda": "vedec fyzik chemi prvek vynalez technolog pocitac internet aplikac google mapy vesmir planet "
            "molekul matemat jednotk atom energie robot softwar elektr druzic",
    "priroda": "zvir ptak ryb hmyz rostlin strom kvet houb savec plaz druh les zivocich biolog lidske tel "
               "kost organ nemoc",
    "literatura": "spisovatel kniha knih roman basen basnik autor povidk literar pohadk komiks dilo pisatel "
                  "nobelov",
    "umeni": "obraz malir socha architekt sloh galeri muze malb umel divadl balet",
    "spolecnost": "politik prezident premier vlad celebrit influencer firma znack spolecnost byznys moderator "
                  "televiz instagram youtub sociln reklam slogan",
    "hadanky": "presmyck anagram sifr zasifrov hadank slov pismen rebus doplnt kriz tajenk vyraz rym "
               "pocatecn",
}
KLICOVA = {k: v.split() for k, v in KLICOVA.items()}


def bez_diakritiky(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def zarad_text(text: str) -> tuple[str, int]:
    text = bez_diakritiky(text)
    slova = re.findall(r"[a-z0-9]+", text)
    skore = Counter()
    for kat, kl in KLICOVA.items():
        for w in slova:
            for k in kl:
                if w.startswith(k):
                    skore[kat] += 1
                    break
    if not skore:
        return "mix", 0
    kat, n = skore.most_common(1)[0]
    return kat, n


def zarad_tema(otazky: list[dict], pozice: int) -> list[str]:
    """Kategorie pro každou otázku tématu: vlastní klíčová slova, jinak převažující kategorie tématu."""
    if pozice == 0:
        return ["aktuality"] * len(otazky)
    vlastni = [zarad_text(o["q"] + " " + (o.get("odp") or "")) for o in otazky]
    blok, nb = zarad_text(" ".join(o["q"] + " " + (o.get("odp") or "") for o in otazky))
    blok = blok if nb >= 2 else "mix"
    return [k if n >= 1 else blok for k, n in vlastni]


STOP = set("""kter ktery ktera ktere jak jaky jaka jake jmen jmeno nazev napis napiste uvedt uvedte tento tato toto
tyto jsou bylo byla byl jeho jejich jsme jste vase vasi nas nyni dale take este pouze ten tom pro pri pod nad mezi
podle jako ale nebo tak uz jiz mezi pote vice nejv otazk odpov tema tematu bod body""".split())


def rysy(text: str) -> list[str]:
    return [w[:5] for w in re.findall(r"[a-z]{3,}", bez_diakritiky(text)) if w[:5] not in STOP and w not in STOP]


def dozarad(vsechny: list[dict]):
    """Self-training: naivní Bayes naučený na otázkách zařazených podle klíčových slov dozařadí zbytek.
    Pomáhá i kontext tématu – otázky jednoho tématu (5 za sebou) mají často společný obor."""
    import math
    ucici = [o for o in vsechny if o["kat"] not in ("mix", "aktuality") and o["jistota"] >= 1]
    pocty, slova_kat, slovnik = Counter(), defaultdict(Counter), set()
    for o in ucici:
        pocty[o["kat"]] += 1
        for w in set(rysy(o["_text"])):
            slova_kat[o["kat"]][w] += 1
            slovnik.add(w)
    kats = list(pocty)
    if not kats:
        return
    celkem = sum(pocty.values())

    def posterior(text):
        ws = [w for w in set(rysy(text)) if w in slovnik]
        if not ws:
            return None
        log = {k: math.log(pocty[k] / celkem) + sum(math.log((slova_kat[k][w] + 0.5) / (pocty[k] + 1)) for w in ws) for k in kats}
        m = max(log.values())
        ex = {k: math.exp(v - m) for k, v in log.items()}
        z = sum(ex.values())
        return {k: v / z for k, v in ex.items()}

    bloky = defaultdict(list)
    for o in vsechny:
        bloky[(o["tyden"], o["tema"])].append(o)
    for ob in bloky.values():
        if ob[0]["kat"] == "aktuality":
            continue
        blok_kat, blok_n = zarad_text(" ".join(o["_text"] for o in ob))
        for o in ob:
            if o["jistota"] >= 1:
                continue
            p = posterior(o["_text"]) or {}
            k, v = max(p.items(), key=lambda x: x[1]) if p else ("mix", 0)
            if v >= 0.8:                 # model si je jistý
                o["kat"] = k
            elif blok_n >= 2:            # obor celého tématu podle klíčových slov
                o["kat"] = blok_kat
            else:
                o["kat"] = "mix"


def typ_otazky(o: dict) -> str:
    q, a = bez_diakritiky(o["q"]), (o.get("odp") or "").strip()
    if re.fullmatch(r"\(?[A-D]\)?(\s.*)?", a) and len(a) <= 40 and re.match(r"\(?[A-D]\)", a + ")"):
        return "vyber"
    if re.search(r"\b\d\s*[A-D]\b.*\b\d\s*[A-D]\b", a):
        return "prirazeni"
    if re.search(r"obrazk|kolaz|fotografi|vidite|na mape", q):
        return "obrazek"
    if re.search(r"pustim|poslech|ukazk|video|uslysit|slyset", q):
        return "poslech"
    return "otevrena"


def norm_odpoved(a: str) -> str:
    a = re.sub(r"\(.*?\)", "", a or "")
    a = re.sub(r"^\s*(v|ve|na|o|z|ze)\s+", "", bez_diakritiky(a))
    slova = re.sub(r"[^a-z0-9 ]+", " ", a).split()
    # hrubé odstranění pádových koncovek: Paříž/v Paříži, Německo/Německu
    return " ".join(w[:5] if len(w) >= 5 else w for w in slova)


def nacti():
    tydny = []
    for soubor in sorted(ARCHIV.glob("otazky*.jsonl")):
        for l in soubor.read_text(encoding="utf-8").splitlines():
            if l.strip():
                tydny.append(json.loads(l))
    # stejný týden mohl být stažen víckrát – nech poslední
    podle = {t["tyden"]: t for t in tydny if len(t.get("otazky", [])) >= 40}
    return sorted(podle.values(), key=lambda t: t["datum"])


def main():
    tydny = nacti()
    if not tydny:
        sys.exit("Archiv je prázdný – nejdřív spusť kviz/archiv/stahni_archiv.js")
    vsechny = []
    for t in tydny:
        ot = {o["c"]: o for o in t["otazky"]}
        for blok in range(10):
            ob = [ot[c] for c in range(blok * 5 + 1, blok * 5 + 6) if c in ot]
            for o in ob:
                znama = bool(o.get("ok")) and (o.get("body") or 0) >= 1
                kat, n = ("aktuality", 9) if blok == 0 else zarad_text(o["q"] + " " + (o.get("odp") or ""))
                vsechny.append({
                    "tyden": t["tyden"], "datum": t["datum"], "c": o["c"], "kolo": (o["c"] - 1) // 10 + 1,
                    "tema": blok + 1, "kat": kat, "jistota": n, "typ": typ_otazky(o), "q": o["q"],
                    "a": o["odp"] if znama else None, "_text": o["q"] + " " + (o.get("odp") or ""),
                    "uspesnost": o.get("uspesnost"), "taktika": (o.get("body") or 0) < 0,
                })
    dozarad(vsechny)
    # přesné zařazení od Clauda (python kviz/stahni.py temata) má přednost před odhadem
    temata = ARCHIV / "temata.json"
    if temata.exists():
        z = json.loads(temata.read_text(encoding="utf-8"))
        for o in vsechny:
            k = z.get(f"{o['tyden']}-{o['c']}")
            if k and o["kat"] != "aktuality":
                o["kat"] = k
    for o in vsechny:
        o.pop("_text", None)
        o.pop("jistota", None)

    s_usp = [o for o in vsechny if o["uspesnost"] is not None]

    def souhrn(klic):
        sk = defaultdict(list)
        for o in vsechny:
            sk[o[klic]].append(o)
        vys = []
        for k, ob in sk.items():
            u = [o["uspesnost"] for o in ob if o["uspesnost"] is not None]
            vys.append({"k": k, "pocet": len(ob), "podil": round(len(ob) / len(vsechny), 4),
                        "uspesnost": round(st.mean(u), 1) if u else None})
        return sorted(vys, key=lambda x: -x["pocet"])

    # evergreeny – stejná odpověď v různých týdnech
    odp = defaultdict(list)
    for o in vsechny:
        if o["a"] and o["typ"] in ("otevrena", "obrazek", "poslech"):
            n = norm_odpoved(o["a"])
            if len(n) >= 3 and not re.fullmatch(r"[\d ]+", n):
                odp[n].append(o)
    evergreeny = []
    for n, ob in odp.items():
        tydny_odp = {o["tyden"] for o in ob}
        if len(tydny_odp) >= 2:
            u = [o["uspesnost"] for o in ob if o["uspesnost"] is not None]
            evergreeny.append({"a": Counter(o["a"] for o in ob).most_common(1)[0][0], "pocet": len(tydny_odp),
                               "kat": Counter(o["kat"] for o in ob).most_common(1)[0][0],
                               "uspesnost": round(st.mean(u), 1) if u else None,
                               "priklady": [{"q": o["q"], "datum": o["datum"]} for o in sorted(ob, key=lambda x: x["datum"], reverse=True)[:4]]})
    evergreeny.sort(key=lambda e: (-e["pocet"], e["uspesnost"] or 100))

    # skóre průměrného týmu = součet úspěšností / 100
    skore = []
    for t in tydny:
        u = [o["uspesnost"] for o in vsechny if o["tyden"] == t["tyden"] and o["uspesnost"] is not None]
        if len(u) >= 45:
            skore.append({"tyden": t["tyden"], "datum": t["datum"], "prumer": round(sum(u) / 100, 1)})

    pozice = []
    for c in range(1, 51):
        u = [o["uspesnost"] for o in s_usp if o["c"] == c]
        pozice.append(round(st.mean(u), 1) if u else None)

    # nejtěžší otázky (se známou odpovědí) pro každé téma zvlášť
    nejtezsi = []
    for k in {o["kat"] for o in s_usp}:
        nejtezsi += sorted([o for o in s_usp if o["kat"] == k and o["a"] and o["typ"] == "otevrena"],
                           key=lambda o: o["uspesnost"])[:20]

    vystup = {
        "vytvoreno": tydny[-1]["datum"],
        "tydnu": len(tydny), "otazek": len(vsechny), "od": tydny[0]["datum"], "do": tydny[-1]["datum"],
        "s_uspesnosti": len(s_usp),
        "prumerna_uspesnost": round(st.mean(o["uspesnost"] for o in s_usp), 1) if s_usp else None,
        "kategorie": [dict(x, nazev=KAT_NAZVY.get(x["k"], x["k"])) for x in souhrn("kat")],
        "typy": souhrn("typ"),
        "kola": souhrn("kolo"),
        "pozice": pozice,
        "skore_prumerneho_tymu": skore[-60:],
        "evergreeny": evergreeny[:300],
        "evergreenu_celkem": len(evergreeny),
        "nejtezsi": [{k: o[k] for k in ("q", "a", "uspesnost", "datum", "kat")} for o in nejtezsi],
        "posledni_tyden": [{k: o[k] for k in ("c", "tema", "q", "a", "uspesnost", "kat", "typ")}
                           for o in vsechny if o["tyden"] == tydny[-1]["tyden"]],
    }
    VYSTUP.write_text(json.dumps(vystup, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # semínka pro generování otázek: známá odpověď, ne čistý výběr A–D, seřazeno podle hodnoty pro trénink
    seminka = [o for o in vsechny if o["a"] and o["typ"] not in ("vyber", "prirazeni") and o["kat"] != "aktuality"
               and len(o["a"]) <= 60 and not re.fullmatch(r"[\dA-D\s,.;()-]+", o["a"])]
    for o in seminka:
        u = o["uspesnost"]
        # nejcennější jsou otázky, které zná jen část týmů (20–70 %), a odpovědi, které se opakují
        o["hodnota"] = (1.0 if u is None else max(0.1, 1 - abs(u - 45) / 55)) + 0.5 * (len({x["tyden"] for x in odp.get(norm_odpoved(o["a"]), [])}) - 1)
    seminka.sort(key=lambda o: -o["hodnota"])
    SEMINKA.write_text(json.dumps(seminka, ensure_ascii=False, indent=0), encoding="utf-8")

    print(f"Týdnů {len(tydny)} ({tydny[0]['datum']} – {tydny[-1]['datum']}), otázek {len(vsechny)}, s úspěšností {len(s_usp)}")
    for k in vystup["kategorie"]:
        print(f"  {k['nazev']:<26} {k['podil']*100:5.1f} %   úspěšnost {k['uspesnost']}")
    print("Typy:", [(t["k"], t["pocet"], t["uspesnost"]) for t in vystup["typy"]])
    print("Evergreenů:", len(evergreeny), "| semínek:", len(seminka))


if __name__ == "__main__":
    main()
