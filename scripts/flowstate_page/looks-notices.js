// Looks notices: what an answer has not done, or may not do (#2116). Draws only; the server decides.
(function () {
  "use strict";

  const { el } = window.Looks;

  function lines(item) {
    return item.wake_note ? el("p", { class: "notice bad" }, item.wake_note) : null;
  }

  function stuck(item) { return (item.delivery_problem || []).length; }

  // Sent answers that did not arrive, above the card where they cannot fold away.
  function render(box, answered) {
    const rows = answered.filter(stuck);
    box.hidden = !rows.length;
    box.replaceChildren(...rows.map((item) => el("div", { class: "notice-item" },
      el("p", { class: "notice-title" }, `#${item.id} ${item.title || ""}`),
      (item.delivery_problem || []).map((text) => el("p", { class: "notice bad", role: "alert" }, text)))));
  }

  window.LooksNotices = { lines, render };
})();
