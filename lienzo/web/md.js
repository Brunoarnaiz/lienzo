// md.js — markdown → HTML for session notes. No dependencies and safe: all text is escaped
// before formatting, and links can only be http(s), mailto or anchors.
// Covers what a session writes in its notes: headings, paragraphs, lists (nested and task lists),
// quotes, code, tables, rules, bold, italic, strikethrough, inline code and links.
(function () {
  "use strict";

  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

  function inline(src) {
    const code = [];
    let s = esc(src).replace(/`([^`]+)`/g, (_, c) => { code.push(c); return "\u0000" + (code.length - 1) + "\u0000"; });
    s = s
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, txt, href) => {
        const h = href.replace(/&amp;/g, "&");
        if (!/^(https?:|mailto:|#)/i.test(h)) return txt;
        return '<a href="' + esc(h) + '" target="_blank" rel="noopener noreferrer">' + txt + "</a>";
      })
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/__([^_]+)__/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
      .replace(/(^|[^_\w])_([^_\s][^_]*)_(?!\w)/g, "$1<em>$2</em>")
      .replace(/~~([^~]+)~~/g, "<del>$1</del>")
      .replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>');
    return s.replace(/\u0000(\d+)\u0000/g, (_, i) => "<code>" + code[+i] + "</code>");
  }

  const isTableSep = (l) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const listRe = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;

  function list(lines, i) {
    // a list with its sublists, by indentation; returns [html, next line]
    const base = lines[i].match(listRe)[1].length;
    const ordered = /\d/.test(lines[i].match(listRe)[2]);
    let html = ordered ? "<ol>" : "<ul>";
    while (i < lines.length) {
      const m = lines[i].match(listRe);
      if (!m) {
        if (/^\s+\S/.test(lines[i]) && html.endsWith("</li>")) {     // continuation of the previous item
          html = html.slice(0, -5) + " " + inline(lines[i].trim()) + "</li>";
          i++;
          continue;
        }
        break;
      }
      const ind = m[1].length;
      if (ind < base) break;
      if (ind > base) {
        const [sub, j] = list(lines, i);
        html = html.endsWith("</li>") ? html.slice(0, -5) + sub + "</li>" : html + sub;
        i = j;
        continue;
      }
      let body = m[3];
      const task = body.match(/^\[([ xX])\]\s+(.*)$/);
      if (task) {
        const done = task[1] !== " ";
        html += '<li class="task' + (done ? " done" : "") + '"><span class="box">' + (done ? "✓" : "") + "</span><span>" + inline(task[2]) + "</span></li>";
      } else {
        html += "<li>" + inline(body) + "</li>";
      }
      i++;
    }
    return [html + (ordered ? "</ol>" : "</ul>"), i];
  }

  function render(src) {
    let text = String(src || "").replace(/\r\n?/g, "\n");
    text = text.replace(/^---\n[\s\S]*?\n---\n/, "");                 // drop frontmatter
    const lines = text.split("\n");
    let out = "", i = 0, para = [];
    const flush = () => { if (para.length) { out += "<p>" + inline(para.join(" ")) + "</p>"; para = []; } };
    while (i < lines.length) {
      const l = lines[i];
      let m;
      if (/^\s*```/.test(l)) {
        flush();
        const lang = l.trim().slice(3).trim();
        const buf = [];
        i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) buf.push(lines[i++]);
        i++;
        out += '<pre><code' + (lang ? ' data-lang="' + esc(lang) + '"' : "") + ">" + esc(buf.join("\n")) + "</code></pre>";
        continue;
      }
      if (!l.trim()) { flush(); i++; continue; }
      if ((m = l.match(/^(#{1,6})\s+(.*?)\s*#*$/))) {
        flush();
        const n = m[1].length;
        out += "<h" + n + ">" + inline(m[2]) + "</h" + n + ">";
        i++;
        continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(l)) { flush(); out += "<hr>"; i++; continue; }
      if (/^\s*>/.test(l)) {
        flush();
        const buf = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) buf.push(lines[i++].replace(/^\s*>\s?/, ""));
        out += "<blockquote>" + render(buf.join("\n")) + "</blockquote>";
        continue;
      }
      if (listRe.test(l)) {
        flush();
        const [html, j] = list(lines, i);
        out += html;
        i = j;
        continue;
      }
      if (l.includes("|") && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        flush();
        const head = cells(l);
        i += 2;
        let t = "<table><thead><tr>" + head.map((c) => "<th>" + inline(c) + "</th>").join("") + "</tr></thead><tbody>";
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          t += "<tr>" + cells(lines[i]).map((c) => "<td>" + inline(c) + "</td>").join("") + "</tr>";
          i++;
        }
        out += t + "</tbody></table>";
        continue;
      }
      para.push(l.trim());
      i++;
    }
    flush();
    return out;
  }

  window.MD = { render };
})();
