// Turns elements on the page into a PDF, one to a page, without the browser's print window: each browser has its own idea
// of paper there, and Safari cuts wide pages off. A page is a picture at twice its size, under text that cannot be seen but
// can be selected and searched, and its links.

const SCALE = 2;      // pixels in the picture for each on the page
const PT = 0.75;      // points in the PDF for each pixel on the page
const TAINT = "This browser would not turn the slides into a PDF. Try another browser.";

const dataUrl = (blob) => new Promise((ok, no) => { const f = new FileReader(); f.onload = () => ok(f.result); f.onerror = no; f.readAsDataURL(blob); });
const grab = async (url) => { const r = await fetch(url); if (!r.ok) throw new Error(url); return dataUrl(await r.blob()); };
const deflate = async (bytes) => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());

// A picture of a page cannot ask for anything, so its styles and fonts go in with it.
async function styles() {
  let css = "";
  for (const sheet of document.styleSheets) {
    let rules;
    try { rules = [...sheet.cssRules]; } catch { continue; }   // another site's
    for (const r of rules) {
      if (r instanceof CSSFontFaceRule) {
        const url = /url\("?([^")]+)"?\)/.exec(r.cssText)?.[1];
        if (url) css += r.cssText.replace(/url\([^)]*\)/, `url("${await grab(new URL(url, sheet.href || location.href)).catch(() => "")}")`);
      } else css += r.cssText;
    }
  }
  return `${css} * { transition: none !important; animation: none !important; }`;
}

async function draw(el, css, w, h) {
  const copy = el.cloneNode(true);
  const from = [...el.querySelectorAll("img")];
  await Promise.all([...copy.querySelectorAll("img")].map(async (img, i) => {
    try { img.src = await grab(from[i].currentSrc || from[i].src); } catch { img.replaceWith(img.alt); }   // a site that keeps its pictures to itself
  }));
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const { name, value } of document.documentElement.attributes) svg.setAttribute(name, value);   // the theme
  svg.setAttribute("width", w * SCALE);
  svg.setAttribute("height", h * SCALE);
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  const style = document.createElementNS("http://www.w3.org/2000/svg", "style");
  style.textContent = css;
  const hold = document.createElementNS("http://www.w3.org/2000/svg", "foreignObject");
  hold.setAttribute("width", w);
  hold.setAttribute("height", h);
  const box = document.createElement("div");
  box.className = el.parentElement.className;
  box.style.cssText = "position: static; font-family: var(--font)";
  box.append(copy);
  hold.append(box);
  svg.append(style, hold);
  const img = new Image();
  img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(svg))}`;
  await img.decode();
  const canvas = document.createElement("canvas");
  canvas.width = w * SCALE;
  canvas.height = h * SCALE;
  const pen = canvas.getContext("2d", { willReadFrequently: true });
  const inside = copy.querySelector("img") || /@font-face/.test(css);
  // WebKit says the picture is ready before the fonts and pictures inside it are, so it is drawn until it stops changing.
  let last = "";
  for (let n = 0; n < 12; n++) {
    pen.fillStyle = "#ffffff";
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.drawImage(img, 0, 0, canvas.width, canvas.height);
    if (!inside) break;
    const now = canvas.toDataURL("image/jpeg", 0.3);
    if (now === last && n > 2) break;
    last = now;
    await new Promise((r) => setTimeout(r, 60));
  }
  if (from.length) {   // photos
    const jpeg = await new Promise((r) => canvas.toBlob(r, "image/jpeg", 0.94));
    return { filter: "DCTDecode", bytes: new Uint8Array(await jpeg.arrayBuffer()) };
  }
  const { data } = pen.getImageData(0, 0, canvas.width, canvas.height);
  const rgb = new Uint8Array(canvas.width * canvas.height * 3);
  for (let i = 0, o = 0; i < data.length; i += 4) { rgb[o++] = data[i]; rgb[o++] = data[i + 1]; rgb[o++] = data[i + 2]; }
  return { filter: "FlateDecode", bytes: await deflate(rgb) };
}

const n2 = (x) => String(Math.round(x * 100) / 100);
const hex = (s) => [...Array(s.length).keys()].map((i) => s.charCodeAt(i).toString(16).padStart(4, "0")).join("");

// Each word where it is drawn, stretched to the width it has there.
function words(el, box) {
  let out = "BT 3 Tr\n";
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  const range = document.createRange();
  while (walk.nextNode()) {
    const node = walk.currentNode;
    const size = parseFloat(getComputedStyle(node.parentElement).fontSize) * PT;
    for (const m of node.data.matchAll(/\S+\s?/g)) {
      const word = m[0].trimEnd();
      range.setStart(node, m.index);
      range.setEnd(node, m.index + word.length);
      const r = range.getClientRects()[0];
      if (!r?.width) continue;
      const y = box.bottom - (r.top + r.bottom) / 2;
      out += `/F ${n2(size)} Tf ${n2((r.width * PT * 100) / (size * word.length))} Tz 1 0 0 1 ${n2((r.left - box.left) * PT)} ${n2(y * PT - size * 0.35)} Tm <${hex(word)}0020> Tj\n`;
    }
  }
  return `${out}ET`;
}

/** A PDF of these elements, all laid out and `width` by `height` pixels. Links to "#id" of one of them go to its page. */
export async function pdfOf(pages, { width, height, title = "" }) {
  const css = await styles();
  const parts = [];
  const offsets = [];
  let length = 0;
  const put = (x) => { const b = typeof x === "string" ? new TextEncoder().encode(x) : x; parts.push(b); length += b.length; };
  const object = (id, dict, stream) => {
    offsets[id] = length;
    put(`${id} 0 obj\n`);
    if (stream) { put(`<< ${dict} /Length ${stream.length} >>\nstream\n`); put(stream); put("\nendstream"); } else put(dict);
    put("\nendobj\n");
  };
  const text = (s) => `<feff${hex(s)}>`;
  const first = 8;   // each page takes three objects from here: the page, what is on it, its picture
  put("%PDF-1.7\n");
  put(new Uint8Array([37, 200, 201, 202, 203, 10]));
  object(1, "<< /Type /Catalog /Pages 2 0 R /ViewerPreferences << /DisplayDocTitle true >> >>");
  object(2, `<< /Type /Pages /Count ${pages.length} /Kids [${pages.map((_, i) => `${first + i * 3} 0 R`).join(" ")}] >>`);
  object(3, `<< /Title ${text(title)} /Producer (Atomic) >>`);
  // The text's font: never drawn, so it only says which letter each code is.
  object(4, "<< /Type /Font /Subtype /Type0 /BaseFont /Helvetica /Encoding /Identity-H /DescendantFonts [5 0 R] /ToUnicode 7 0 R >>");
  object(5, "<< /Type /Font /Subtype /CIDFontType2 /BaseFont /Helvetica /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 1000 /FontDescriptor 6 0 R >>");
  object(6, "<< /Type /FontDescriptor /FontName /Helvetica /Flags 32 /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 900 /Descent -200 /CapHeight 700 /StemV 80 >>");
  const row = (i) => { const b = i.toString(16).padStart(2, "0"); return `<${b}00> <${b}ff> <${b}00>`; };
  const rows = [...Array(256).keys()].map(row);
  object(7, "", new TextEncoder().encode(`/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapName /U def\n/CMapType 2 def\n1 begincodespacerange\n<0000> <ffff>\nendcodespacerange\n${
    [0, 100, 200].map((k) => { const some = rows.slice(k, k + 100); return `${some.length} beginbfrange\n${some.join("\n")}\nendbfrange\n`; }).join("")}endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend`));
  for (const [i, el] of pages.entries()) {
    const id = first + i * 3;
    const box = el.getBoundingClientRect();
    let pic;
    try { pic = await draw(el, css, width, height); } catch (e) { console.error(e); throw new Error(TAINT); }
    const links = [...el.querySelectorAll("a[href]")].flatMap((a) => {
      const href = a.getAttribute("href");
      const to = href.startsWith("#") ? pages.findIndex((p) => p.id === href.slice(1)) : -1;
      if (to < 0 && !/^(https?|mailto):/i.test(a.href)) return [];
      if (to < 0 && href.startsWith("#")) return [];
      const act = to < 0 ? `/A << /S /URI /URI (${encodeURI(decodeURI(a.href)).replace(/[()\\]/g, "\\$&")}) >>` : `/Dest [${first + to * 3} 0 R /Fit]`;
      return [...a.getClientRects()].map((r) => `<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [${[r.left - box.left, box.bottom - r.bottom, r.right - box.left, box.bottom - r.top].map((v) => n2(v * PT)).join(" ")}] ${act} >>`);
    });
    object(id, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${width * PT} ${height * PT}] /Contents ${id + 1} 0 R /Resources << /XObject << /P ${id + 2} 0 R >> /Font << /F 4 0 R >> >> /Annots [${links.join(" ")}] >>`);
    object(id + 1, "", new TextEncoder().encode(`q ${width * PT} 0 0 ${height * PT} 0 0 cm /P Do Q\n${words(el, box)}`));
    object(id + 2, `/Type /XObject /Subtype /Image /Width ${width * SCALE} /Height ${height * SCALE} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /${pic.filter}`, pic.bytes);
  }
  const start = length;
  put(`xref\n0 ${offsets.length}\n0000000000 65535 f \n${offsets.slice(1).map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("")}trailer\n<< /Size ${offsets.length} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${start}\n%%EOF\n`);
  return new Blob(parts, { type: "application/pdf" });
}
