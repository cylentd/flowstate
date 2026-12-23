// Looks notices: what an answer will not do, or has not done yet (#2116). Draws only; the server decides.
(function () {
  "use strict";

  const { el } = window.Looks;

  function typed(step) {
    if (!step) return null;
    if (!step.line) return el("p", { class: "notice" }, `Typed words may be needed in ${step.where}.`);
    return el("p", { class: "notice" },
      `The page cannot record this yes. Type this line in ${step.where}: `, el("code", { class: "type-line" }, step.line));
  }

  function lines(item) {
    return [item.wake_note ? el("p", { class: "notice bad" }, item.wake_note) : null, typed(item.next_step)];
  }

  function stuck(item) { return (item.delivery_problem || []).length || item.next_step; }

  // Sent answers that did not arrive or still need typed words, above the card where they cannot fold away.
  function render(box, answered) {
    const rows = answered.filter(stuck);
    box.hidden = !rows.length;
    box.replaceChildren(...rows.map((item) => el("div", { class: "notice-item" },
      el("p", { class: "notice-title" }, `#${item.id} ${item.title || ""}`),
      (item.delivery_problem || []).map((text) => el("p", { class: "notice bad", role: "alert" }, text)),
      typed(item.next_step))));
  }

  window.LooksNotices = { lines, render };
})();
