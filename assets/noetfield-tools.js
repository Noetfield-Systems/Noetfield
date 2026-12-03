(function () {
  var LOAD = 1.3;
  var WEEKS = 48;
  var HOURS = 40;
  var HOBBY = 3000;
  var NOTICE = "Illustrative inputs. A copied share link includes entered values; avoid confidential figures.";

  function money(n) {
    var v = Number.isFinite(n) && n > 0 ? n : 0;
    return new Intl.NumberFormat("en-CA", {
      style: "currency",
      currency: "CAD",
      maximumFractionDigits: 0,
    }).format(Math.round(v));
  }

  function num(form, name) {
    return Number(form.elements[name] && form.elements[name].value ? form.elements[name].value : 0);
  }

  function sel(form, name) {
    var el = form.elements[name];
    return el ? String(el.value || "") : "";
  }

  function checked(form, name) {
    var el = form.elements[name];
    return !!(el && el.checked);
  }

  function hourly(form) {
    if (sel(form, "pay") === "salary") {
      var salary = num(form, "salary");
      if (!(salary > 0)) return 0;
      return salary / (WEEKS * HOURS);
    }
    return num(form, "rate");
  }

  function processCost(touches, minutes, rate, people) {
    return Number(touches) * (Number(minutes) / 60) * Number(rate) * LOAD * Number(people) * WEEKS;
  }

  var CTAS = {
    app: { href: "https://app.noetfield.com/", label: "Open the app" },
    readiness: { href: "https://www.noetfield.com/copilot/pilot/", label: "Copilot pilot" },
    brief: { href: "https://www.noetfield.com/trust-brief/", label: "Trust Brief" },
    intake: { href: "https://www.noetfield.com/trust-brief/intake/", label: "Trust Brief intake" },
    calculator: { href: "https://sourcea.app/calculator", label: "Full process-cost calculator" },
    tools: { href: "/tools/", label: "See the other checks" },
    acceptance: { href: "/tools/who-accepted/", label: "Check output acceptance" },
    review: { href: "/tools/workflow-review/", label: "Discuss one consequential workflow" },
  };

  function compute(tool, form) {
    if (tool === "quiet-leak" || tool === "handoff") {
      var cost = processCost(num(form, "touches"), num(form, "minutes"), hourly(form), num(form, "people"));
      var verb = tool === "handoff" ? "re-explaining this" : "this process";
      if (cost < HOBBY) {
        return {
          kind: "leave",
          amount: money(cost) + " / year",
          headline: "Leave it alone.",
          body: "Under $3,000 a year, automating " + verb + " is a hobby, not an investment. The page says that out loud instead of selling you a fix.",
          extra: "Count one real day before you trust the estimate. Validate the count with one observed working day.",
          cta: tool === "handoff" ? "tools" : "calculator",
        };
      }
      if (cost < 15000) {
        return {
          kind: "look",
          amount: money(cost) + " / year",
          headline: "Real money. Still not a platform.",
          body: "Price one leak first. If the number is real, start with one named goal and a check that can fail.",
          extra: "",
          cta: "app",
        };
      }
      return {
        kind: "act",
        amount: money(cost) + " / year",
        headline: "This leak is large enough to name.",
        body: "The time-cost estimate is material enough to validate. Check which steps are avoidable, who owns the workflow, and what a defensible acceptance test would be before commissioning a change.",
        extra: "This is cost of time, not a forecast of savings.",
        cta: "review",
      };
    }

    if (tool === "meeting-tax") {
      var meetings = num(form, "meetings");
      var minutes = num(form, "minutes");
      var people = num(form, "people");
      var cost = meetings * (minutes / 60) * hourly(form) * LOAD * people * WEEKS;
      if (cost < HOBBY) {
        return {
          kind: "leave",
          amount: money(cost) + " / year",
          headline: "Leave the meeting.",
          body: "Under $3,000 a year this standing meeting is cheaper than the politics of cancelling it. Do not buy software to fix a calendar.",
          extra: "If it has no decision and no named owner, cancel it. That is free.",
          cta: "tools",
        };
      }
      if (meetings >= 2 && people >= 6 && minutes >= 30) {
        return {
          kind: "act",
          amount: money(cost) + " / year",
          headline: "This is a payroll line, not a ritual.",
          body: "A named owner, a decision, or it comes off the calendar. Software will not save a meeting that produces no receipt.",
          extra: "",
          cta: "app",
        };
      }
      return {
        kind: "look",
        amount: money(cost) + " / year",
        headline: "Cut the room or cut the minutes first.",
        body: "Halve the invite list for two weeks and keep this page open. If the work still happens, the extra people were the leak.",
        extra: "",
        cta: "app",
      };
    }

    if (tool === "ai-spend") {
      var monthly = Math.max(0, num(form, "monthly"));
      var share = Math.min(100, Math.max(0, num(form, "attributed"))) / 100;
      var teams = Math.max(1, num(form, "teams") || 1);
      var named = sel(form, "named") === "yes";
      var annual = monthly * (1 - share) * 12;
      var amount = money(annual) + " / year unattributed";
      if (monthly < 1500 && teams <= 1) {
        return {
          kind: "leave",
          amount: amount,
          headline: "Leave it alone.",
          body: "Under about $1,500 a month and one team, a spreadsheet is enough. Do not buy a governance stack for a hobby.",
          extra: "",
          cta: "tools",
        };
      }
      if (named && share > 0.8) {
        return {
          kind: "leave",
          amount: amount,
          headline: "You already have the bones.",
          body: "At least 80% of spend has named-workflow attribution and there is a named accepter. Improve the remaining mapping in your current process before considering new software.",
          extra: "",
          cta: "app",
        };
      }
      if (share <= 0.8) {
        return {
          kind: "act",
          amount: amount,
          headline: "At least 20% of the bill is unattributed.",
          body: "Map the unexplained portion to named workflows and owners before expanding spend. This is attribution exposure, not proven waste or recoverable savings.",
          extra: "This model does not include purchases outside the entered invoice; never present unattributed spend as money that can be saved.",
          cta: "review",
        };
      }
      return {
        kind: "look",
        amount: amount,
        headline: "Attribute more before you buy more.",
        body: "Spend is large enough to care. The next honest step is a named workflow and a named accepter, not another seat.",
        extra: "",
        cta: "app",
      };
    }

    if (tool === "shadow-ai") {
      var people = Math.max(0, num(form, "people"));
      var personal = Math.max(0, num(form, "personal"));
      var licensed = Math.max(0, num(form, "licensed"));
      var owner = sel(form, "owner") === "yes";
      var shadow = people * personal * 12;
      var amount = money(shadow) + " / year off the invoice";
      if (people <= 2 && personal <= 25) {
        return {
          kind: "leave",
          amount: amount,
          headline: "Leave it alone.",
          body: "Two people on a personal plan is not a shadow-IT program. Ask them which workflow they are using it for. Stop there.",
          extra: "",
          cta: "tools",
        };
      }
      if (!owner && shadow >= Math.max(licensed * 12 * 0.25, 3000)) {
        return {
          kind: "act",
          amount: amount,
          headline: "Finance is looking at the wrong bill.",
          body: "The unofficial line is large enough to name, and nobody owns it. Count personal tools next to the licensed invoice before you add seats.",
          extra: "This page does not store names. Write the owner down in your own notes.",
          cta: "readiness",
        };
      }
      return {
        kind: "look",
        amount: amount,
        headline: "Put one owner on the unofficial line.",
        body: "Licensed spend is " + money(licensed * 12) + " a year. Personal spend is the number above. Show both in the same meeting.",
        extra: "",
        cta: "app",
      };
    }

    if (tool === "who-accepted") {
      var deliverables = Math.max(0, num(form, "deliverables"));
      var signed = Math.min(100, Math.max(0, num(form, "signed"))) / 100;
      var minutes = Math.max(0, num(form, "minutes"));
      var redo = deliverables * (1 - signed) * (minutes / 60) * hourly(form) * LOAD * WEEKS;
      var amount = money(redo) + " / year modeled unsigned-item rework";
      var replay = sel(form, "replay") === "yes";
      if (signed >= 0.9 && replay) {
        return {
          kind: "leave",
          amount: amount,
          headline: "Leave it alone.",
          body: "A named signer and a replayable why. You do not need another copilot. Keep the receipt. Stop shopping.",
          extra: "",
          cta: "tools",
        };
      }
      if (signed < 0.5 || !replay) {
        return {
          kind: "act",
          amount: amount,
          headline: "That is a chat log, not a process.",
          body: "Name who accepts, keep the reason, and let a check fail. One real goal in the open alpha is enough to try that.",
          extra: "Illustrative only: assumes every unsigned item requires the entered redo minutes. Measure actual rework before treating this as a cost.",
          cta: "review",
        };
      }
      return {
        kind: "look",
        amount: amount,
        headline: "Close the replay gap.",
        body: "Signing without a why still fails a board question. Record the pass/fail reason before you buy more seats.",
        extra: "",
        cta: "app",
      };
    }

    if (tool === "crm-followup") {
      var openLeads = Math.max(0, num(form, "open"));
      var owned = Math.min(100, Math.max(0, num(form, "owned"))) / 100;
      var minutes = Math.max(0, num(form, "minutes"));
      var orphans = openLeads * (1 - owned);
      var cost = orphans * (minutes / 60) * hourly(form) * LOAD * WEEKS;
      var replay = sel(form, "replay") === "yes";
      var amount = Math.round(orphans) + " orphans · " + money(cost) + " / year to work them weekly";
      if (openLeads <= 40 && owned >= 0.8 && replay) {
        return {
          kind: "leave",
          amount: amount,
          headline: "Leave the CRM alone.",
          body: "A named owner, a next date, and a replayable last action. Spreadsheet or HubSpot as-is is enough. Do not buy another CRM.",
          extra: "People count CRM records and forget the inbox. If the real pipeline is WhatsApp, name that before you migrate.",
          cta: "tools",
        };
      }
      if (cost < HOBBY) {
        return {
          kind: "leave",
          amount: amount,
          headline: "Leave it alone.",
          body: "Under $3,000 a year, working those orphans is a hobby, not a CRM project. Put a next date on the open ones. Stop shopping.",
          extra: "",
          cta: "tools",
        };
      }
      if (owned < 0.5 || !replay) {
        return {
          kind: "act",
          amount: amount,
          headline: "That is a graveyard, not a pipeline.",
          body: "Name an owner and a next date on the open pile before you buy a migration. Moving a card is not a follow-up.",
          extra: "A follow-up is a message a human sent, with a date you can open later.",
          cta: "app",
        };
      }
      return {
        kind: "look",
        amount: amount,
        headline: "Close the orphan pile before you migrate.",
        body: "You already have owners on most records. The leak is the rest. Put a next date on those before you change systems.",
        extra: "",
        cta: "app",
      };
    }

    if (tool === "copilot-seats") {
      var licensed = Math.max(0, num(form, "licensed"));
      var used = Math.min(licensed, Math.max(0, num(form, "used")));
      var hours = Math.max(0, num(form, "hours"));
      var wage = hourly(form);
      var seat = Math.max(0, num(form, "seat"));
      var unused = Math.max(0, licensed - used);
      var licenseExposure = unused * seat;
      var usageTimeCost = used * hours * wage * LOAD * WEEKS;
      var amount = money(licenseExposure) + " unused-seat license exposure · " +
        money(usageTimeCost) + " estimated in-tool labor / year";
      if (unused < 10 && licensed <= 20) {
        return {
          kind: "leave",
          amount: amount,
          headline: "Start with seat adoption, not a control plane.",
          body: "Review license renewals and enablement first. Usage hours do not establish waste, policy failure, or a missing decision trail.",
          extra: "The second figure estimates payroll time while using the tool, not additional spend or savings.",
          cta: "acceptance",
        };
      }
      if (used >= 10 && hours >= 2) {
        return {
          kind: "look",
          amount: amount,
          headline: "You have usage. Now check acceptance separately.",
          body: "A seat count cannot tell whether outputs were reviewed. Check who accepted the last consequential result and whether the reason can be replayed.",
          extra: "Unused-seat exposure is only potentially avoidable if license terms permit cancellation or reassignment.",
          cta: "acceptance",
        };
      }
      return {
        kind: "look",
        amount: amount,
        headline: "Separate license adoption from output assurance.",
        body: "Validate last-week usage and license terms. To assess governance, inspect named sign-off and the decision evidence—not time in a sidebar.",
        extra: "The estimated in-tool labor figure is neither ungoverned cost nor proven waste.",
        cta: "acceptance",
      };
    }

    if (tool === "board-five") {
      var n =
        (checked(form, "workflow") ? 1 : 0) +
        (checked(form, "owner") ? 1 : 0) +
        (checked(form, "spend") ? 1 : 0) +
        (checked(form, "failed") ? 1 : 0) +
        (checked(form, "accepted") ? 1 : 0);
      if (n <= 1) {
        return {
          kind: "leave",
          amount: n + " / 5",
          headline: "Do not buy.",
          body: "You are not ready for a diagnostic. Name the workflow and the owner first. Open the app if you want one real goal with a check that can fail.",
          extra: "",
          cta: "app",
        };
      }
      if (n <= 3) {
        return {
          kind: "look",
          amount: n + " / 5",
          headline: "Procurement may need a file. You do not need a tour.",
          body: "Copilot Readiness is the pack that can be filed. The missing yeses are still the work: spend, last failure, or who accepted.",
          extra: "",
          cta: "readiness",
        };
      }
      return {
        kind: "act",
        amount: n + " / 5",
        headline: "Trust Brief only if you need a board memo.",
        body: "You can already answer the room. Buy a memo if the board needs paper. Do not buy another copilot to feel busy.",
        extra: "",
        cta: "intake",
      };
    }

    return null;
  }

  function warn(tool, form) {
    var rate = hourly(form);
    if (sel(form, "pay") !== "salary" && num(form, "rate") >= 250) {
      return "That hourly rate looks like an annual salary pasted into the wrong box. Switch to annual salary, or check the number.";
    }
    if (sel(form, "pay") === "salary" && num(form, "salary") > 0 && num(form, "salary") < 20000) {
      return "That annual salary is unusually low. If you meant an hourly rate, switch the pay box.";
    }
    if ((tool === "quiet-leak" || tool === "handoff") && num(form, "touches") > 80) {
      return "More than 80 touches a week is possible. Count one real day before you trust this.";
    }
    if (tool === "crm-followup" && num(form, "open") > 5000) {
      return "That looks like the whole contact list. Count open leads only, not every record in the CRM.";
    }
    if (tool === "meeting-tax" && num(form, "people") > 20) {
      return "A room that large is usually two meetings stacked. Split the invite list and price each one.";
    }
    if (rate > 0 && rate < 15) {
      return "Loaded cost uses 1.3× this rate. If contractors invoice higher, type the invoice rate.";
    }
    return "";
  }

  function formula(tool, form) {
    var rate = hourly(form);
    if (tool === "quiet-leak" || tool === "handoff") {
      return (
        num(form, "touches") +
        " × (" +
        num(form, "minutes") +
        " ÷ 60) × " +
        money(rate) +
        "/hr × 1.3 × " +
        num(form, "people") +
        " × 48 weeks"
      );
    }
    if (tool === "meeting-tax") {
      return (
        num(form, "meetings") +
        " meetings × (" +
        num(form, "minutes") +
        " ÷ 60) × " +
        num(form, "people") +
        " people × " +
        money(rate) +
        "/hr × 1.3 × 48"
      );
    }
    if (tool === "shadow-ai") {
      return num(form, "people") + " people × " + money(num(form, "personal")) + "/mo × 12";
    }
    if (tool === "who-accepted") {
      return (
        "unsigned share × " +
        num(form, "deliverables") +
        " / week × " +
        num(form, "minutes") +
        " min × " +
        money(rate) +
        "/hr × 1.3 × 48"
      );
    }
    if (tool === "crm-followup") {
      var ownedShare = Math.min(100, Math.max(0, num(form, "owned"))) / 100;
      var orphanCount = Math.max(0, num(form, "open")) * (1 - ownedShare);
      return (
        Math.round(orphanCount) +
        " orphans × (" +
        num(form, "minutes") +
        " ÷ 60) × " +
        money(rate) +
        "/hr × 1.3 × 48"
      );
    }
    return "";
  }

  function applyPreset(form, raw) {
    var data;
    try {
      data = JSON.parse(raw);
    } catch {
      return;
    }
    Object.keys(data).forEach(function (key) {
      var el = form.elements[key];
      if (!el) return;
      if (el.type === "checkbox") el.checked = !!data[key];
      else el.value = data[key];
    });
    if (Object.keys(data).length === 0) {
      Array.prototype.forEach.call(form.elements, function (el) {
        if (el.type === "checkbox") el.checked = false;
      });
    }
  }

  function applyParams(form) {
    var params = new URLSearchParams(window.location.search);
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name || !params.has(el.name)) return;
      if (el.type === "checkbox") el.checked = params.get(el.name) === "1" || params.get(el.name) === "true";
      else el.value = params.get(el.name);
    });
  }

  function shareUrl(form) {
    var url = new URL(window.location.href);
    url.searchParams.delete("embed");
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name) return;
      if (el.type === "checkbox") url.searchParams.set(el.name, el.checked ? "1" : "0");
      else url.searchParams.set(el.name, String(el.value || ""));
    });
    return url.toString();
  }

  function flash(btn, text) {
    if (!btn) return;
    var prior = btn.textContent;
    btn.textContent = text;
    setTimeout(function () {
      btn.textContent = prior;
    }, 1600);
  }

  function syncPay(form) {
    var mode = sel(form, "pay") || "hourly";
    form.querySelectorAll("[data-pay-field]").forEach(function (el) {
      el.hidden = el.getAttribute("data-pay-field") !== mode;
    });
    var derived = form.querySelector("[data-derived-hourly]");
    if (derived && mode === "salary") {
      var h = hourly(form);
      derived.textContent = h > 0 ? "That is " + money(h) + " / hour before the 1.3 load." : "";
    }
  }

  function render(tool, form) {
    var result = compute(tool, form);
    if (!result) return;
    var box = document.getElementById("nf-tools-result");
    var amount = document.querySelector("[data-result-amount]");
    var headline = document.querySelector("[data-result-headline]");
    var body = document.querySelector("[data-result-body]");
    var extra = document.querySelector("[data-result-extra]");
    var cta = document.querySelector("[data-result-cta]");
    var formulaEl = document.querySelector("[data-result-formula]");
    var warnEl = document.querySelector("[data-result-warn]");
    var blurbEl = document.querySelector("[data-result-blurb]");
    if (box) box.setAttribute("data-kind", result.kind);
    if (amount) {
      amount.hidden = false;
      amount.textContent = result.amount;
    }
    if (headline) headline.textContent = result.headline;
    if (body) body.textContent = result.body;
    if (extra) {
      extra.textContent = result.extra || "";
      extra.hidden = !result.extra;
    }
    var dest = CTAS[result.cta] || CTAS.tools;
    if (cta) {
      cta.setAttribute("href", dest.href);
      cta.textContent = dest.label;
    }
    var liveFormula = formula(tool, form);
    if (formulaEl) {
      formulaEl.textContent = liveFormula;
      formulaEl.hidden = !liveFormula;
    }
    var warning = warn(tool, form);
    if (warnEl) {
      warnEl.textContent = warning;
      warnEl.hidden = !warning;
    }
    var blurb =
      result.amount +
      " · " +
      result.headline +
      " " +
      result.body +
      " (" +
      NOTICE +
      ") " +
      shareUrl(form);
    if (blurbEl) blurbEl.value = blurb;
    // Do not post calculation amounts to third-party embedding pages.

  }

  function bootEmbedBlocks() {
    document.querySelectorAll("[data-embed-src]").forEach(function (block) {
      var src = block.getAttribute("data-embed-src");
      var code =
        '<iframe src="' +
        src +
        '" title="Noetfield tool" width="100%" height="820" style="border:0;border-radius:12px" loading="lazy"></iframe>';
      var slot = block.querySelector("code");
      if (slot) slot.textContent = code;
      var btn = block.querySelector("[data-copy-embed]");
      if (btn) {
        btn.addEventListener("click", function () {
          navigator.clipboard.writeText(code).then(function () {
            flash(btn, "Copied");
          }).catch(function () {
            window.prompt("Copy this embed", code);
          });
        });
      }
    });
  }

  function boot() {
    var params = new URLSearchParams(window.location.search);
    if (params.get("embed") === "1") document.body.classList.add("nf-tools--embed");
    bootEmbedBlocks();
    var tool = document.body.getAttribute("data-tool") || "";
    var form = document.getElementById("nf-tools-form");
    if (!form) return;
    applyParams(form);
    syncPay(form);
    render(tool, form);
    form.addEventListener("input", function () {
      syncPay(form);
      render(tool, form);
    });
    form.addEventListener("change", function () {
      syncPay(form);
      render(tool, form);
    });
    form.addEventListener("submit", function (event) {
      event.preventDefault();
    });
    document.querySelectorAll("[data-preset]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        applyPreset(form, btn.getAttribute("data-preset") || "{}");
        syncPay(form);
        render(tool, form);
      });
    });
    document.querySelectorAll("[data-halve]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var field = btn.getAttribute("data-halve");
        var el = form.elements[field];
        if (!el) return;
        el.value = String(Math.max(0, Number(el.value || 0) / 2));
        render(tool, form);
      });
    });
    var share = document.getElementById("nf-tools-share");
    if (share) {
      share.addEventListener("click", function () {
        var href = shareUrl(form);
        navigator.clipboard.writeText(href).then(function () {
          flash(share, "Link copied");
        }).catch(function () {
          window.prompt("Copy this link", href);
        });
      });
    }
    var copy = document.getElementById("nf-tools-copy");
    if (copy) {
      copy.addEventListener("click", function () {
        var blurb = document.querySelector("[data-result-blurb]");
        var text = (blurb && blurb.value) || "";
        navigator.clipboard.writeText(text).then(function () {
          flash(copy, "Copied");
        });
      });
    }
    var printBtn = document.getElementById("nf-tools-print");
    if (printBtn) {
      printBtn.addEventListener("click", function () {
        window.print();
      });
    }
  }

  window.NF_TOOLS_MATH = {
    LOAD: LOAD,
    WEEKS: WEEKS,
    HOURS: HOURS,
    money: money,
    processCost: processCost,
    compute: compute,
    hourly: hourly,
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();


/* Agent Integration Evidence Check: the server invokes the original specialist. */
(function () {
  if (typeof document === "undefined" || typeof document.getElementById !== "function") return;
  const form = document.getElementById("nfAgentEvidence");
  if (!form) return;
  const status = document.getElementById("nfAgentEvidenceStatus");
  const result = document.getElementById("nfAgentEvidenceResult");
  const button = form.querySelector('button[type="submit"]');
  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    button.disabled = true; result.hidden = true;
    status.textContent = "Checking evidence…";
    try {
      const observed = Array.from(form.querySelectorAll("[data-evidence]"), (el) => {
        const id = el.dataset.evidence;
        const ref = el.value.trim();
        return {id, passed: form.elements[id].checked, ...(ref ? {evidence_ref: ref} : {})};
      });
      const res = await fetch("https://platform.noetfield.com/api/agent-integration-evidence-check", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({observed}), signal:AbortSignal.timeout(12000)
      });
      if (!res.ok) throw new Error("Request failed");
      const out = await res.json();
      if (out.operation !== "reference_feature_coverage" || out.execution !== "COMPLETED" || out.independent_verification !== false || !Array.isArray(out.result?.missing) || !Number.isFinite(out.result?.coverage)) throw new Error("Invalid receipt");
      document.getElementById("nfAgentEvidenceScore").textContent = Math.round(out.result.coverage * 10000) / 100 + "% — caller-reported evidence only.";
      const list = document.getElementById("nfAgentEvidenceMissing"); list.replaceChildren();
      out.result.missing.forEach(id => { const li = document.createElement("li"); li.textContent = "Missing evidence: " + id.replaceAll("_"," "); list.append(li); });
      document.getElementById("nfAgentEvidenceReceipt").textContent = "Input SHA-256: " + out.input_sha256 + " | Machine source: " + out.source_commit;
      result.hidden = false; status.textContent = "Assessment completed.";
    } catch (_) { status.textContent = "Assessment unavailable or input invalid. Check your identifiers or retry. No assessment was completed."; }
    finally { button.disabled = false; }
  });
})();
