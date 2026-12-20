// Finding people in the team form.
"use strict";

const filter = document.getElementById("filter");
if (filter) {
  const people = [...document.querySelectorAll(".people .scroll label")];
  filter.hidden = false;
  filter.addEventListener("input", () => {
    const wanted = filter.value.trim().toLowerCase();
    for (const person of people) person.hidden = !person.textContent.toLowerCase().includes(wanted);
  });
  // Enter in the search box should not save the form.
  filter.addEventListener("keydown", (event) => { if (event.key === "Enter") event.preventDefault(); });
  document.querySelector(".people").addEventListener("change", () => {
    const count = people.filter((person) => person.querySelector("input").checked).length;
    document.getElementById("chosen").textContent = `${count} chosen`;
  });
}
