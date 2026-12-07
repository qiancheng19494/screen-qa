/* 轻量 Markdown + KaTeX 渲染（网页版 / 历史页 / 分享页共用） */
(function () {
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function inline(s) {
    return s
      .replace(/`([^`\n]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>")
      .replace(/~~([^~\n]+)~~/g, "<del>$1</del>");
  }

  var RE_H = /^(#{1,4})\s+(.*)$/;
  var RE_UL = /^\s*[-*]\s+/;
  var RE_OL = /^\s*\d+[.)]\s+/;

  function mdToHtml(text) {
    var src = String(text == null ? "" : text).replace(/\r\n?/g, "\n");
    var out = [];
    var segs = src.split(/```/);
    for (var si = 0; si < segs.length; si++) {
      if (si % 2 === 1) {
        var code = segs[si].replace(/^[A-Za-z0-9_+-]*\n/, "").replace(/\n$/, "");
        out.push('<pre class="md-code">' + esc(code) + "</pre>");
        continue;
      }
      var lines = segs[si].split("\n");
      var i = 0;
      while (i < lines.length) {
        var line = lines[i];
        if (!line.trim()) { i++; continue; }
        var h = line.match(RE_H);
        if (h) {
          var lv = Math.min(6, h[1].length + 2);
          out.push("<h" + lv + ">" + inline(esc(h[2])) + "</h" + lv + ">");
          i++;
          continue;
        }
        if (RE_UL.test(line)) {
          var ul = [];
          while (i < lines.length && RE_UL.test(lines[i])) {
            ul.push("<li>" + inline(esc(lines[i].replace(RE_UL, ""))) + "</li>");
            i++;
          }
          out.push("<ul>" + ul.join("") + "</ul>");
          continue;
        }
        if (RE_OL.test(line)) {
          var ol = [];
          while (i < lines.length && RE_OL.test(lines[i])) {
            ol.push("<li>" + inline(esc(lines[i].replace(RE_OL, ""))) + "</li>");
            i++;
          }
          out.push("<ol>" + ol.join("") + "</ol>");
          continue;
        }
        var para = [];
        while (i < lines.length && lines[i].trim() && !RE_H.test(lines[i]) &&
               !RE_UL.test(lines[i]) && !RE_OL.test(lines[i])) {
          para.push(lines[i]);
          i++;
        }
        out.push("<p>" + para.map(function (l) { return inline(esc(l)); }).join("<br>") + "</p>");
      }
    }
    return out.join("");
  }

  function renderMath(el) {
    if (!el || typeof window.renderMathInElement !== "function") return;
    try {
      window.renderMathInElement(el, {
        delimiters: [
          { left: "$$", right: "$$", display: true },
          { left: "\\[", right: "\\]", display: true },
          { left: "\\(", right: "\\)", display: false },
          { left: "$", right: "$", display: false }
        ],
        throwOnError: false,
        strict: false,
        errorColor: "#ff7b72",
        ignoredTags: ["script", "noscript", "style", "textarea", "pre", "code"]
      });
    } catch (e) {}
  }

  function renderRich(el, text) {
    if (!el) return;
    el.innerHTML = mdToHtml(text);
    renderMath(el);
  }

  window.mdToHtml = mdToHtml;
  window.renderRich = renderRich;
  window.renderMathIn = renderMath;
})();
