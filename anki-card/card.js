(function () {
  // Anki keeps earlier cards' scripts around, so only work on the card just shown.
  var cards = document.querySelectorAll(".acm");
  var card = cards[cards.length - 1];
  if (!card || card.dataset.ready) return;
  card.dataset.ready = "1";
  var text = function (el) { return el ? el.textContent.replace(/\s+/g, "") : ""; };

  // Where the word came from, from the card's tags and deck.
  try {
    var tags = (card.dataset.tags || "").split(/\s+/);
    var source = "", from = "", channel = "";
    tags.forEach(function (tag) {
      if (/^anime::/i.test(tag)) source = tag.slice(7).replace(/_/g, " ");
      if (tag === "koto-battle") source = "Koto Battle";
      if (/^game::/i.test(tag)) source = tag.slice(6).replace(/_/g, " ");
      if (tag === "yomicord" && !source) source = "Discord";
      if (/^discord::from::/i.test(tag)) from = tag.slice(15).replace(/_/g, " ");
      if (/^discord::in::/i.test(tag)) channel = "#" + tag.slice(13).replace(/_/g, " ");
    });
    // Discord cards say who sent the message, and the channel unless it was a DM.
    if (from) source = channel ? from + " · " + channel : from;
    if (/gramm/i.test(card.dataset.deck || "")) source = source ? "Grammar · " + source : "Grammar";
    card.querySelectorAll(".acm-source").forEach(function (chip) { chip.textContent = source; });
    var word = card.querySelector(".acm-word");
    // A written question (mostly English) rather than a word gets a calmer question style.
    if (/[a-z]{3}/i.test(text(word)) && text(word).length > 14) card.classList.add("acm-question");
    else if (card.classList.contains("acm-front") && text(word).length > 4) card.classList.add("acm-long");
    if (card.querySelector(".acm-shot img")) card.classList.add("acm-has-image");
  } catch (e) {}

  if (!card.classList.contains("acm-back")) return;
  var wordText = text(card.querySelector(".acm-word"));

  // The reading, as plain kana. Hidden when it only repeats the word.
  try {
    var reading = card.querySelector(".acm-reading");
    var copy = reading.cloneNode(true);
    copy.querySelectorAll("ruby").forEach(function (ruby) {
      var rts = ruby.querySelectorAll("rt");
      ruby.replaceWith(Array.prototype.map.call(rts, function (rt) { return rt.textContent; }).join(""));
    });
    var kana = copy.textContent.replace(/\s+/g, "").replace(/[^\s\[\]]*\[([^\]]+)\]/g, "$1");
    reading.textContent = kana && kana !== wordText ? kana : "";
  } catch (e) {}

  // The sentence: dropped when it's only the word again, or a dictionary line like 研究（けんきゅう） = research,
  // and the word marked if nothing is yet.
  try {
    var sentence = card.querySelector(".acm-sentence");
    var line = card.querySelector(".acm-sentence-text");
    var said = text(line);
    if (sentence && (said === wordText || said.indexOf(wordText + "（") === 0 || said.indexOf(wordText + "(") === 0)) sentence.remove();
    else if (line && !line.querySelector("b") && wordText) {
      var walker = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
      for (var node = walker.nextNode(); node; node = walker.nextNode()) {
        var at = node.nodeValue.indexOf(wordText);
        if (at < 0) continue;
        var mark = document.createElement("span");
        mark.className = "acm-mark";
        var hit = node.splitText(at);
        hit.splitText(wordText.length);
        hit.replaceWith(mark);
        mark.appendChild(hit);
        break;
      }
    }
  } catch (e) {}

  // The meaning: numbered senses, Yomitan's labels as tags, and grammar notes in their own boxes.
  var NAMES = { n: "noun", vs: "する verb", vi: "intransitive", vt: "transitive", "adj-i": "い-adjective",
    "adj-na": "な-adjective", "adj-no": "の-adjective", adv: "adverb", exp: "expression", int: "interjection",
    pn: "pronoun", ctr: "counter", suf: "suffix", pref: "prefix", prt: "particle", conj: "conjunction",
    "aux-v": "auxiliary verb", cop: "copula", num: "number", uk: "usually kana", v1: "ichidan verb",
    vk: "くる verb", "adj-t": "たる-adjective", "adv-to": "と-adverb", on: "onomatopoeia", col: "colloquial",
    sl: "slang", hon: "honorific", hum: "humble", pol: "polite", abbr: "abbreviation", arch: "archaic" };
  function label(code) {
    if (NAMES[code]) return NAMES[code];
    if (/^v5/.test(code)) return "godan verb";
    return null;
  }
  try {
    var box = card.querySelector(".acm-meaning");
    var list = box.querySelector("ol");
    var items = list ? list.querySelectorAll(":scope > li") : [];
    if (!items.length) return;
    var senses = [], extras = [], seen = {};
    var addSense = function (tags, gloss) {
      var key = gloss.replace(/\s+/g, "");
      if (!key || seen[key]) return;
      seen[key] = 1;
      senses.push({ tags: tags, gloss: gloss });
    };
    var tagNames = function (els) {
      var out = [];
      Array.prototype.forEach.call(els, function (el) {
        var t = el.textContent.trim().replace(/\.$/, "");
        var name = label(t) || (t === "abbr" ? "abbreviation" : t);
        if (name && out.indexOf(name) < 0) out.push(name);
      });
      return out;
    };
    Array.prototype.forEach.call(items, function (li) {
      var tagEl = li.querySelector(":scope > i");
      // The list of other spellings is noise on a card.
      if (tagEl && /\bforms\b/.test(tagEl.textContent)) return;
      // Jitendex: senses nested inside sense groups, each with its own glossary and example.
      var senseEls = li.querySelectorAll('[data-sc-content="sense"]');
      if (senseEls.length) {
        Array.prototype.forEach.call(senseEls, function (s) {
          var group = s.closest('[data-sc-content="sense-group"]');
          var tags = tagNames(group ? group.querySelectorAll(':scope > [data-sc-class="tag"]') : []);
          tagNames(s.querySelectorAll(':scope > [data-sc-class="tag"]')).forEach(function (t) { if (tags.indexOf(t) < 0) tags.push(t); });
          var gloss = Array.prototype.map.call(s.querySelectorAll('[data-sc-content="glossary"] > li'),
            function (g) { return g.textContent.trim(); }).join("; ");
          addSense(tags, gloss);
          var example = s.querySelector('[data-sc-content="example-sentence"]');
          if (example && !extras.some(function (x) { return x[0] === "Example"; })) {
            var ja = example.querySelector('[data-sc-content="example-sentence-a"]');
            var en = example.querySelector('[data-sc-content="example-sentence-b"]');
            if (ja) {
              ja.querySelectorAll('[data-sc-content="example-keyword"]').forEach(function (k) { k.className = "acm-mark"; });
              extras.push(["Example", '<span lang="ja">' + ja.innerHTML + "</span>" +
                (en ? '<span class="acm-extra-en" lang="en">' + en.textContent.trim() + "</span>" : "")]);
            }
          }
        });
        return;
      }
      var glossList = li.querySelector("ul");
      var tagsOut = [];
      if (tagEl) {
        tagEl.textContent.replace(/[()]/g, "").split(",").forEach(function (part) {
          var name = label(part.trim());
          if (name && tagsOut.indexOf(name) < 0) tagsOut.push(name);
        });
      }
      var gloss = glossList
        ? Array.prototype.map.call(glossList.querySelectorAll("li"), function (g) { return g.textContent.trim(); }).join("; ")
        : li.innerHTML.trim();
      var extra = !glossList && li.textContent.trim().match(/^(In this line|Example):\s*/);
      if (extra) extras.push([extra[1], li.innerHTML.trim().replace(/^(In this line|Example):\s*/, "")]);
      else addSense(tagsOut, gloss);
    });
    // A sense's tags only show when they differ from the sense before, so "noun" isn't repeated.
    for (var i = senses.length - 1; i > 0; i--) {
      if (senses[i].tags.join() === senses[i - 1].tags.join()) senses[i].tags = [];
    }
    var html = senses.map(function (s, i) {
      var many = senses.length > 1;
      return '<div class="acm-sense' + (many ? "" : " acm-single") + '">' +
        (many ? '<span class="acm-sense-n">' + (i + 1) + "</span>" : "") + "<div>" +
        (s.tags.length ? '<div class="acm-tags">' + s.tags.map(function (t) { return '<span class="acm-tag">' + t + "</span>"; }).join("") + "</div>" : "") +
        s.gloss + "</div></div>";
    }).join("") + extras.map(function (x) {
      return '<div class="acm-extra"><span class="acm-extra-label">' + x[0] + "</span>" + x[1] + "</div>";
    }).join("");
    box.innerHTML = html;
  } catch (e) {}
})();
