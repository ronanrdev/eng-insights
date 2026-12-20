// Draws each <canvas data-series-url> as a stacked bar chart, weekly or monthly.
"use strict";

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function periodLabel(iso, period, withYear) {
  const options = { month: "short", timeZone: "UTC" };
  if (period === "week") options.day = "numeric";
  if (period === "month" || withYear) options.year = "numeric";
  return new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", options);
}

function draw(canvas, data) {
  const count = data.periods.length;
  const bar = (label, values, color) => ({
    label,
    data: values,
    backgroundColor: color,
    borderColor: css("--surface"),
    // Gaps between segments, unless the bars are too thin to spare the pixels.
    borderWidth: count > 60 ? 0 : 1,
    borderSkipped: false,
    maxBarThickness: 32,
  });
  // Stack in palette order: neighbouring colours were chosen to be easy to tell apart.
  const datasets = [...data.series]
    .sort((a, b) => (a.color_slot ?? 99) - (b.color_slot ?? 99))
    .map((s) => bar(s.name, s.commits, css(`--series-${s.color_slot ?? "other"}`)));
  if (data.other) datasets.push(bar("Other", data.other.commits, css("--series-other")));

  const ink = css("--muted");
  const axis = (text) => ({ stacked: true, title: { display: true, text, color: ink } });
  return new Chart(canvas, {
    type: "bar",
    data: { labels: data.periods.map((p) => periodLabel(p, data.period, count > 60)), datasets },
    options: {
      animation: false,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: {
        x: { ...axis(data.period === "month" ? "Month" : "Week starting"), grid: { display: false }, ticks: { color: ink, maxRotation: 0, autoSkipPadding: 16 } },
        y: { ...axis("Commits"), beginAtZero: true, grid: { color: css("--grid") }, ticks: { color: ink, precision: 0 } },
      },
      plugins: {
        legend: { display: datasets.length > 1, position: "bottom", labels: { color: css("--text"), boxWidth: 12, boxHeight: 12 } },
        tooltip: { filter: (item) => item.raw > 0, itemSort: (a, b) => b.raw - a.raw },
      },
    },
  });
}

for (const canvas of document.querySelectorAll("canvas[data-series-url]")) {
  fetch(canvas.dataset.seriesUrl)
    .then((response) => {
      if (!response.ok) throw new Error(response.statusText);
      return response.json();
    })
    .then((data) => {
      let chart = draw(canvas, data);
      matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
        chart.destroy();
        chart = draw(canvas, data);
      });
    })
    .catch(() => {
      canvas.parentElement.textContent = "The chart could not be loaded. The table below has the numbers.";
    });
}
