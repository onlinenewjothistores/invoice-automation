// What src/pdf_extractor.py gets from pdfplumber (words, text, ruled tables), rebuilt on MuPDF's WASM build.
import * as mupdf from "mupdf";

const TOL = 3; // pdfplumber's default x/y, snap, join and intersection tolerance (points)

function readChars(page) {
  const chars = [];
  page.toStructuredText("preserve-whitespace").walk({
    onChar(c, origin, _font, size, quad) {
      const x = [quad[0], quad[2], quad[4], quad[6]];
      const top = origin[1] - size * 0.8;
      chars.push({ c, x0: Math.min(...x), x1: Math.max(...x), top, mid: top + size / 2 });
    },
  });
  return chars;
}

/** Items whose values are within `tol` of the previous one belong to the same group. */
function cluster(items, key, tol = TOL) {
  const groups = [];
  let last;
  for (const item of [...items].sort((a, b) => key(a) - key(b))) {
    if (!groups.length || key(item) - last > tol) groups.push([]);
    groups.at(-1).push(item);
    last = key(item);
  }
  return groups;
}

export function words(chars) {
  const out = [];
  for (const line of cluster(chars, (ch) => ch.top)) {
    let word = null;
    for (const ch of line.sort((a, b) => a.x0 - b.x0)) {
      if (/\s/.test(ch.c)) { word = null; continue; }
      if (word && (ch.x0 > word.x1 + TOL || Math.abs(ch.top - word.top) > TOL)) word = null;
      if (!word) out.push((word = { text: "", x0: ch.x0, x1: ch.x1, top: ch.top }));
      word.text += ch.c;
      word.x1 = Math.max(word.x1, ch.x1);
    }
  }
  return out;
}

export const textOf = (chars) =>
  cluster(words(chars), (w) => w.top)
    .map((line) => line.sort((a, b) => a.x0 - b.x0).map((w) => w.text).join(" "))
    .join("\n");

// ---------------------------------------------------------------- ruling lines
function readEdges(page) {
  const h = [], v = [];
  const segment = ([x0, y0], [x1, y1]) => {
    if (Math.abs(y0 - y1) < 0.5) h.push({ pos: y0, from: Math.min(x0, x1), to: Math.max(x0, x1) });
    else if (Math.abs(x0 - x1) < 0.5) v.push({ pos: x0, from: Math.min(y0, y1), to: Math.max(y0, y1) });
  };
  const collect = (path, m) => {
    const at = (x, y) => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];
    let start, current;
    path.walk({
      moveTo(x, y) { start = current = at(x, y); },
      lineTo(x, y) { const next = at(x, y); segment(current, next); current = next; },
      curveTo(_a, _b, _c, _d, x, y) { current = at(x, y); },
      closePath() { if (current && start) { segment(current, start); current = start; } },
    });
  };
  const device = new mupdf.Device({
    fillPath: (path, _evenOdd, ctm) => collect(path, ctm),
    strokePath: (path, _stroke, ctm) => collect(path, ctm),
  });
  page.run(device, mupdf.Matrix.identity);
  device.close();
  return { h, v };
}

/** Snap nearly-aligned edges to one position, then join the pieces that touch or overlap. */
function mergeEdges(edges) {
  const out = [];
  for (const group of cluster(edges, (e) => e.pos)) {
    const pos = group.reduce((sum, e) => sum + e.pos, 0) / group.length;
    let joined = null;
    for (const e of group.sort((a, b) => a.from - b.from)) {
      if (joined && e.from <= joined.to + TOL) joined.to = Math.max(joined.to, e.to);
      else out.push((joined = { pos, from: e.from, to: e.to }));
    }
  }
  return out.filter((e) => e.to - e.from >= TOL);
}

function findCells({ h, v }) {
  const points = new Map(); // "x|y" -> the edges crossing there
  for (const ve of v) {
    for (const he of h) {
      if (ve.from <= he.pos + TOL && ve.to >= he.pos - TOL && ve.pos >= he.from - TOL && ve.pos <= he.to + TOL) {
        const key = `${ve.pos}|${he.pos}`;
        const p = points.get(key) ?? { x: ve.pos, y: he.pos, h: new Set(), v: new Set() };
        p.h.add(he);
        p.v.add(ve);
        points.set(key, p);
      }
    }
  }
  const sorted = [...points.values()].sort((a, b) => a.x - b.x || a.y - b.y);
  const shares = (a, b, dir) => [...a[dir]].some((e) => b[dir].has(e));
  const cells = [];
  for (const p of sorted) {
    const below = sorted.filter((q) => q.x === p.x && q.y > p.y);
    const right = sorted.filter((q) => q.y === p.y && q.x > p.x);
    search: for (const b of below) {
      if (!shares(p, b, "v")) continue;
      for (const r of right) {
        if (!shares(p, r, "h")) continue;
        const corner = points.get(`${r.x}|${b.y}`);
        if (corner && shares(corner, r, "v") && shares(corner, b, "h")) {
          cells.push({ x0: p.x, top: p.y, x1: r.x, bottom: b.y });
          break search;
        }
      }
    }
  }
  return cells;
}

/** Cells that share a corner form one table. */
function groupTables(cells) {
  const corners = (c) => [`${c.x0}|${c.top}`, `${c.x1}|${c.top}`, `${c.x0}|${c.bottom}`, `${c.x1}|${c.bottom}`];
  let rest = [...cells];
  const tables = [];
  while (rest.length) {
    const table = [];
    const seen = new Set();
    for (let added = true; added;) {
      added = false;
      rest = rest.filter((cell) => {
        if (table.length && !corners(cell).some((k) => seen.has(k))) return true;
        table.push(cell);
        corners(cell).forEach((k) => seen.add(k));
        added = true;
        return false;
      });
    }
    if (table.length > 1) tables.push(table);
  }
  const first = (t) => t.reduce((a, c) => (c.top < a.top || (c.top === a.top && c.x0 < a.x0) ? c : a));
  return tables.sort((a, b) => first(a).top - first(b).top || first(a).x0 - first(b).x0);
}

function tableText(cells, chars) {
  const columns = [...new Set(cells.map((c) => c.x0))].sort((a, b) => a - b);
  const rows = [...new Set(cells.map((c) => c.top))].sort((a, b) => a - b);
  return rows.map((top) => columns.map((x0) => {
    const cell = cells.find((c) => c.top === top && c.x0 === x0);
    if (!cell) return null;
    return textOf(chars.filter((ch) => {
      const centre = (ch.x0 + ch.x1) / 2;
      return centre >= cell.x0 && centre < cell.x1 && ch.mid >= cell.top && ch.mid < cell.bottom;
    }));
  }));
}

export function readPdf(bytes) {
  const doc = mupdf.Document.openDocument(bytes, "application/pdf");
  try {
    return Array.from({ length: doc.countPages() }, (_, n) => {
      const page = doc.loadPage(n);
      const chars = readChars(page);
      const [x0, , x1] = page.getBounds();
      const split = (x1 - x0) / 2 - 5;
      const all = words(chars);
      const lines = (side) => cluster(side, (w) => w.top)
        .map((row) => row.sort((a, b) => a.x0 - b.x0).map((w) => w.text).join(" "));
      const edges = readEdges(page);
      const tables = groupTables(findCells({ h: mergeEdges(edges.h), v: mergeEdges(edges.v) }));
      return {
        text: textOf(chars),
        leftLines: lines(all.filter((w) => w.x0 < split)),
        rightLines: lines(all.filter((w) => w.x0 >= split)),
        tables: tables.map((t) => tableText(t, chars)),
      };
    });
  } finally {
    doc.destroy();
  }
}
