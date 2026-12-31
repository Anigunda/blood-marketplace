// UI formula-engine tests: run against ui/index.html AND the minified
// copy embedded in ui.blood, so a minifier break fails here, not in the
// browser. Usage: node tests/ui_js_test.mjs
import { readFileSync } from "node:fs";
import vm from "node:vm";
import assert from "node:assert";

const root = new URL("..", import.meta.url).pathname;
const sourceHtml = readFileSync(root + "ui/index.html", "utf8");
const uiBlood = readFileSync(root + "ui.blood", "utf8");
const embeddedHtml = uiBlood.slice(uiBlood.indexOf('r##"') + 4, uiBlood.lastIndexOf('"##'));

function loadEngine(html, label) {
  const script = html.match(/<script>([\s\S]*)<\/script>/)[1];
  new vm.Script(script); // full script must at least parse (DOM code included)
  const cut = script.indexOf("let cellEls");
  assert(cut > 0, label + ": grid marker not found");
  const engine = script.slice(0, cut) +
    ";globalThis.__t={recalc,setWorkbook:(w)=>{workbook=w;},getWorkbook:()=>workbook};";
  const ctx = vm.createContext({
    document: { getElementById: () => ({}) },
    console,
  });
  vm.runInContext(engine, ctx, { filename: label });
  return ctx.__t;
}

function sheet(cells) {
  const out = {};
  for (const [addr, raw] of Object.entries(cells)) out[addr] = { raw, value: null, style: {} };
  return { sheets: [{ name: "S", cells: out }] };
}

for (const [label, html] of [["source", sourceHtml], ["embedded-minified", embeddedHtml]]) {
  const t = loadEngine(html, label);
  const val = (addr) => t.getWorkbook().sheets[0].cells[addr].value;

  t.setWorkbook(sheet({
    A1: "2", A2: "3", A3: "=SUM(A1:A2)", A4: "=A3*10",
    B1: '=TITLECASE("  aarav   MEHTA ")',
    B2: '=NORMALIZEPHONE("9876543210")',
    B3: '=CURRENCY("Rs. 1,25,000")',
    B4: '=IF(A1>A2,"big","small")',
    C1: "=SUM(A1:A4)", // includes formula cells A3/A4: memo must be exact
  }));
  t.recalc();
  assert.equal(val("A3"), 5, label);
  assert.equal(val("A4"), 50, label);
  assert.equal(val("B1"), "Aarav Mehta", label);
  assert.equal(val("B2"), "+919876543210", label);
  assert.equal(val("B3"), 125000, label);
  assert.equal(val("B4"), "small", label);
  assert.equal(val("C1"), 60, label);

  // Cumulative chain (grid is 50 rows): B_i = B_{i-1} + 1.
  const cells = { A1: "1", B1: "=A1" };
  for (let r = 2; r <= 49; r++) cells["B" + r] = `=B${r - 1}+1`;
  t.setWorkbook(sheet(cells));
  t.recalc();
  assert.equal(val("B49"), 49, label + " chain");

  // Cycle: error, and fixing it must not serve a cached cycle result.
  t.setWorkbook(sheet({ A1: "=B1", B1: "=A1" }));
  t.recalc();
  assert.equal(val("A1"), "#CYCLE!", label + " cycle");
  t.getWorkbook().sheets[0].cells.B1.raw = "5";
  t.recalc();
  assert.equal(val("A1"), 5, label + " cycle fixed");
  assert.equal(val("B1"), 5, label + " cycle fixed B");

  console.log(label + ": JS formula tests passed");
}
console.log("ALL UI JS TESTS PASSED");
