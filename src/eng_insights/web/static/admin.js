// Finding and choosing people on the admin screens.
"use strict";

const filter = document.getElementById("filter");
if (filter) {
  const rows = [...document.querySelectorAll(".people .scroll > *")];
  const boxes = [...document.querySelectorAll(".people .scroll input[type=checkbox]")];
  const search = () => {
    const wanted = filter.value.trim().toLowerCase();
    for (const row of rows) row.hidden = !row.textContent.toLowerCase().includes(wanted);
  };
  const count = () => {
    document.getElementById("chosen").textContent = `${boxes.filter((box) => box.checked).length} chosen`;
  };
  filter.hidden = false;
  filter.addEventListener("input", search);
  // Enter in the search box should not submit the form.
  filter.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
  document.querySelector(".people").addEventListener("change", count);
  // The browser may have restored earlier choices.
  window.addEventListener("pageshow", () => { search(); count(); });
}
