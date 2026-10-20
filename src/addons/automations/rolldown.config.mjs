import { defineConfig } from "rolldown";
import postcss from "rollup-plugin-postcss";
import { globSync } from 'tinyglobby';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const addonRoot = path.dirname(fileURLToPath(import.meta.url));
const assetsRoot = path.join(addonRoot, 'presentation/assets');
const tsRoot = path.join(assetsRoot, 'ts');
const tsGlob = path.join(tsRoot, '**/*.ts').split(path.sep).join('/');

export default defineConfig({
  input: Object.fromEntries(
    globSync(tsGlob).map((file) => {
      const withoutExtension = file.slice(0, file.length - path.extname(file).length);
      return [
        'ts/' + path.relative(tsRoot, withoutExtension).split(path.sep).join('/'),
        path.resolve(file),
      ];
    }),
  ),
  output: {
    dir: path.join(addonRoot, 'web/out'),
    format: "esm",
    entryFileNames: "[name].js",
    chunkFileNames: "chunks/[name]-[hash].js",
    minify: true,
  },
  moduleTypes: {
    ".css": "js",
  },
  plugins: [
    postcss({
      extract: "css/automations.css",
      minimize: true,
    }),
  ],
});
