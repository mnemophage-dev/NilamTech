/* NilamTech front end - plain JS, no dependencies. */
(function () {
  "use strict";
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var $ = function (s, c) { return (c || document).querySelector(s); };
  var $$ = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };
  var TA = document.documentElement.lang === "ta";
  var TXT = TA ? {
    checking: "சரிபார்க்கிறது…", noAnswer: "பதில் கிடைக்கவில்லை.",
    chatError: "மன்னிக்கவும், உதவியாளரை அணுக முடியவில்லை. மீண்டும் முயற்சிக்கவும் அல்லது உதவியாளர் பக்கத்தைத் திறக்கவும்.",
    name: "பெயர்", mobile: "கைபேசி", smsLang: "SMS மொழி", district: "மாவட்டம்", land: "நிலம்",
    soil: "மண்", water: "நீர்", crops: "பயிர்கள்", allCrops: "நாங்கள் கணிக்கும் அனைத்துப் பயிர்களும்",
    registering: "பதிவு செய்கிறது…"
  } : {
    checking: "Checking\u2026", noAnswer: "No answer was returned.",
    chatError: "Sorry, I could not reach the assistant. Please try again, or open the assistant page from the footer.",
    name: "Name", mobile: "Mobile", smsLang: "SMS language", district: "District", land: "Land",
    soil: "Soil", water: "Water", crops: "Crops", allCrops: "All crops we cover",
    registering: "Registering\u2026"
  };

  /* ---- display preferences: dark mode, high contrast ----
     The inline script in base.html applies the saved choice before first paint; this block wires the buttons
     and keeps them in sync (aria-pressed) with the effective state. Choices are saved per device only. */
  var root = document.documentElement;
  var mqDark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  var mqContrast = window.matchMedia ? window.matchMedia("(prefers-contrast: more)") : null;
  var themeBtn = $("[data-theme-toggle]"), contrastBtn = $("[data-contrast-toggle]");
  function syncPrefButtons() {
    if (themeBtn) themeBtn.setAttribute("aria-pressed", root.getAttribute("data-theme") === "dark" ? "true" : "false");
    if (contrastBtn) contrastBtn.setAttribute("aria-pressed", root.getAttribute("data-contrast") === "high" ? "true" : "false");
  }
  function setTheme(t) { root.setAttribute("data-theme", t); store.set("nt-theme", t); syncPrefButtons(); }
  function setContrast(state) {
    root.setAttribute("data-contrast", state);
    store.set("nt-contrast", state === "high" ? "1" : "0");
    syncPrefButtons();
  }
  if (themeBtn) themeBtn.addEventListener("click", function () { setTheme(root.getAttribute("data-theme") === "dark" ? "light" : "dark"); });
  if (contrastBtn) contrastBtn.addEventListener("click", function () { setContrast(root.getAttribute("data-contrast") === "high" ? "normal" : "high"); });
  if (mqDark && mqDark.addEventListener) mqDark.addEventListener("change", function () {
    var saved = store.get("nt-theme");
    if (!saved || saved === "auto") { root.setAttribute("data-theme", mqDark.matches ? "dark" : "light"); syncPrefButtons(); }
  });
  if (mqContrast && mqContrast.addEventListener) mqContrast.addEventListener("change", function () {
    var saved = store.get("nt-contrast");
    if (!saved || saved === "auto") {
      if (mqContrast.matches) root.setAttribute("data-contrast", "high"); else root.removeAttribute("data-contrast");
      syncPrefButtons();
    }
  });
  syncPrefButtons();

  /* ---- text size (A- A A+) ---- */
  var size = parseInt(store.get("nt-size") || "100", 10);
  function applySize() { document.documentElement.style.fontSize = size + "%"; store.set("nt-size", size); }
  applySize();
  $$("[data-textsize]").forEach(function (b) {
    b.addEventListener("click", function () {
      var a = b.getAttribute("data-textsize");
      size = a === "reset" ? 100 : Math.max(87, Math.min(130, size + (a === "up" ? 8 : -8)));
      applySize();
    });
  });

  /* ---- sticky nav shadow + mobile menu ---- */
  var nav = $(".navsection");
  if (nav) {
    var onScroll = function () { nav.classList.toggle("is-stuck", window.scrollY > nav.offsetTop + 2); };
    window.addEventListener("scroll", onScroll, { passive: true }); onScroll();
    var tg = $(".nav-toggle"), menu = $(".menu");
    if (tg) tg.addEventListener("click", function () {
      var open = menu.classList.toggle("is-open");
      tg.setAttribute("aria-expanded", open);
    });
  }

  /* ---- scroll-in: fills bars, draws charts ---- */
  $$(".draw .hist").forEach(function (p) { p.style.setProperty("--len", Math.ceil(p.getTotalLength()) + 2); });
  var watch = $$("[data-inview], .reveal");
  if ("IntersectionObserver" in window && !reduce) {
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("is-in"); io.unobserve(e.target); } });
    }, { threshold: .3 });
    watch.forEach(function (el) { io.observe(el); });
  } else watch.forEach(function (el) { el.classList.add("is-in"); });

  /* ---- district / soil picker: apply as soon as a choice changes ---- */
  $$("[data-autosubmit]").forEach(function (f) {
    $$("select", f).forEach(function (sel) { sel.addEventListener("change", function () { f.submit(); }); });
  });

  /* ---- tabs (how-it-works explainer) ---- */
  $$("[data-tabs]").forEach(function (box) {
    var tabs = $$("[role=tab]", box), panels = $$("[role=tabpanel]", box);
    function pick(i, focus) {
      tabs.forEach(function (t, n) { t.setAttribute("aria-selected", n === i); t.tabIndex = n === i ? 0 : -1; });
      panels.forEach(function (p, n) {
        p.hidden = n !== i;
        if (n === i) $$("[data-anim]", p).forEach(function (el) {                 // replay the line drawing
          el.style.setProperty("--len", Math.ceil(el.getTotalLength()) + 2);
          el.style.animation = "none"; void el.getBoundingClientRect(); el.style.animation = "";
        });
      });
      if (focus) tabs[i].focus();
    }
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { pick(i); });
      t.addEventListener("keydown", function (e) {
        var k = e.key; if (k === "ArrowRight") pick((i + 1) % tabs.length, true);
        else if (k === "ArrowLeft") pick((i - 1 + tabs.length) % tabs.length, true);
      });
    });
    pick(0);
  });

  /* ---- rule-based assistant widget ---- */
  var chat = $("[data-chat]");
  if (chat) {
    var chatPanel = $(".chat-panel", chat), chatOpen = $("[data-chat-open]", chat),
        chatClose = $("[data-chat-close]", chat), chatLog = $("[data-chat-log]", chat),
        chatForm = $("[data-chat-form]", chat), chatInput = $("input[name=message]", chatForm),
        chatChips = $("[data-chat-chips]", chat), chatBusy = false;
    function setChatOpen(open) {
      chatPanel.hidden = !open;
      chatOpen.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) chatInput.focus(); else chatOpen.focus();
    }
    function addChatMsg(role, text) {
      var d = document.createElement("div");
      d.className = "chat-msg chat-msg--" + role;
      d.textContent = text;
      chatLog.appendChild(d); chatLog.scrollTop = chatLog.scrollHeight;
      return d;
    }
    function addChatLinks(box, links) {
      if (!links || !links.length) return;
      var wrap = document.createElement("div"); wrap.className = "chat-links";
      links.forEach(function (l) {
        var a = document.createElement("a"); a.href = l.url; a.textContent = l.label; wrap.appendChild(a);
      });
      box.appendChild(wrap); chatLog.scrollTop = chatLog.scrollHeight;
    }
    function setChatChips(suggestions) {
      chatChips.innerHTML = "";
      (suggestions || []).forEach(function (s) {
        var b = document.createElement("button"); b.type = "button";
        b.setAttribute("data-chat-suggest", s); b.textContent = s; chatChips.appendChild(b);
      });
    }
    function sendChat(text) {
      text = (text || "").trim();
      if (!text || chatBusy) return;
      chatBusy = true; chatInput.value = "";
      addChatMsg("user", text);
      var pending = addChatMsg("bot", TXT.checking); pending.classList.add("is-typing");
      var fd = new FormData(chatForm); fd.set("message", text);
      fetch(chatForm.action, { method: "POST", body: fd, credentials: "same-origin",
                               headers: { "X-Requested-With": "XMLHttpRequest" } })
        .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
        .then(function (data) {
          pending.remove();
          var msg = addChatMsg("bot", data.reply || TXT.noAnswer);
          addChatLinks(msg, data.links); setChatChips(data.suggestions);
        })
        .catch(function () {
          pending.remove();
          addChatMsg("bot", TXT.chatError);
        })
        .then(function () { chatBusy = false; if (!chatPanel.hidden) chatInput.focus(); });
    }
    chatOpen.addEventListener("click", function () { setChatOpen(chatPanel.hidden); });
    chatClose.addEventListener("click", function () { setChatOpen(false); });
    chatPanel.addEventListener("keydown", function (e) { if (e.key === "Escape") setChatOpen(false); });
    chatForm.addEventListener("submit", function (e) { e.preventDefault(); sendChat(chatInput.value); });
    chatChips.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest("[data-chat-suggest]") : null;
      if (b) sendChat(b.getAttribute("data-chat-suggest"));
    });
  }

  /* ---- registration stepper ---- */
  var form = $("#reg-form");
  if (form) {
    var steps = $$(".step", form), prog = $$(".progress li"), cur = -1;
    var back = $("[data-prev]"), next = $("[data-next]"), submit = $("[data-submit]");
    var summary = $("[data-js-error]");

    function stepValid(i, report) {
      var ok = true;
      $$("input, select, textarea", steps[i]).some(function (el) {
        if (el.type === "checkbox" && el.name === "crops_of_interest") return false;
        if (!el.checkValidity()) { ok = false; if (report) el.reportValidity(); return true; }
        return false;
      });
      return ok;
    }
    function label(sel) { var s = $("[name=" + sel + "]", form); return s ? (s.options ? s.options[s.selectedIndex].text : s.value) : ""; }
    function fillReview() {
      var crops = $$("[name=crops_of_interest]:checked", form).map(function (c) { return c.parentNode.textContent.trim(); });
      var rows = [
        [TXT.name, label("name")], [TXT.mobile, label("phone")], [TXT.smsLang, label("language")],
        [TXT.district, label("district") + ($("[name=village]", form).value ? ", " + $("[name=village]", form).value : "")],
        [TXT.land, label("land_area") + " " + label("land_unit").toLowerCase()],
        [TXT.soil, label("soil_type")], [TXT.water, label("irrigation")],
        [TXT.crops, crops.length ? crops.join(", ") : TXT.allCrops]
      ];
      var dl = $("[data-review]", form); dl.innerHTML = "";
      rows.forEach(function (r) {
        var dt = document.createElement("dt"), dd = document.createElement("dd");
        dt.textContent = r[0]; dd.textContent = r[1]; dl.appendChild(dt); dl.appendChild(dd);
      });
    }
    function show(i, dir, focus) {
      steps.forEach(function (s, n) {
        s.classList.toggle("is-active", n === i);
        s.classList.toggle("is-back", n === i && dir < 0);
        s.hidden = n !== i;
      });
      prog.forEach(function (p, n) {
        p.classList.toggle("is-done", n < i); p.classList.toggle("is-current", n === i);
        p.setAttribute("aria-current", n === i ? "step" : "false");
      });
      back.hidden = i === 0; next.hidden = i === steps.length - 1; submit.hidden = i !== steps.length - 1;
      if (i === steps.length - 1) fillReview();
      cur = i;
      if (focus) {
        var h = $("h2", steps[i]); h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true });
        $(".wizard").scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
      }
    }
    next.addEventListener("click", function () { if (stepValid(cur, true)) show(cur + 1, 1, true); });
    back.addEventListener("click", function () { show(cur - 1, -1, true); });
    form.addEventListener("keydown", function (e) {       // Enter moves on instead of submitting early
      if (e.key === "Enter" && e.target.tagName === "INPUT" && e.target.type !== "checkbox" && cur < steps.length - 1) {
        e.preventDefault(); next.click();
      }
    });
    form.addEventListener("submit", function (e) {
      for (var i = 0; i < steps.length; i++) {
        if (!stepValid(i, false)) {
          e.preventDefault(); show(i, i < cur ? -1 : 1, true); stepValid(i, true); return;
        }
      }
      submit.disabled = true; submit.textContent = TXT.registering;
    });
    $$(".agree input", form).forEach(function (c) {
      c.addEventListener("change", function () { c.closest(".agree").classList.remove("has-error"); });
    });
    show(parseInt(form.getAttribute("data-start") || "0", 10), 1, form.getAttribute("data-start") !== "0");
  }
})();
