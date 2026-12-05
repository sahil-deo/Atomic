// A small, safe markdown renderer: text is escaped first, then a fixed set of patterns becomes HTML.

import { esc } from "./dom.js";

function inline(s) {
  return s
    .replace(/`([^`]+)`/g, (_, c) => `<code>${c}</code>`)
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`)
    .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, (_, p, u) => `${p}<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`);
}

export function md(text) {
  return blocks(esc(text || "").split("\n"));
}

// `lines` are already escaped.
function blocks(lines) {
  const out = [];
  const lists = [];   // open lists, outermost first: {kind, indent}
  let i = 0;
  const popList = () => out.push(`</li></${lists.pop().kind}>`);
  const closeList = () => { while (lists.length) popList(); };
  while (i < lines.length) {
    const line = lines[i];
    if (line.startsWith("```")) {
      closeList();
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) buf.push(lines[i++]);
      out.push(`<pre><code>${buf.join("\n")}</code></pre>`);
      i++;
      continue;
    }
    if (/^\|.*\|$/.test(line.trim()) && i + 1 < lines.length && /^\|[\s:|-]+\|$/.test(lines[i + 1].trim())) {
      closeList();
      const row = (l) => l.trim().slice(1, -1).split("|").map((c) => inline(c.trim()));
      const head = row(line);
      i += 2;
      const body = [];
      while (i < lines.length && /^\|.*\|$/.test(lines[i].trim())) body.push(row(lines[i++]));
      out.push(`<table><thead><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${body.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    const hm = line.match(/^(#{1,4})\s+(.*)$/);
    const ul = line.match(/^(\s*)[-*]\s+(.*)$/);
    const ol = line.match(/^(\s*)\d+[.)]\s+(.*)$/);
    if (/^\s*&gt;/.test(line)) {
      closeList();
      const quoted = [];
      while (i < lines.length && /^\s*&gt;/.test(lines[i])) quoted.push(lines[i++].replace(/^\s*&gt; ?/, ""));
      out.push(`<blockquote>${blocks(quoted)}</blockquote>`);
      continue;
    }
    if (hm) { closeList(); out.push(`<h${hm[1].length + 2}>${inline(hm[2])}</h${hm[1].length + 2}>`); }
    else if (ul || ol) {
      const kind = ul ? "ul" : "ol";
      const indent = (ul || ol)[1].length;
      while (lists.length && indent < lists.at(-1).indent) popList();
      // Two or more spaces further in starts a list inside the item above.
      if (!lists.length || indent >= lists.at(-1).indent + 2) { out.push(`<${kind}>`); lists.push({ kind, indent }); }
      else if (lists.at(-1).kind !== kind) { popList(); out.push(`<${kind}>`); lists.push({ kind, indent }); }
      else out.push("</li>");
      out.push(`<li>${inline((ul || ol)[2])}`);
    } else if (!line.trim()) { closeList(); }
    else { closeList(); out.push(`<p>${inline(line)}</p>`); }
    i++;
  }
  closeList();
  return out.join("");
}
