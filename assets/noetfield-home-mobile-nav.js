(function () {
  var button = document.querySelector(".nf-q-menu");
  var nav = document.querySelector(".nf-ins-header .nf-corp-nav");
  var header = document.querySelector(".nf-ins-header");
  if (!button || !nav || !header) return;

  // The compact menu is the canonical navigation at 1070px and below.
  var desktop = window.matchMedia("(min-width: 1071px)");

  function setOpen(open, restoreFocus) {
    button.setAttribute("aria-expanded", String(open));
    button.setAttribute(
      "aria-label",
      open ? "Close main navigation" : "Open main navigation"
    );
    button.textContent = open ? "Close ×" : "Menu ☰";
    nav.dataset.open = String(open);
    nav.setAttribute("aria-hidden", String(!open));
    nav.inert = !open;

    if (restoreFocus) button.focus();
  }

  setOpen(false, false);

  button.addEventListener("click", function () {
    setOpen(button.getAttribute("aria-expanded") !== "true", false);
  });

  nav.addEventListener("click", function (event) {
    if (event.target.closest("a")) setOpen(false, false);
  });

  document.addEventListener("pointerdown", function (event) {
    if (
      button.getAttribute("aria-expanded") === "true" &&
      !header.contains(event.target)
    ) {
      setOpen(false, false);
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && button.getAttribute("aria-expanded") === "true") {
      setOpen(false, true);
    }
  });

  desktop.addEventListener("change", function (event) {
    if (event.matches) setOpen(false, false);
  });
})();
