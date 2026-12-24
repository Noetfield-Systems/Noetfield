(function () {
   "use strict";

   var el = function (id) { return document.getElementById(id); };

   function wireTabs(tabs, panel, onSelect) {
     if (!tabs.length || !panel) return function () {};

     function select(index, moveFocus) {
       for (var i = 0; i < tabs.length; i += 1) {
         var on = i === index;
         tabs[i].setAttribute("aria-selected", on ? "true" : "false");
         tabs[i].setAttribute("tabindex", on ? "0" : "-1");
       }
       panel.setAttribute("aria-labelledby", tabs[index].id);
       onSelect(index);
       if (moveFocus) tabs[index].focus();
     }

     for (var t = 0; t < tabs.length; t += 1) {
       (function (i) {
         tabs[i].addEventListener("click", function () { select(i, false); });
         tabs[i].addEventListener("keydown", function (e) {
           var last = tabs.length - 1;
           var next = null;
           if (e.key === "ArrowRight" || e.key === "ArrowDown") next = i === last ? 0 : i + 1;
           else if (e.key === "ArrowLeft" || e.key === "ArrowUp") next = i === 0 ? last : i - 1;
           else if (e.key === "Home") next = 0;
           else if (e.key === "End") next = last;
           if (next !== null) { e.preventDefault(); select(next, true); }
         });
       })(t);
     }
     return select;
   }

   /* ---- 02 · product walkthrough ---- */
   var CHAIN = [
     { num: "01", title: "State a goal",
       body: "Work starts from a scoped request, not an open prompt. Who asked, what outcome qualifies, and which workflow class applies is recorded before any worker runs.",
       control: "Goal contract\nWorkflow class assignment",
       failure: "No scoped goal, no execution. The request is refused, logged, and returned." },
     { num: "02", title: "Plan · roles · budget",
       body: "The system structures the goal into tasks with roles, policy, spend and time budget, and the context workers are allowed to see. You confirm the plan before work begins.",
       control: "Policy resolution\nBudget and scope fencing",
       failure: "Envelope cannot be resolved, so the run stops safely before work begins." },
     { num: "03", title: "The team runs",
       body: "Probabilistic workers do the work inside that envelope. Engines supply capability, agents act within limits, tools are reachable only where policy permits.",
       control: "Exact-artifact deployment\nStale-executor fencing",
       failure: "Executor out of date or out of bounds gets fenced out; the candidate is discarded." },
     { num: "04", title: "Checks · revision · safe stop",
       body: "A separate verifier judges the candidate against acceptance criteria. You can request changes; repair is bounded, and when the bound is reached the system escalates or stops safely.",
       control: "Separate-verifier acceptance\nBounded repair attempts",
       failure: "Acceptance not met after bounded repair leads to a documented safe stop, not a silent pass." },
     { num: "05", title: "Ship with a receipt",
       body: "A human promotion decision closes the path. The receipt preserves what ran, which authority applied, what failed, how it was repaired, and why promotion was accepted.",
       control: "Human promotion gate\nReceipt promotion",
       failure: "Promotion declined holds the outcome; the receipt is still preserved for inspection." }
   ];

   var chainStep = 0;
   var chainTabs = [].slice.call(document.querySelectorAll(".chain__step"));
   var selectChain = wireTabs(chainTabs, el("chain-pane"), function (i) {
     chainStep = i;
     var node = CHAIN[i];
     el("chain-title").textContent = node.title;
     el("chain-body").textContent = node.body;
     el("chain-control").textContent = node.control;
     el("chain-failure").textContent = node.failure;
     el("chain-counter").textContent = "STEP " + node.num + " / 0" + CHAIN.length;
   });
   if (el("chain-next")) {
     el("chain-next").addEventListener("click", function () {
       selectChain((chainStep + 1) % CHAIN.length, false);
     });
     el("chain-prev").addEventListener("click", function () {
       selectChain((chainStep - 1 + CHAIN.length) % CHAIN.length, false);
     });
   }

   /* ---- 07 · receipt view ---- */
   var receiptBody = el("receipt-body");
   var RECEIPT_HUMAN = receiptBody ? receiptBody.textContent : "";
   var RECEIPT_JSON = [
     "{",
     '  "receipt_id": "rcpt_<id>",',
     '  "runway": "governed-software-change",',
     '  "event": { "authorized": true, "mandate_ref": "<ref>" },',
     '  "authority": { "holder": "<role>", "delegated_limit": "<limit>" },',
     '  "artifact": { "baseline": "<sha>", "exact": true },',
     '  "executor": { "current": true, "fenced": false },',
     '  "verification": {',
     '    "verifier_separate_from_worker": true,',
     '    "attempts": [',
     '      { "n": 1, "result": "fail", "criterion": 2 },',
     '      { "n": 2, "result": "pass", "criterion": 2 }',
     "    ],",
     '    "repair_attempts": 1,',
     '    "repair_bound_reached": false',
     "  },",
     '  "promotion": { "decision": "accepted", "decided_by": "human" },',
     '  "boundary": "a receipt is not certification"',
     "}"
   ].join("\n");

   var rcTabs = [].slice.call(document.querySelectorAll(".receipt__head .tab"));
   wireTabs(rcTabs, receiptBody, function (i) {
     receiptBody.textContent = rcTabs[i].getAttribute("data-view") === "json" ? RECEIPT_JSON : RECEIPT_HUMAN;
   });

   selectChain(0, false);
 })();

(function(){var panel=document.getElementById("technical-overview");function reveal(){var id=location.hash.slice(1);if(!id)return;var target=document.getElementById(id);if(panel&&target&&panel.contains(target)){panel.open=true;target.scrollIntoView();}}window.addEventListener("hashchange",reveal);reveal();})();
