// Adds the recorded answers to dist/, and lets GitHub Pages open links to inner pages.
import { copyFileSync, cpSync, existsSync, mkdirSync, readdirSync } from "node:fs";
import { dirname } from "node:path";

cpSync("demo/data", "dist/demo", { recursive: true });

// GitHub Pages answers /runs/1 with runs/1.html. Without that file it sends 404.html, which opens the
// page too, but with an error status that search engines and link previews take seriously.
const pages = ["evaluation"];
for (const kind of ["workspaces", "papers", "comparisons", "plans", "projects", "runs"]) {
  const folder = `demo/data/${kind}`;
  if (!existsSync(folder)) continue;
  for (const file of readdirSync(folder)) {
    if (!file.endsWith(".json")) continue;
    const page = `${kind}/${file.slice(0, -".json".length)}`;
    pages.push(page);
    // A run also has a folder, for its report. A host that prefers the folder then finds the run in it.
    if (existsSync(`demo/data/${page}/report.json`)) pages.push(`${page}/index`, `${page}/report`);
  }
}
for (const page of pages) {
  mkdirSync(dirname(`dist/${page}`), { recursive: true });
  copyFileSync("dist/index.html", `dist/${page}.html`);
}
copyFileSync("dist/index.html", "dist/404.html");
