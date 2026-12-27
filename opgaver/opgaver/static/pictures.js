// The picture at the top. Flat shapes, drawn to stand on the lower edge.
import { svg } from "./lib.js";

const P = "#ffe3ea", Y = "#f6cb3c", R = "#ee6a55", G = "#58bd82", B = "#a9dcf2", W = "#ffffff", D = "#10282b";
const rect = (x, y, w, ht, fill, rx = 0) => svg("rect", { x, y, width: w, height: ht, fill, rx });
const circle = (cx, cy, r, fill) => svg("circle", { cx, cy, r, fill });
const path = (d, fill, stroke, width = 5) =>
  svg("path", stroke ? { d, fill: fill || "none", stroke, "stroke-width": width, "stroke-linecap": "round", "stroke-linejoin": "round" } : { d, fill });

const SCENES = {
  mountains: () => [circle(300, 45, 22, Y), path("M20 150l90-105 90 105z", B), path("M110 45l28 33-16-6-12 10-12-10-16 6z", W),
    path("M140 150l80-80 80 80z", G), path("M250 150l70-60 70 60z", W)],
  boat: () => [circle(70, 40, 20, Y), path("M190 20v82", 0, W), path("M198 26c38 14 52 42 54 72h-54z", P), path("M182 40c-24 16-36 36-40 58h40z", R),
    path("M126 108h140l-22 28h-96z", W), path("M0 134q24-14 49 0t49 0 49 0 49 0 49 0 49 0 49 0 49 0v16H0z", B)],
  town: () => [circle(340, 36, 16, W),
    ...[[30, 62, R], [96, 84, Y], [162, 50, B], [228, 74, P], [294, 90, G]].flatMap(([x, y, c]) =>
      [rect(x, y, 60, 150 - y, c), path(`M${x - 5} ${y}l35-30 35 30z`, D), rect(x + 10, y + 14, 14, 16, W), rect(x + 36, y + 14, 14, 16, W)])],
  dog: () => [circle(320, 44, 22, Y), path("M0 150c70-26 320-26 390 0z", G), rect(120, 76, 124, 34, R, 17), rect(128, 96, 12, 34, R, 5), rect(148, 96, 12, 34, R, 5),
    rect(206, 96, 12, 34, R, 5), rect(224, 96, 12, 34, R, 5), path("M124 84c-18-4-24-18-22-32", 0, R, 8), circle(250, 66, 22, R), rect(252, 62, 38, 18, R, 9),
    path("M240 52c-14 2-18 22-10 36 10 0 16-14 16-30z", D), circle(258, 60, 3, D), circle(288, 68, 4.5, D)],
  balloon: () => [rect(40, 36, 74, 20, W, 10), rect(268, 78, 90, 22, W, 11), circle(196, 52, 42, P), path("M182 13a42 42 0 0 0 0 78c-14-24-14-54 0-78z", R),
    path("M210 13a42 42 0 0 1 0 78c14-24 14-54 0-78z", R), path("M170 86l16 30M222 86l-16 30", 0, W, 3), rect(184, 114, 24, 20, Y, 4)],
  lighthouse: () => [path("M196 46L0 14v52z", Y), path("M176 150l10-92h28l10 92z", W), path("M183 84h34l3 24h-40zM178 130h44l2 20h-48z", R), rect(182, 40, 36, 18, D, 3),
    path("M180 40l20-18 20 18z", R), path("M110 150c30-26 150-26 180 0z", G), path("M290 60q8-9 16 0 8-9 16 0", 0, W, 3)],
  plants: () => [...[[70, R, 0], [180, Y, 1], [290, B, 2]].flatMap(([x, c, k]) => [
    ...(k === 0 ? [path(`M${x} 104V40M${x} 76c-26 0-32-16-32-26 20 0 32 8 32 26zM${x} 62c24 0 30-14 30-26-18 0-30 8-30 26z`, G, G, 4)]
      : k === 1 ? [rect(x - 13, 34, 26, 74, G, 13), path(`M${x + 12} 82h16V62M${x - 12} 72h-16V54`, 0, G, 10), circle(x, 32, 7, P)]
        : [path(`M${x} 108V58`, 0, G), ...[0, 72, 144, 216, 288].map((a) => circle(x + 15 * Math.sin(a * Math.PI / 180), 44 - 15 * Math.cos(a * Math.PI / 180), 10, P)), circle(x, 44, 9, Y)]),
    path(`M${x - 28} 104h56l-8 46h-40z`, c)])],
  whale: () => [path("M176 44c0-20-20-22-24-12M176 44c0-20 20-22 24-12M176 44v14", 0, W, 4), path("M82 116c0-40 44-58 94-58 60 0 88 26 100 46 8-6 14-18 12-32 12 2 18 10 20 16 6-6 16-10 26-6-2 26-26 48-58 54-20 12-60 16-104 16s-90-6-90-36z", B),
    path("M90 128c30 14 100 16 150 8-20 14-50 18-86 18s-58-8-64-26z", W), circle(118, 104, 4.5, D), path("M0 138q24-12 49 0t49 0 49 0 49 0 49 0 49 0 49 0 49 0v12H0z", W)],
};
const NAMES = Object.keys(SCENES);

export function picture(iso, daily) {
  const n = daily ? Math.floor(Date.parse(iso) / 864e5) : 0;
  return svg("svg", { viewBox: "0 0 390 150", class: "picture", "aria-hidden": "true" }, ...SCENES[NAMES[n % NAMES.length]]());
}
