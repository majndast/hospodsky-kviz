/* Hospodský trénink – logika kvízu. Vše běží v prohlížeči, pokrok se drží v localStorage.
 *
 * Algoritmus výběru:
 *  - témata kvízu se losují s vahou = jak často kategorie padá ve skutečných kvízech (archiv.json)
 *    × jak moc vám nejde (čím horší úspěšnost, tím častěji),
 *  - otázky v tématu: nejdřív ty „k zopakování“ (Leitnerovy krabičky: chyba → zítra, pak 3, 7, 21, 60 dní),
 *    pak nikdy neviděné (přednostně ty, které na skutečném kvízu znalo 20–70 % týmů), nakonec nejdéle neviděné.
 */
(() => {
  "use strict";

  const KATEGORIE = {
    aktuality: "Aktuality z minulého týdne",
    historie: "Historie", zemepis: "Zeměpis", priroda: "Příroda", veda: "Věda a technika",
    sport: "Sport", film: "Film a seriály", hudba: "Hudba", literatura: "Literatura",
    umeni: "Umění a architektura", jidlo: "Jídlo a pití", cesko: "Česko a Slovensko",
    spolecnost: "Společnost a celebrity", hadanky: "Hádanky a slovní hrátky",
  };
  const TYPY = { otevrena: "Otevřená odpověď", vyber: "Výběr z možností A–D", obrazek: "Obrázek / mapa", poslech: "Poslech / video", prirazeni: "Přiřazování" };
  const SAD = 10, NA_SADU = 5;
  const INTERVALY = [0, 1, 3, 7, 21, 60]; // dny podle krabičky
  const DEN = 864e5;
  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  // ------------------------------------------------------------ úložiště (může být nedostupné)
  const uloz = {
    cti(k, v) { try { const x = localStorage.getItem("kviz-" + k); return x ? JSON.parse(x) : v; } catch (e) { return v; } },
    pis(k, v) { try { localStorage.setItem("kviz-" + k, JSON.stringify(v)); } catch (e) {} },
    smaz(k) { try { localStorage.removeItem("kviz-" + k); } catch (e) {} },
  };

  // ------------------------------------------------------------ data
  let banka = [];
  let tydny = [];
  let archiv = null;
  const aktCache = {};

  async function nactiJson(url) {
    const r = await fetch(url, { cache: "no-cache" });
    if (!r.ok) throw new Error(url + ": " + r.status);
    return r.json();
  }
  async function aktuality(tyden) {
    if (!tyden) return null;
    if (!(tyden in aktCache)) {
      try { aktCache[tyden] = await nactiJson(`/aktuality/${tyden}.json`); } catch (e) { aktCache[tyden] = null; }
    }
    return aktCache[tyden];
  }

  // ------------------------------------------------------------ porovnání odpovědí (pravidla HK: stačí příjmení, rod u zvířat…)
  const norm = (s) => String(s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
    .replace(/[„“"'’.,;:!?()\-–—/]/g, " ").replace(/\s+/g, " ").trim();
  const cislo = (s) => { const m = String(s).replace(/\s/g, "").replace(",", ".").match(/-?\d+(\.\d+)?/); return m ? parseFloat(m[0]) : null; };

  function lev(a, b) {
    if (a === b) return 0;
    const d = Array.from({ length: b.length + 1 }, (_, i) => i);
    for (let i = 1; i <= a.length; i++) {
      let prev = d[0]; d[0] = i;
      for (let j = 1; j <= b.length; j++) {
        const t = d[j];
        d[j] = Math.min(d[j] + 1, d[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
        prev = t;
      }
    }
    return d[b.length];
  }
  const podobne = (x, y) => {
    if (x === y) return true;
    const n = Math.max(x.length, y.length);
    const lim = n >= 10 ? 2 : n >= 5 ? 1 : 0;
    return lim > 0 && lev(x, y) <= lim;
  };

  function jeSpravne(odpoved, o) {
    if (o.moznosti) return String(odpoved || "").trim().toUpperCase() === String(o.a).trim().toUpperCase().charAt(0);
    const u = norm(odpoved);
    if (!u) return false;
    if (/^[\d\s.,]+\s*(%|°|°c|km\/s|km|m|kč)?$/i.test(String(o.a).trim()) && /\d/.test(u)) return cislo(odpoved) === cislo(o.a);
    for (const v of [o.a, ...(o.alt || [])]) {
      const n = norm(v);
      if (!n) continue;
      if (podobne(u, n)) return true;
      const slova = n.split(" ");
      if (slova.length > 1 && u.length >= 4 && podobne(u, slova[slova.length - 1])) return true;
      const us = u.split(" ");
      if (us.length >= 2 && us.every((w) => slova.some((s) => podobne(w, s) || (w.length >= 4 && s.startsWith(w.slice(0, -1)))))) return true;
    }
    return false;
  }

  // ------------------------------------------------------------ paměť otázek (Leitner)
  const zamichej = (a) => { a = a.slice(); for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };

  function priorita(o, v, ted) {
    const z = v[o.id];
    if (!z) {
      // neviděné: nejdřív středně těžké (na skutečném kvízu je znalo 20–70 % týmů)
      const u = o.uspesnost;
      return 1000 + (u == null ? 30 : Math.abs(u - 45)) + Math.random() * 25;
    }
    const box = z.box ?? (z.ok ? 2 : 0);
    const splatne = z.t + INTERVALY[Math.min(box, INTERVALY.length - 1)] * DEN;
    if (splatne <= ted) return box * 10 + Math.random(); // k zopakování: nejnižší krabičky první
    return 5000 + (splatne - ted) / DEN; // ještě nesplatné: co nejdéle neviděné
  }
  function vyber(otazky, n) {
    const v = uloz.cti("videno", {}), ted = Date.now();
    return otazky.map((o) => [priorita(o, v, ted), o]).sort((a, b) => a[0] - b[0]).slice(0, n).map((x) => x[1]);
  }
  function zaznamenej(o, ok) {
    const v = uloz.cti("videno", {});
    const z = v[o.id] || { box: 0 };
    const box = ok ? Math.min((z.box ?? 0) + 1, INTERVALY.length - 1) : 0;
    v[o.id] = { ok, box, t: Date.now(), kat: o.kat };
    uloz.pis("videno", v);
    const chyby = uloz.cti("chyby", {});
    if (ok) delete chyby[o.id]; else chyby[o.id] = o;
    uloz.pis("chyby", chyby);
  }

  // ------------------------------------------------------------ váhy kategorií
  function uspesnostKategorii() {
    const vys = {};
    for (const h of uloz.cti("historie", [])) for (const [k, [ok, n]] of Object.entries(h.kat)) { vys[k] = vys[k] || [0, 0]; vys[k][0] += ok; vys[k][1] += n; }
    return vys;
  }
  function podilVArchivu(k) {
    const a = archiv && archiv.kategorie.find((x) => x.k === k);
    return a ? Math.max(a.podil, 0.02) : 1 / 12;
  }
  function vahaKategorie(k, usp) {
    const [ok, n] = usp[k] || [0, 0];
    const slabost = n >= 5 ? 1.5 - ok / n : 1; // 0,5 (vše správně) … 1,5 (nic)
    return podilVArchivu(k) * slabost;
  }
  function losujKategorie(pocet) {
    const usp = uspesnostKategorii();
    let kandidati = Object.keys(KATEGORIE).filter((k) => k !== "aktuality" && banka.filter((o) => o.kat === k).length >= NA_SADU);
    const vys = [];
    while (vys.length < pocet && kandidati.length) {
      const vahy = kandidati.map((k) => vahaKategorie(k, usp));
      let r = Math.random() * vahy.reduce((a, b) => a + b, 0), i = 0;
      while (r > vahy[i] && i < vahy.length - 1) { r -= vahy[i]; i++; }
      vys.push(kandidati[i]);
      kandidati = kandidati.filter((_, j) => j !== i);
    }
    return vys;
  }

  // ------------------------------------------------------------ stav hry
  let hra = null;
  let casovac = null;

  async function sestavKviz(typ, kat) {
    const akt = await aktuality($("tyden").value);
    const sady = [];
    if ((typ === "plny" || typ === "aktuality") && akt && akt.otazky.length) {
      const vybrane = typ === "aktuality" ? akt.otazky : vyber(akt.otazky, NA_SADU);
      for (let i = 0; i < vybrane.length; i += NA_SADU) {
        sady.push({ kat: "aktuality", otazky: vybrane.slice(i, i + NA_SADU),
          pozn: akt.zpusob === "titulky" ? "Aktuality jsou poskládané z titulků – doplňte chybějící slovo." : "" });
      }
    }
    if (typ === "plny") {
      for (const k of losujKategorie(SAD - sady.length)) sady.push({ kat: k, otazky: vyber(banka.filter((o) => o.kat === k), NA_SADU) });
      if (!akt && sady[0]) sady[0].pozn = "Aktuality za vybraný týden zatím nejsou, místo nich je téma navíc.";
    } else if (typ === "kategorie") {
      const vybrane = vyber(banka.filter((o) => o.kat === kat), NA_SADU * 4);
      for (let i = 0; i < vybrane.length; i += NA_SADU) sady.push({ kat, otazky: vybrane.slice(i, i + NA_SADU) });
    } else if (typ === "chyby") {
      const v = uloz.cti("videno", {}), ted = Date.now();
      const chyby = Object.values(uloz.cti("chyby", {})).sort((a, b) => priorita(a, v, ted) - priorita(b, v, ted)).slice(0, 50);
      for (let i = 0; i < chyby.length; i += NA_SADU) sady.push({ kat: "chyby", otazky: chyby.slice(i, i + NA_SADU) });
    } else if (typ === "tezke") {
      const tezke = vyber(banka.filter((o) => o.uspesnost != null && o.uspesnost < 45), 50);
      for (let i = 0; i < tezke.length; i += NA_SADU) sady.push({ kat: "tezke", otazky: tezke.slice(i, i + NA_SADU) });
    }
    return sady.filter((s) => s.otazky.length);
  }

  async function zacni(typ, kat) {
    const sady = await sestavKviz(typ, kat);
    if (!sady.length) { alert(typ === "aktuality" ? "Aktuality za tento týden zatím nejsou." : "Nejsou k dispozici žádné otázky."); return; }
    hra = { typ, kat, sady, i: 0, zacatek: Date.now() };
    ukaz("hra");
    vykresliSadu();
  }

  function ukaz(id) {
    for (const s of ["uvod", "hra", "vysledek"]) $(s).hidden = s !== id;
    window.scrollTo({ top: 0 });
  }

  const nazevKat = (k) => (k === "mix" ? "mix / napříč obory" : KATEGORIE[k] || k);
  const nazevSady = (s) => ({ chyby: "Opakování chyb", tezke: "Těžké otázky z archivu" })[s.kat] || KATEGORIE[s.kat];
  const body = () => hra.sady.reduce((n, s) => n + (s.hodnoceni ? s.hodnoceni.filter(Boolean).length : 0), 0);
  const odehrano = () => hra.sady.reduce((n, s) => n + (s.hodnoceni ? s.otazky.length : 0), 0);
  const ukazSkore = () => { $("skore").textContent = `${body()} / ${odehrano()} b.`; };

  function vykresliSadu() {
    const s = hra.sady[hra.i];
    $("sada-cislo").textContent = `Sada ${hra.i + 1} z ${hra.sady.length}`;
    $("sada-tema").textContent = nazevSady(s);
    ukazSkore();
    $("sada-pozn").textContent = s.pozn || "";
    $("sada-pozn").hidden = !s.pozn;
    const postup = $("postup");
    postup.style.setProperty("--n", hra.sady.length);
    postup.innerHTML = hra.sady.map((x, i) => `<i class="${i < hra.i ? "hotovo" : i === hra.i ? "ted" : ""}"></i>`).join("");

    const ol = $("otazky");
    ol.innerHTML = "";
    s.otazky.forEach((o, i) => {
      const li = el("li", "kz-otazka");
      li.append(el("p", "text", o.q));
      if (o.moznosti) {
        const fs = el("fieldset", "kz-moznosti");
        fs.append(el("legend", "kz-sr", "Možnosti"));
        o.moznosti.forEach((m, j) => {
          const pis = "ABCD"[j];
          const lab = el("label", "kz-moznost");
          const r = document.createElement("input");
          r.type = "radio"; r.name = "o" + i; r.value = pis;
          lab.append(r, el("b", null, pis), el("span", null, m));
          fs.append(lab);
        });
        li.append(fs);
      } else {
        const inp = document.createElement("input");
        inp.type = "text"; inp.name = "o" + i; inp.className = "kz-pole";
        inp.setAttribute("aria-label", "Odpověď na otázku " + (i + 1));
        inp.setAttribute("enterkeyhint", i === s.otazky.length - 1 ? "done" : "next");
        inp.addEventListener("keydown", (e) => {
          if (e.key !== "Enter" || i === s.otazky.length - 1) return;
          e.preventDefault();
          const dalsi = ol.children[i + 1].querySelector("input");
          if (dalsi) dalsi.focus();
        });
        li.append(inp);
      }
      ol.append(li);
    });
    $("b-odevzdat").hidden = false;
    $("b-dalsi").hidden = true;
    spustCasovac();
    const prvni = ol.querySelector("input.kz-pole");
    if (prvni && window.matchMedia("(hover: hover)").matches) prvni.focus();
  }

  function spustCasovac() {
    clearInterval(casovac);
    const limit = parseInt($("casovac").value, 10);
    const c = $("cas");
    if (!limit) { c.hidden = true; return; }
    const konec = Date.now() + limit * 1000;
    c.hidden = false;
    const tik = () => {
      const zbyva = Math.max(0, Math.round((konec - Date.now()) / 1000));
      c.textContent = `${Math.floor(zbyva / 60)}:${String(zbyva % 60).padStart(2, "0")}`;
      c.classList.toggle("dochazi", zbyva <= 20);
      if (zbyva === 0) { clearInterval(casovac); odevzdej(); }
    };
    tik();
    casovac = setInterval(tik, 500);
  }

  function odevzdej(e) {
    if (e) e.preventDefault();
    const s = hra.sady[hra.i];
    if (s.hodnoceni) return;
    clearInterval(casovac);
    $("cas").hidden = true;
    s.odpovedi = [...$("otazky").children].map((li, i) => {
      const r = li.querySelector(`input[name="o${i}"]:checked`) || li.querySelector("input.kz-pole");
      return r ? r.value.trim() : "";
    });
    s.hodnoceni = s.otazky.map((o, i) => jeSpravne(s.odpovedi[i], o));
    s.otazky.forEach((o, i) => zaznamenej(o, s.hodnoceni[i]));
    vykresliHodnoceni();
    $("b-odevzdat").hidden = true;
    $("b-dalsi").hidden = false;
    $("b-dalsi").textContent = hra.i < hra.sady.length - 1 ? "Další sada" : "Výsledky";
    $("b-dalsi").focus({ preventScroll: true });
  }

  function textOdpovedi(o) {
    if (!o.moznosti) return o.a;
    const i = "ABCD".indexOf(String(o.a).trim().toUpperCase().charAt(0));
    return i >= 0 ? `${"ABCD"[i]}) ${o.moznosti[i]}` : o.a;
  }

  function vykresliHodnoceni() {
    const s = hra.sady[hra.i];
    [...$("otazky").children].forEach((li, i) => {
      const o = s.otazky[i], ok = s.hodnoceni[i], tvoje = s.odpovedi[i];
      li.className = "kz-otazka " + (ok ? "ok" : "spatne");
      li.querySelectorAll("input.kz-pole, .kz-moznosti, .vyhodnoceni").forEach((x) => x.remove());
      const box = el("div", "vyhodnoceni");
      const ver = el("div", "kz-verdikt");
      ver.append(el("span", "kz-znamka", ok ? "✓ 1 bod" : "✗ 0 bodů"), el("span", "kz-spravne", textOdpovedi(o)));
      const prep = el("button", "kz-prepnout", ok ? "Uznat jako špatně" : "Uznat jako správně");
      prep.type = "button";
      prep.addEventListener("click", () => {
        s.hodnoceni[i] = !s.hodnoceni[i];
        zaznamenej(o, s.hodnoceni[i]);
        vykresliHodnoceni();
      });
      ver.append(prep);
      box.append(ver);
      const tv = el("div", "kz-tvoje");
      if (!tvoje) tv.textContent = "Bez odpovědi";
      else if (ok) tv.textContent = "Vaše odpověď: " + (o.moznosti ? textOdpovedi({ ...o, a: tvoje }) : tvoje);
      else { tv.append("Vaše odpověď: "); tv.append(el("s", null, o.moznosti ? textOdpovedi({ ...o, a: tvoje }) : tvoje)); }
      box.append(tv);
      if (o.uspesnost != null) {
        const u = el("div", "kz-celostatni");
        const pr = el("span", "stopa"); const pi = el("i"); pi.style.width = Math.round(o.uspesnost) + "%"; pr.append(pi);
        u.append(pr, el("span", null, `Na skutečném kvízu to vědělo ${String(Math.round(o.uspesnost))} % týmů`));
        box.append(u);
      }
      if (o.info || o.odkaz) {
        const inf = el("p", "kz-info");
        if (o.info) inf.append(o.info + " ");
        if (o.odkaz && /^https?:\/\//.test(o.odkaz)) {
          const a = el("a", null, "Zpráva →"); a.href = o.odkaz; a.target = "_blank"; a.rel = "noopener";
          inf.append(a);
        }
        box.append(inf);
      }
      li.append(box);
    });
    ukazSkore();
  }

  function dalsi() {
    if (hra.i < hra.sady.length - 1) { hra.i++; vykresliSadu(); window.scrollTo({ top: 0 }); }
    else konec();
  }

  function konec() {
    clearInterval(casovac);
    const hotove = hra.sady.filter((s) => s.hodnoceni);
    if (!hotove.length) { ukaz("uvod"); vykresliUvod(); return; }
    const kat = {};
    for (const s of hotove) s.otazky.forEach((o, i) => {
      const k = o.kat || s.kat;
      kat[k] = kat[k] || [0, 0];
      kat[k][0] += s.hodnoceni[i] ? 1 : 0; kat[k][1]++;
    });
    const hist = uloz.cti("historie", []);
    hist.push({ t: Date.now(), typ: hra.typ, body: body(), max: odehrano(), kat });
    uloz.pis("historie", hist.slice(-300));

    const b = body(), m = odehrano(), pct = m ? b / m : 0;
    $("v-body").textContent = b;
    $("v-max").textContent = `/ ${m}`;
    const prumer = archiv && archiv.prumerna_uspesnost ? archiv.prumerna_uspesnost / 100 : null;
    let komentar =
      pct >= 0.8 ? "Tohle by bralo bednu. Pivo na účet podniku." :
      pct >= 0.6 ? "Solidní výkon, s takovým skóre se hraje o medaile." :
      pct >= 0.4 ? "Střed tabulky. Zbývá dotrénovat slabší témata." :
      "Chce to ještě pár tréninků – nejlépe začít opakováním chyb.";
    if (prumer && m >= 20) komentar += ` Průměrný tým na skutečném kvízu má ${Math.round(prumer * 100)} % otázek správně, vy ${Math.round(pct * 100)} %.`;
    $("v-komentar").textContent = komentar;
    $("v-sady").innerHTML = "";
    hotove.forEach((s, i) => {
      const r = el("div", "radek");
      r.append(el("span", "kz-tlumene num", i + 1), el("span", null, nazevSady(s)));
      const t = el("span", "tecky");
      t.innerHTML = s.hodnoceni.map((ok) => `<i class="${ok ? "ok" : ""}"></i>`).join("");
      const prava = el("span", "prava"); prava.append(t, el("b", null, s.hodnoceni.filter(Boolean).length));
      r.append(prava);
      $("v-sady").append(r);
    });
    ukaz("vysledek");
  }

  // ------------------------------------------------------------ úvodní obrazovka
  function pruh(nazev, podil, popis, slabe) {
    const r = el("div", "kz-pruh" + (slabe ? " slabe" : ""));
    const stopa = el("span", "stopa"); const i = el("i"); i.style.width = Math.round(Math.max(0, Math.min(1, podil)) * 100) + "%"; stopa.append(i);
    r.append(el("span", null, nazev), stopa, el("span", "num", popis));
    return r;
  }

  function vykresliUvod() {
    const v = uloz.cti("videno", {}), ted = Date.now();
    const kat = $("kategorie");
    kat.innerHTML = "";
    for (const [k, nazev] of Object.entries(KATEGORIE)) {
      if (k === "aktuality") continue;
      const vsech = banka.filter((o) => o.kat === k);
      if (vsech.length < NA_SADU) continue;
      const videno = vsech.filter((o) => v[o.id]).length;
      const b = el("button", "kz-btn kz-kat");
      b.type = "button";
      const nazevEl = el("span", null, nazev);
      const ak = archiv && archiv.kategorie.find((x) => x.k === k);
      if (ak) nazevEl.append(el("small", "kz-kat-info", `${Math.max(1, Math.round(ak.podil * 100))} % kvízu · ${Math.round(ak.uspesnost)} % zná`));
      b.append(nazevEl, el("small", "num", `${videno}/${vsech.length}`));
      b.title = `Prošli jste ${videno} z ${vsech.length} otázek`;
      b.addEventListener("click", () => zacni("kategorie", k));
      kat.append(b);
    }
    $("kategorie-pozn").hidden = !archiv;
    const tezkych = banka.filter((o) => o.uspesnost != null && o.uspesnost < 45).length;
    $("b-tezke").hidden = tezkych < NA_SADU;

    const chyby = uloz.cti("chyby", {});
    const kZopakovani = Object.values(chyby).filter((o) => priorita(o, v, ted) < 1000).length;
    $("b-chyby").hidden = !Object.keys(chyby).length;
    $("pocet-chyb").textContent = kZopakovani || Object.keys(chyby).length;

    const hist = uloz.cti("historie", []);
    $("blok-stat").hidden = !hist.length;
    if (!hist.length) return;
    const usp = uspesnostKategorii();
    const celkem = Object.values(usp).reduce((a, [ok, n]) => [a[0] + ok, a[1] + n], [0, 0]);
    const plne = hist.filter((h) => h.typ === "plny" && h.max >= 40);
    const cisla = [
      ["Odehraných kol", hist.length],
      ["Úspěšnost", celkem[1] ? Math.round(100 * celkem[0] / celkem[1]) + " %" : "–"],
      ["Nejlepší kvíz", plne.length ? Math.max(...plne.map((h) => Math.round(h.body * 50 / h.max))) + " / 50" : "–"],
      ["K zopakování", kZopakovani],
    ];
    $("cisla").innerHTML = "";
    for (const [dt, dd] of cisla) { const d = el("div"); d.append(el("dt", null, dt), el("dd", null, dd)); $("cisla").append(d); }

    // odhad skóre na skutečném kvízu: úspěšnost v kategoriích vážená jejich četností v archivu
    const odhad = $("odhad");
    if (archiv && celkem[1] >= 30) {
      let sum = 0, vaha = 0;
      for (const k of archiv.kategorie) {
        const [ok, n] = usp[k.k] || [0, 0];
        const p = n >= 3 ? ok / n : celkem[0] / celkem[1];
        sum += k.podil * p; vaha += k.podil;
      }
      const vy = Math.round(50 * sum / vaha), prumer = Math.round(50 * (archiv.prumerna_uspesnost || 0) / 100);
      odhad.hidden = false;
      odhad.innerHTML = "";
      odhad.append(el("span", "kz-stitek", "Odhad na skutečném kvízu"),
        el("strong", "num", `${vy} / 50`),
        el("span", "kz-tlumene", prumer ? `průměrný tým v republice: ${prumer} / 50` : ""));
    } else odhad.hidden = true;

    const pruhy = $("pruhy");
    pruhy.innerHTML = "";
    Object.entries(usp).filter(([k]) => KATEGORIE[k]).map(([k, [ok, n]]) => [k, ok / n, ok, n])
      .sort((a, b) => a[1] - b[1]).forEach(([k, p, ok, n]) => pruhy.append(pruh(KATEGORIE[k], p, `${ok}/${n}`, p < 0.5)));
  }

  function vykresliArchiv() {
    if (!archiv || !archiv.tydnu) return;
    const f = (d) => { const [r, m, dd] = d.split("-"); return `${+dd}. ${+m}. ${r}`; };
    $("blok-archiv").hidden = false;
    $("archiv-obdobi").textContent = `${f(archiv.od)} – ${f(archiv.do)}`;
    const info = $("archiv-info");
    info.hidden = false;
    info.textContent = `Postaveno na rozboru ${archiv.otazek.toLocaleString("cs")} otázek z ${archiv.tydnu} skutečných kvízů.`;
    const c = $("archiv-cisla"); c.innerHTML = "";
    for (const [dt, dd] of [["Kvízů v archivu", archiv.tydnu], ["Otázek", archiv.otazek.toLocaleString("cs")],
      ["Průměrný tým", archiv.prumerna_uspesnost ? Math.round(archiv.prumerna_uspesnost / 2) + " / 50" : "–"],
      ["Opakujících se odpovědí", (archiv.evergreenu_celkem || archiv.evergreeny.length).toLocaleString("cs")]]) { const d = el("div"); d.append(el("dt", null, dt), el("dd", null, dd)); c.append(d); }

    const maxPodil = Math.max(...archiv.kategorie.map((k) => k.podil));
    const ak = $("archiv-kat"); ak.innerHTML = "";
    archiv.kategorie.filter((k) => k.k !== "mix").forEach((k) => ak.append(
      pruh(k.nazev, k.podil / maxPodil, `${(k.podil * 100).toFixed(0)} %${k.uspesnost != null ? " · " + Math.round(k.uspesnost) + " % zná" : ""}`, k.uspesnost != null && k.uspesnost < 55)));
    const at = $("archiv-typy"); at.innerHTML = "";
    archiv.typy.forEach((t) => at.append(pruh(TYPY[t.k] || t.k, t.podil, `${(t.podil * 100).toFixed(0)} %${t.uspesnost != null ? " · " + Math.round(t.uspesnost) + " % zná" : ""}`)));

    const poz = $("archiv-pozice"); poz.innerHTML = "";
    poz.setAttribute("aria-label", "Průměrná úspěšnost otázek 1 až 50");
    archiv.pozice.forEach((u, i) => {
      const s = el("span"); s.style.height = (u || 0) + "%";
      s.title = `Otázka ${i + 1}: ${u == null ? "?" : Math.round(u) + " % týmů"}`;
      if (i % 10 === 0) s.className = "novy";
      poz.append(s);
    });

    const selT = $("archiv-tema");
    archiv.kategorie.filter((k) => k.k !== "aktuality").forEach((k) => selT.append(new Option(k.nazev, k.k)));
    const evg = $("evergreeny");
    $("pocet-evergreenu").textContent = (archiv.evergreenu_celkem || archiv.evergreeny.length).toLocaleString("cs");
    const kresliEvg = (filtr) => {
      evg.innerHTML = "";
      const nf = norm(filtr || "");
      const t = selT.value;
      archiv.evergreeny.filter((e) => (!t || e.kat === t) && (!nf || norm(e.a).includes(nf) || e.priklady.some((p) => norm(p.q).includes(nf)))).slice(0, 80).forEach((e) => {
        const li = el("li");
        const h = el("div", "kz-radek");
        h.append(el("b", null, e.a), el("span", "kz-tlumene", `${e.pocet}× · ${nazevKat(e.kat)}${e.uspesnost != null ? " · " + Math.round(e.uspesnost) + " % zná" : ""}`));
        li.append(h, el("small", null, e.priklady.map((p) => p.q).join("  ·  ")));
        evg.append(li);
      });
    };
    const radek = (o) => {
      const li = el("li");
      li.append(el("span", "q", o.q), el("b", null, o.a || "—"), el("span", "kz-tlumene num", o.uspesnost != null ? Math.round(o.uspesnost) + " %" : ""));
      return li;
    };
    const kresliNejtezsi = () => {
      const ol = $("nejtezsi"), t = selT.value;
      ol.innerHTML = "";
      (archiv.nejtezsi || []).filter((o) => !t || o.kat === t).sort((a, b) => a.uspesnost - b.uspesnost).slice(0, 40).forEach((o) => ol.append(radek(o)));
    };
    // poslední skutečný kvíz po tématech (5 otázek = 1 téma), obor tématu = převažující zařazení
    const pk = $("posledni-kviz");
    pk.innerHTML = "";
    const temata = {};
    for (const o of archiv.posledni_tyden || []) (temata[o.tema] = temata[o.tema] || []).push(o);
    Object.entries(temata).forEach(([n, ot]) => {
      const kc = {}; ot.forEach((o) => { kc[o.kat] = (kc[o.kat] || 0) + 1; });
      const k = Object.entries(kc).sort((a, b) => b[1] - a[1])[0][0];
      const u = ot.filter((o) => o.uspesnost != null);
      const h = el("li", "kz-tema-hlava");
      h.append(el("b", null, `${n}. téma · ${nazevKat(k)}`), el("span", "kz-tlumene num", u.length ? Math.round(u.reduce((a, o) => a + o.uspesnost, 0) / u.length) + " %" : ""));
      pk.append(h);
      ot.forEach((o) => pk.append(radek(o)));
    });
    const prekresli = () => { kresliEvg($("hledat-evergreeny").value); kresliNejtezsi(); };
    kresliEvg("");
    kresliNejtezsi();
    $("hledat-evergreeny").addEventListener("input", (e) => kresliEvg(e.target.value));
    selT.addEventListener("change", prekresli);
  }

  let zobrazitZprav = 15;
  async function vykresliZpravy() {
    const akt = await aktuality($("tyden").value);
    const blok = $("blok-zpravy");
    if (!akt || !akt.prehled || !akt.prehled.length) { blok.hidden = true; return; }
    blok.hidden = false;
    const fmt = (d) => { const x = new Date(d); return `${x.getDate()}. ${x.getMonth() + 1}.`; };
    $("zpravy-obdobi").textContent = `${fmt(akt.od)} – ${fmt(akt.do)}`;
    const ol = $("zpravy");
    ol.innerHTML = "";
    akt.prehled.slice(0, zobrazitZprav).forEach((z) => {
      const li = el("li");
      const t = el("time", null, fmt(z.cas)); t.dateTime = z.cas;
      const div = el("div");
      const a = el(/^https?:\/\//.test(z.odkaz || "") ? "a" : "span", null, z.titulek);
      if (a.tagName === "A") { a.href = z.odkaz; a.target = "_blank"; a.rel = "noopener"; }
      div.append(a, el("small", null, z.zdroj));
      li.append(t, div);
      ol.append(li);
    });
    $("b-vic-zprav").hidden = akt.prehled.length <= zobrazitZprav;
  }

  function nazevTydne(t) {
    if (!t.od) return t.tyden;
    const f = (d) => { const [, m, dd] = d.split("-"); return `${+dd}. ${+m}.`; };
    return `${f(t.od)} – ${f(t.do)} ${t.od.slice(0, 4)}`;
  }

  // ------------------------------------------------------------ start
  async function init() {
    const ulozenyCas = uloz.cti("casovac", null);
    if (ulozenyCas !== null) $("casovac").value = ulozenyCas;
    $("casovac").addEventListener("change", () => uloz.pis("casovac", $("casovac").value));

    const [b, idx, arch] = await Promise.all([
      nactiJson("/otazky.json").catch(() => ({ otazky: [] })),
      nactiJson("/aktuality/index.json").catch(() => ({ tydny: [] })),
      nactiJson("/archiv.json").catch(() => null),
    ]);
    banka = b.otazky || [];
    tydny = idx.tydny || [];
    archiv = arch;
    const sel = $("tyden");
    if (!tydny.length) {
      sel.append(new Option("zatím žádné", ""));
      sel.disabled = true;
      $("b-aktuality").disabled = true;
    }
    for (const t of tydny) sel.append(new Option(nazevTydne(t) + (t.pocet ? ` · ${t.pocet} ot.` : ""), t.tyden));
    sel.addEventListener("change", () => { zobrazitZprav = 15; vykresliZpravy(); });

    $("b-novy").addEventListener("click", () => zacni("plny"));
    $("b-aktuality").addEventListener("click", () => zacni("aktuality"));
    $("b-chyby").addEventListener("click", () => zacni("chyby"));
    $("b-tezke").addEventListener("click", () => zacni("tezke"));
    $("arch").addEventListener("submit", odevzdej);
    $("b-dalsi").addEventListener("click", dalsi);
    $("b-konec").addEventListener("click", () => { if (confirm("Ukončit kvíz a zobrazit dosavadní výsledek?")) konec(); });
    $("b-znovu").addEventListener("click", () => zacni(hra && hra.typ !== "chyby" ? hra.typ : "plny", hra && hra.kat));
    $("b-domu").addEventListener("click", () => { ukaz("uvod"); vykresliUvod(); });
    $("b-vic-zprav").addEventListener("click", () => { zobrazitZprav += 30; vykresliZpravy(); });
    $("b-smazat").addEventListener("click", () => {
      if (!confirm("Opravdu smazat statistiky a historii otázek?")) return;
      ["historie", "videno", "chyby"].forEach(uloz.smaz);
      vykresliUvod();
    });

    vykresliUvod();
    vykresliArchiv();
    vykresliZpravy();
  }

  window.__kviz = { jeSpravne, priorita, losujKategorie }; // pro testy
  init();
})();
