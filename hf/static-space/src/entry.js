// Browser app: .xlsx bytes -> Cellprose text (the repo's JS writer) -> token counts against values-only CSV and
// Markdown and the raw file's XML. Nothing is uploaded anywhere; the file is read in this page.
import { Tiktoken } from 'js-tiktoken/lite';
import o200k from 'js-tiktoken/ranks/o200k_base';
import { loadXlsx, dumpsWorkbook } from '../../../js/src/index.js';

const MAX_BYTES = 5 * 1024 * 1024;
const MAX_XML_BYTES = 50 * 1024 * 1024;
const enc = new Tiktoken(o200k);
const count = (t) => enc.encode(t, [], []).length;

// Inflate every XML part of the .xlsx (DecompressionStream is async; loadXlsx is not).
async function unzip(bytes) {
  const b = new Uint8Array(bytes);
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let eocd = -1;
  for (let i = b.length - 22; i >= Math.max(0, b.length - 22 - 65535); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('This is not an .xlsx file (it is not a ZIP archive).');
  const n = dv.getUint16(eocd + 10, true);
  let p = dv.getUint32(eocd + 16, true);
  const dec = new TextDecoder();
  const parts = new Map();
  const jobs = [];
  let declared = 0;
  for (let i = 0; i < n; i++) {
    if (dv.getUint32(p, true) !== 0x02014b50) throw new Error('The ZIP directory of this file is damaged.');
    const method = dv.getUint16(p + 10, true);
    const csize = dv.getUint32(p + 20, true);
    const usize = dv.getUint32(p + 24, true);
    const nameLen = dv.getUint16(p + 28, true);
    const skip = nameLen + dv.getUint16(p + 30, true) + dv.getUint16(p + 32, true);
    const off = dv.getUint32(p + 42, true);
    const name = dec.decode(b.subarray(p + 46, p + 46 + nameLen));
    p += 46 + skip;
    if (!/\.(xml|rels)$/.test(name) || name.startsWith('docProps/')) continue;
    declared += usize;
    if (declared > MAX_XML_BYTES) throw new Error('This workbook expands to more than 50 MB of XML.');
    const start = off + 30 + dv.getUint16(off + 26, true) + dv.getUint16(off + 28, true);
    const raw = b.subarray(start, start + csize);
    if (method === 0) parts.set(name, dec.decode(raw));
    else if (method === 8) {
      jobs.push(new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('deflate-raw')))
        .text().then((t) => parts.set(name, t)));
    } else throw new Error(`Unsupported ZIP compression (method ${method}) in ${name}.`);
  }
  await Promise.all(jobs);
  return { read: (name) => (parts.has(name) ? parts.get(name) : null), parts };
}

// Values-only grids from the workbook model (the cached values as stored in the file), not from the Cellprose text,
// whose formula results are rounded to 6 significant figures. A baseline built from the rounded text would be
// smaller than the CSV a user would really make.
const STRIDE = 16385;
function cellText(c) {
  if (!c || c.v === undefined || c.v === null) return '';
  if (typeof c.v === 'boolean') return c.v ? 'TRUE' : 'FALSE';
  if (typeof c.v === 'number') return Number.isInteger(c.v) ? String(c.v) : String(Number(c.v.toPrecision(10)));
  if (c.t === 'datetime') return String(c.v).replace(/T00:00:00(\.0+)?$/, '');
  return String(c.v);
}

function grids(model) {
  return model.sheets.map((s) => {
    let r1 = 0, c1 = 0;
    for (const [k, c] of s.cells) {
      if (cellText(c) === '') continue;
      r1 = Math.max(r1, Math.floor(k / STRIDE)); c1 = Math.max(c1, k % STRIDE);
    }
    const rows = [];
    for (let r = 1; r <= r1; r++) {
      const row = [];
      for (let c = 1; c <= c1; c++) row.push(cellText(s.cells.get(r * STRIDE + c)));
      rows.push(row);
    }
    return { name: s.name, rows };
  });
}

const toCsv = (g) => g.map(({ name, rows }) => `## ${name}\n` + rows.map((r) => r.map((t) =>
  (/[",\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t)).join(',')).join('\n')).join('\n\n') + '\n';

const toMarkdown = (g) => g.map(({ name, rows }) => {
  if (!rows.length) return `## ${name}\n`;
  const esc = rows.map((r) => r.map((c) => c.replace(/\|/g, '\\|').replace(/\n/g, '<br>')));
  return `## ${name}\n` + ['| ' + esc[0].join(' | ') + ' |', '|' + '---|'.repeat(esc[0].length),
    ...esc.slice(1).map((r) => '| ' + r.join(' | ') + ' |')].join('\n');
}).join('\n\n');

export async function analyse(bytes, fileName) {
  if (bytes.byteLength > MAX_BYTES) throw new Error('File is over 5 MB; use the cellprose package locally.');
  const archive = await unzip(bytes);
  const model = loadXlsx(archive);
  const { text, warnings } = dumpsWorkbook(model, { source: fileName });
  const g = grids(model);
  const xml = [...archive.parts.values()].join('\n');
  const reps = [['Cellprose', text], ['CSV (values only)', toCsv(g)], ['Markdown (values only)', toMarkdown(g)],
    ['Raw .xlsx XML', xml]];
  const base = count(text);
  return {
    text, warnings, bytes: bytes.byteLength,
    rows: reps.map(([name, t]) => { const tokens = count(t); return { name, chars: t.length, tokens,
      vs: name === 'Cellprose' ? '-' : `${(tokens - base) / base >= 0 ? '+' : ''}${(((tokens - base) / base) * 100).toFixed(1)}%` }; }),
  };
}

const $ = (id) => document.getElementById(id);
async function run(file) {
  $('err').textContent = '';
  $('busy').hidden = false;
  try {
    const r = await analyse(await file.arrayBuffer(), file.name);
    $('tbody').innerHTML = r.rows.map((x) => `<tr><td>${x.name}</td><td>${x.chars.toLocaleString()}</td><td>${x.tokens.toLocaleString()}</td><td>${x.vs}</td></tr>`).join('');
    $('size').textContent = `${file.name}: ${r.bytes.toLocaleString()} bytes.`;
    $('out').textContent = r.text;
    $('warn').textContent = r.warnings && r.warnings.length ? 'Notes: ' + r.warnings.join('; ') : '';
    $('result').hidden = false;
    const blob = new Blob([r.text], { type: 'text/markdown' });
    $('dl').href = URL.createObjectURL(blob);
    $('dl').download = file.name.replace(/\.[^.]+$/, '') + '.sheet.md';
  } catch (e) {
    $('result').hidden = true;
    $('err').textContent = `Could not read ${file.name} as a workbook: ${e.message}`;
  } finally { $('busy').hidden = true; }
}
if (typeof document !== 'undefined') {
  $('file').addEventListener('change', (e) => e.target.files[0] && run(e.target.files[0]));
  document.querySelectorAll('[data-example]').forEach((a) => a.addEventListener('click', async (e) => {
    e.preventDefault();
    const name = a.dataset.example;
    const res = await fetch(`examples/${name}.xlsx`);
    run(new File([await res.blob()], `${name}.xlsx`));
  }));
}
