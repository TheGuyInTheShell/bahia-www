import { defineConfig } from "rolldown";
import postcss from "rollup-plugin-postcss";
import { globSync, glob } from 'tinyglobby';
import path from 'path';
import { pathToFileURL } from 'node:url';
import { existsSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { optimizeLodashImports } from "@optimize-lodash/rollup-plugin";

// Stamp para saber si ya limpiamos en modo watch (los refresh de nodemon
// relanzan el proceso; el stamp evita borrar outputs en cada refresh).
const STAMP_FILE = path.resolve(
  `node_modules/.cache/${path.basename(process.cwd())}/.rolldown-clean-stamp`
);

// 1. Buscamos todas las configuraciones de plugins y addons
const subConfigPaths = await glob(
  ['plugins/**/rolldown.config.mjs', 'src/addons/**/rolldown.config.mjs'],
  {
    absolute: true,
    ignore: ['**/node_modules/**']
  }
);

const loadSubConfigs = async () => {
  const configs = await Promise.all(
    subConfigPaths.map(async (configPath) => {
      // Importación dinámica (esencial para archivos .mjs)
      const module = await import(pathToFileURL(configPath).href);
      return module.default;
    })
  );
  return configs.flat(); // Aplanamos en caso de que un sub-config devuelva un array
};

const subConfigs = await loadSubConfigs();

// 2. Configuración base del proyecto
const baseConfig = defineConfig({
  input: Object.fromEntries(
    globSync('src/app/assets/ts/**/*.ts').map((file) => [
      'ts/' + path
        .relative('src/app/assets/ts/', file.slice(0, file.length - path.extname(file).length))
        .split(path.sep)
        .join('/'),
      path.resolve(file),
    ]),
  ),
  output: {
    dir: "./src/app/web/out/",
    format: "esm",
    entryFileNames: "[name].js",
    minify: true,
  },
  moduleTypes: {
    ".css": "js",
  },
  plugins: [
    postcss({
      extract: "css/app.css", // relative to output.dir → src/app/web/out/css/app.css
      minimize: true,
    }),
    optimizeLodashImports(),
  ],
});

// 3. Limpiar outputs stale al iniciar build/dev/watch (derivados de cada config).
//    build: siempre limpia y resetea el stamp. watch: solo la primera ejecución.
const isWatch = process.env.ROLLDOWN_WATCH === "true";
const allConfigs = [baseConfig, ...subConfigs].flat(2);
const outDirs = new Set(
  allConfigs
    .flatMap((c) => (Array.isArray(c?.output) ? c.output : [c?.output]))
    .map((o) => o?.dir)
    .filter(Boolean)
    .map((d) => path.resolve(d))
);

const cleanOutDirs = () => {
  for (const dir of outDirs) rmSync(dir, { recursive: true, force: true });
};

if (!isWatch) {
  cleanOutDirs();
  rmSync(STAMP_FILE, { force: true });
} else if (!existsSync(STAMP_FILE)) {
  cleanOutDirs();
  mkdirSync(path.dirname(STAMP_FILE), { recursive: true });
  writeFileSync(STAMP_FILE, String(Date.now()));
}

// 4. Exportación múltiple
export default [
  baseConfig,
  ...subConfigs
];
