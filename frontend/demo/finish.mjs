// Adds the recorded answers to dist/, and lets GitHub Pages open links to inner pages.
import { copyFileSync, cpSync } from "node:fs";

cpSync("demo/data", "dist/demo", { recursive: true });
copyFileSync("dist/index.html", "dist/404.html");
