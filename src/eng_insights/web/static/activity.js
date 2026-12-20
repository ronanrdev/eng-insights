// Details for each circle in the activity grid, on hover and on keyboard focus.
"use strict";

const tip = document.getElementById("tip");
const grid = document.querySelector(".grid");

function show(commit) {
  const { subject, detail, when } = commit.dataset;
  [subject, detail, when].forEach((text, n) => { tip.children[n].textContent = text; });
  tip.hidden = false;
  const mark = commit.getBoundingClientRect();
  const left = mark.left + mark.width / 2 - tip.offsetWidth / 2;
  tip.style.left = `${Math.max(8, Math.min(left, document.documentElement.clientWidth - tip.offsetWidth - 8))}px`;
  const above = mark.top - tip.offsetHeight - 6;
  tip.style.top = `${above < 8 ? mark.bottom + 6 : above}px`;
}

if (grid) {
  const update = (event) => {
    const commit = event.target.closest(".commit");
    if (commit) show(commit);
    else tip.hidden = true;
  };
  const hide = () => { tip.hidden = true; };
  grid.addEventListener("mouseover", update);
  grid.addEventListener("focusin", update);
  grid.addEventListener("mouseleave", hide);
  grid.addEventListener("focusout", hide);
  grid.addEventListener("scroll", hide);
  window.addEventListener("scroll", hide);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); });
  // Start at the latest days.
  grid.scrollLeft = grid.scrollWidth;
}
