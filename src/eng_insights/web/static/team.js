// The team graph: one named point per member, with lines at the team's median.
"use strict";

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const round = (value) => value.toLocaleString("en-GB", { maximumFractionDigits: 1 });

const shown = (metric, value) => metric.logarithmic ? Math.max(1, value) : value;

// Tints the better half of both axes and draws the medians, behind the points.
const quadrants = {
  id: "quadrants",
  beforeDatasetsDraw({ ctx, chartArea: area, scales }, _args, { data }) {
    if (data.x.median === null) return;
    const x = scales.x.getPixelForValue(shown(data.x, data.x.median));
    const y = scales.y.getPixelForValue(shown(data.y, data.y.median));
    ctx.save();
    ctx.fillStyle = css("--link");
    ctx.globalAlpha = 0.07;
    ctx.fillRect(x, area.top, area.right - x, y - area.top);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = css("--muted");
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(x, area.top); ctx.lineTo(x, area.bottom);
    ctx.moveTo(area.left, y); ctx.lineTo(area.right, y);
    ctx.stroke();
    ctx.restore();
  },
};

// Writes names beside points, leaving out any that would cover something else.
const names = {
  id: "names",
  afterDatasetsDraw(chart) {
    const { ctx, width, chartArea: area } = chart;
    const points = chart.getDatasetMeta(0).data;
    const taken = points.map((p) => [p.x - 7, p.y - 7, p.x + 7, p.y + 7]);
    const free = (a) => a[0] >= area.left && a[2] <= width && a[1] >= 0 && a[3] <= area.bottom &&
      taken.every((b) => a[2] <= b[0] || a[0] >= b[2] || a[3] <= b[1] || a[1] >= b[3]);
    ctx.save();
    ctx.font = "13px system-ui, sans-serif";
    ctx.fillStyle = css("--text");
    ctx.textBaseline = "middle";
    // An outline in the background colour keeps names readable over the lines.
    ctx.strokeStyle = css("--surface");
    ctx.lineWidth = 4;
    ctx.lineJoin = "round";
    points.forEach((p, n) => {
      const name = chart.data.datasets[0].data[n].name;
      const w = ctx.measureText(name).width;
      const spots = [[p.x + 10, p.y], [p.x - 10 - w, p.y], [p.x - w / 2, p.y - 17], [p.x - w / 2, p.y + 17]];
      for (const [left, middle] of spots) {
        const box = [left, middle - 8, left + w, middle + 8];
        if (!free(box)) continue;
        taken.push(box);
        ctx.strokeText(name, left, middle);
        ctx.fillText(name, left, middle);
        break;
      }
    });
    ctx.restore();
  },
};

// 1, 2, 5, 10, 20, 50... up to 50 million.
const STEPS = Array.from({ length: 24 }, (_, n) => [1, 2, 5][n % 3] * 10 ** Math.floor(n / 3));
const stepBelow = (value) => STEPS.findLast((s) => s <= value) ?? 1;
const stepAbove = (value) => STEPS.find((s) => s >= value) ?? STEPS.at(-1);

function draw(canvas, data) {
  const ink = css("--muted");
  const range = (key) => {
    const values = data.members.map((member) => Math.max(1, member[key]));
    // Round steps (1, 2, 5, 10, 20...) either side of the values, with some room for the points.
    return { min: stepBelow(Math.min(...values) / 1.2), max: stepAbove(Math.max(...values) * 1.2) };
  };
  const axis = (key, { label, unit, better, logarithmic }) => ({
    reverse: better === "low",
    ...(logarithmic ? { type: "logarithmic", ...range(key) } : { beginAtZero: true, grace: "8%" }),
    title: { display: true, text: label, color: ink },
    grid: { color: css("--grid") },
    afterBuildTicks: (scale) => {
      if (logarithmic) scale.ticks = STEPS.filter((s) => s >= scale.min && s <= scale.max).map((s) => ({ value: s }));
    },
    ticks: { color: ink, autoSkip: !logarithmic, callback: (value) => round(value) + unit },
  });
  const value = (metric, number) => `${metric.label}: ${round(number)}${metric.unit}`;
  return new Chart(canvas, {
    type: "scatter",
    // A logarithmic axis cannot show 0, so such points sit at 1. The tooltip has the real value.
    data: { datasets: [{ data: data.members.map((m) => ({ ...m, real: m, x: shown(data.x, m.x), y: shown(data.y, m.y) })), clip: false, pointRadius: 6, pointHoverRadius: 8, pointHitRadius: 10, backgroundColor: css("--link"), borderColor: css("--surface"), borderWidth: 2, hoverBorderWidth: 2 }] },
    options: {
      animation: false,
      maintainAspectRatio: false,
      layout: { padding: { top: 10, right: 12 } },
      scales: { x: axis("x", data.x), y: axis("y", data.y) },
      plugins: {
        legend: { display: false },
        quadrants: { data },
        tooltip: {
          displayColors: false,
          callbacks: {
            label: ({ raw }) => [raw.name, value(data.x, raw.real.x), value(data.y, raw.real.y)],
          },
        },
      },
    },
    plugins: [quadrants, names],
  });
}

for (const canvas of document.querySelectorAll("canvas[data-scatter-url]")) {
  fetch(canvas.dataset.scatterUrl)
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

// Choosing an axis updates the page straight away, so the button is not needed.
const axes = document.querySelector("form.axes");
if (axes) {
  axes.querySelector("button").hidden = true;
  let [x, y] = [axes.x.value, axes.y.value];
  axes.addEventListener("change", () => {
    // Choosing the measure on the other axis swaps the two.
    if (axes.x.value === axes.y.value) {
      if (axes.x.value !== x) axes.y.value = x;
      else axes.x.value = y;
    }
    [x, y] = [axes.x.value, axes.y.value];
    axes.submit();
  });
}
