// Archiv otázek Hospodského kvízu z veřejných stránek „Odehrané kvízy“ týmů.
//
//   node kviz/archiv/stahni_archiv.js profily [--stran 1]   # profily týmů z tymy.json → kviz/data/archiv/kvizy_tymu.json
//   node kviz/archiv/stahni_archiv.js otazky [--detail-od 2024-09-01] [--max 400] [--od 2020-01-01] [--pred 2025-01-01]
//                                               # z každého týdne jeden kvíz → kviz/data/archiv/otazky.jsonl
//
// Celá republika hraje v daném týdnu stejnou sadu otázek, stačí tedy jeden tým na týden.
// Web ukazuje začátek znění (~30 znaků), odpověď týmu, body a (po kliknutí) celostátní úspěšnost.
// Běží pomalu a šetrně (pauzy mezi požadavky), je možné ho přerušit a znovu spustit – pokračuje.
// Potřebuje Playwright (Chromium) a přístup na www.hospodskykviz.cz.
"use strict";
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "data", "archiv");
const TYMY = path.join(__dirname, "tymy.json");
const KVIZY = path.join(DIR, "kvizy_tymu.json");
const OTAZKY = path.join(DIR, (process.argv.includes("--vystup") ? process.argv[process.argv.indexOf("--vystup") + 1] : "otazky.jsonl"));
const WEB = "https://www.hospodskykviz.cz";
const PAUZA = 900;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
fs.mkdirSync(DIR, { recursive: true });

const arg = (jmeno, vychozi) => { const i = process.argv.indexOf(jmeno); return i > 0 ? process.argv[i + 1] : vychozi; };

async function prohlizec() {
  const proxy = process.env.https_proxy || process.env.HTTPS_PROXY;
  const b = await chromium.launch(proxy ? { proxy: { server: proxy } } : {});
  const ctx = await b.newContext({ ignoreHTTPSErrors: !!proxy, locale: "cs-CZ" });
  // obrázky, písma a měřicí skripty nepotřebujeme
  await ctx.route("**/*", (r) => (/^(image|font|media)$/.test(r.request().resourceType()) || !r.request().url().includes("hospodskykviz.cz") ? r.abort() : r.continue()));
  return { b, p: await ctx.newPage() };
}

async function nastavMaxNaStranku(p) {
  const sel = 'select[wire\\:model\\.change="perPage"]';
  if (!(await p.$(sel))) return;
  const opts = await p.$$eval(sel + " option", (o) => o.map((x) => x.value));
  await p.selectOption(sel, opts[opts.length - 1]);
  await p.waitForLoadState("networkidle");
  await sleep(PAUZA);
}

// ---------------------------------------------------------------- 1) profily týmů → seznam kvízů
async function profily() {
  const tymy = JSON.parse(fs.readFileSync(TYMY, "utf8")).tymy;
  const vys = fs.existsSync(KVIZY) ? JSON.parse(fs.readFileSync(KVIZY, "utf8")) : {};
  const { b, p } = await prohlizec();
  for (const t of tymy) {
    try {
      await p.goto(`${WEB}/tymy/profil/${t}/detaily`, { waitUntil: "networkidle", timeout: 60000 });
      await nastavMaxNaStranku(p);
      const kvizy = [], videno = new Set();
      const maxStran = parseInt(arg("--stran", "300"), 10);
      const stare = vys[t] || [];
      for (let s = 1; s <= maxStran; s++) {
        const radky = await p.$$eval('a[href*="odehrane-kvizy/"]', (as) => as.map((a) => {
          const td = [...a.closest("tr").querySelectorAll("td")].map((x) => x.innerText.trim());
          return { uuid: a.href.split("/").pop(), poradi: td[0], datum: td[1], podnik: td[2], body: td[3] };
        }));
        let nove = 0;
        for (const r of radky) if (!videno.has(r.uuid)) { videno.add(r.uuid); kvizy.push(r); nove++; }
        const dalsi = await p.$(`a[wire\\:click="gotoPage(${s + 1}, 'page')"]`);
        if (!dalsi || !nove) break;
        await dalsi.click(); await p.waitForLoadState("networkidle"); await sleep(PAUZA);
      }
      // při rychlé aktualizaci (--stran 1) se nové kvízy přidají ke starým
      vys[t] = kvizy.concat(stare.filter((k) => !videno.has(k.uuid)));
      console.error(`${t}: ${vys[t].length} kvízů (nových na stránce ${kvizy.length})`);
      fs.writeFileSync(KVIZY, JSON.stringify(vys, null, 0));
    } catch (e) { console.error(`${t}: chyba ${e.message}`); }
    await sleep(PAUZA);
  }
  await b.close();
}

// ---------------------------------------------------------------- 2) jeden kvíz na týden → otázky
const datum = (s) => { const m = String(s).match(/(\d+)\.\s*(\d+)\.\s*(\d{4})/); return m ? new Date(Date.UTC(+m[3], +m[2] - 1, +m[1])) : null; };
function isoTyden(d) {
  const t = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));
  const den = t.getUTCDay() || 7; t.setUTCDate(t.getUTCDate() + 4 - den);
  const r = t.getUTCFullYear(), zac = new Date(Date.UTC(r, 0, 1));
  return `${r}-W${String(Math.ceil(((t - zac) / 864e5 + 1) / 7)).padStart(2, "0")}`;
}
// speciály (filmové, letní…) nejsou běžný týdenní kvíz
const jeSpecial = (k) => /speci[aá]l|letňák|mistrovstv|mčr|finále|final|pohár|online|firemn/i.test(k.podnik || "");

async function otazky() {
  const kvizyTymu = JSON.parse(fs.readFileSync(KVIZY, "utf8"));
  const hotove = new Set();
  for (const f of fs.readdirSync(DIR).filter((f) => /^otazky.*\.jsonl$/.test(f)))
    for (const l of fs.readFileSync(path.join(DIR, f), "utf8").split("\n")) if (l.trim()) hotove.add(JSON.parse(l).tyden);
  // nejlepší výsledek v týdnu = nejvíc správných odpovědí
  const tydny = {};
  for (const [tym, kvizy] of Object.entries(kvizyTymu)) for (const k of kvizy) {
    const d = datum(k.datum); if (!d || jeSpecial(k)) continue;
    const w = isoTyden(d), body = parseFloat(String(k.body).replace(",", ".")) || 0;
    if (!tydny[w] || body > tydny[w].body) tydny[w] = { ...k, tym, body, tyden: w, iso: d.toISOString().slice(0, 10) };
  }
  const detailOd = arg("--detail-od", "2024-09-01");
  const max = parseInt(arg("--max", "1000"), 10);
  const od = arg("--od", "0000"), pred = arg("--pred", "9999");
  const fronta = Object.values(tydny).filter((k) => !hotove.has(k.tyden) && k.iso >= od && k.iso < pred).sort((a, b) => b.iso.localeCompare(a.iso)).slice(0, max);
  console.error(`Týdnů celkem ${Object.keys(tydny).length}, hotovo ${hotove.size}, ve frontě ${fronta.length}`);
  const { b, p } = await prohlizec();
  for (const k of fronta) {
    try {
      await p.goto(`${WEB}/tymy/odehrane-kvizy/${k.uuid}`, { waitUntil: "networkidle", timeout: 60000 });
      await nastavMaxNaStranku(p);
      const sDetailem = k.iso >= detailOd;
      const radky = [];
      for (let s = 1; s < 10; s++) {
        const tr = await p.$$("table tbody tr");
        for (const r of tr) {
          const td = await r.$$eval("td", (x) => x.map((y) => y.innerText.trim()));
          if (td.length < 4 || !/^\d+\.$/.test(td[0])) continue;
          const spravne = await r.$eval("td:nth-child(3) .answer", (x) => x.className.includes("success")).catch(() => null);
          const radek = { c: parseInt(td[0], 10), q: td[1], odp: td[2], body: parseFloat(td[3].replace(",", ".")), ok: spravne };
          if (sDetailem) {
            const btn = await r.$('button[title="Podrobnosti"]');
            if (btn) {
              await Promise.all([p.waitForResponse((r) => r.url().includes("/livewire/update"), { timeout: 20000 }).catch(() => {}), btn.click()]);
              await sleep(PAUZA * 0.5);
              const txt = await p.evaluate(() => document.querySelector("table").innerText);
              const m = txt.match(/Odpovědi za 1 bod\s+([\d.,]+)\s*%/);
              if (m) radek.uspesnost = parseFloat(m[1].replace(",", "."));
              const pul = txt.match(/Odpovědi za 0[.,]5 bodu\s+([\d.,]+)\s*%/);
              if (pul) radek.pul = parseFloat(pul[1].replace(",", "."));
              await Promise.all([p.waitForResponse((r) => r.url().includes("/livewire/update"), { timeout: 20000 }).catch(() => {}), btn.click().catch(() => {})]);
              await sleep(150);
            }
          }
          if (!radky.some((x) => x.c === radek.c)) radky.push(radek);
        }
        const dalsi = await p.$(`a[wire\\:click="gotoPage(${s + 1}, 'page')"]`);
        if (!dalsi) break;
        await dalsi.click(); await p.waitForLoadState("networkidle"); await sleep(PAUZA);
      }
      const zaznam = { tyden: k.tyden, datum: k.iso, uuid: k.uuid, tym: k.tym, body: k.body, otazky: radky.sort((a, b) => a.c - b.c) };
      fs.appendFileSync(OTAZKY, JSON.stringify(zaznam) + "\n");
      console.error(`${k.tyden} ${k.iso}: ${radky.length} otázek${sDetailem ? " + úspěšnost" : ""}`);
    } catch (e) { console.error(`${k.tyden}: chyba ${e.message}`); }
    await sleep(PAUZA);
  }
  await b.close();
}

(process.argv[2] === "profily" ? profily : otazky)().catch((e) => { console.error(e); process.exit(1); });
