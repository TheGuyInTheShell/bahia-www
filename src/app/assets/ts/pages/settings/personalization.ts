import { translate } from "../../lib/i18n";

type Colors = Record<string, string>;
type Palette = { name: string; colors: Record<string, Colors> };
type Settings = {
  theme: "light" | "dark";
  palette: string;
  palette_colors: Record<string, Colors>;
  custom_palettes: Palette[];
};

const PRESETS: Record<string, Record<string, Colors>> = {
  default: {
    light: { primary: "#570df8", secondary: "#f000b8", accent: "#37cdbe", background: "#ffffff", surface: "#f2f2f2", text: "#1f2937", border: "#d1d5db", success: "#36d399", warning: "#fbbd23", error: "#f87272", information: "#3abff8" },
    dark: { primary: "#661ae6", secondary: "#d926aa", accent: "#1fb2a6", background: "#1d232a", surface: "#191e24", text: "#a6adbb", border: "#2a323c", success: "#36d399", warning: "#fbbd23", error: "#f87272", information: "#3abff8" },
  },
  ocean: {
    light: { primary: "#0369a1", secondary: "#0891b2", accent: "#0d9488", background: "#f0f9ff", surface: "#e0f2fe", text: "#0c2738", border: "#bae6fd", success: "#15803d", warning: "#a16207", error: "#b91c1c", information: "#0369a1" },
    dark: { primary: "#38bdf8", secondary: "#22d3ee", accent: "#2dd4bf", background: "#082f49", surface: "#0c4a6e", text: "#e0f2fe", border: "#155e75", success: "#4ade80", warning: "#facc15", error: "#f87171", information: "#7dd3fc" },
  },
  forest: {
    light: { primary: "#15803d", secondary: "#4d7c0f", accent: "#0f766e", background: "#f0fdf4", surface: "#dcfce7", text: "#14251a", border: "#bbf7d0", success: "#15803d", warning: "#a16207", error: "#b91c1c", information: "#0369a1" },
    dark: { primary: "#4ade80", secondary: "#a3e635", accent: "#2dd4bf", background: "#052e16", surface: "#14532d", text: "#dcfce7", border: "#166534", success: "#4ade80", warning: "#facc15", error: "#f87171", information: "#7dd3fc" },
  },
};

const root = document.querySelector<HTMLElement>("#system-personalization");
if (root) {
  const apiUrl = root.dataset.api!.replace(/\/$/, "");
  const themeInput = document.querySelector<HTMLSelectElement>("#theme")!;
  const paletteInput = document.querySelector<HTMLSelectElement>("#palette")!;
  const colors = [...document.querySelectorAll<HTMLInputElement>(".palette-color")];
  const status = document.querySelector<HTMLElement>("#personalization-status")!;
  let customPalettes: Palette[] = [];

  const message = (key: string, fallback: string) => translate(`scripts.pages.settings.personalization.${key}`, fallback);
  const csrfToken = () => document.querySelector<HTMLMetaElement>('meta[name="csrf-token"]')?.content ?? "";

  function announce(text: string, isError = false) {
    status.textContent = text;
    status.classList.remove("hidden", "alert-success", "alert-error");
    status.classList.add(isError ? "alert-error" : "alert-success");
  }

  function setModeColors(mode: string, values: Colors = {}) {
    colors.filter((input) => input.dataset.mode === mode).forEach((input) => {
      input.value = values[input.dataset.token!] || input.value;
    });
  }

  function preview() {
    document.documentElement.dataset.theme = themeInput.value;
    colors.forEach((input) => {
      if (input.dataset.mode === themeInput.value) {
        const cssName = input.dataset.token === "background" ? "base-100" : input.dataset.token === "surface" ? "base-200" : input.dataset.token === "text" ? "base-content" : input.dataset.token === "information" ? "info" : input.dataset.token;
        document.documentElement.style.setProperty(`--color-${cssName}`, input.value);
      }
    });
  }

  function currentColors() {
    return {
      light: Object.fromEntries(colors.filter((input) => input.dataset.mode === "light").map((input) => [input.dataset.token!, input.value])),
      dark: Object.fromEntries(colors.filter((input) => input.dataset.mode === "dark").map((input) => [input.dataset.token!, input.value])),
    };
  }

  function contrast(foreground: string, background: string) {
    const luminance = (hex: string) => {
      const rgb = hex.match(/[0-9a-f]{2}/gi)?.map((part) => parseInt(part, 16) / 255) ?? [0, 0, 0];
      const channel = (value: number) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
      const [r, g, b] = rgb.map(channel);
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
    return (values[0] + 0.05) / (values[1] + 0.05);
  }

  function showContrastWarning() {
    const warning = document.querySelector<HTMLElement>("#contrast-warning")!;
    const affected = ["light", "dark"].flatMap((mode) => {
      const modeColors = Object.fromEntries(colors.filter((input) => input.dataset.mode === mode).map((input) => [input.dataset.token!, input.value]));
      const lowContrast = Object.entries(modeColors)
        .filter(([token]) => !["background", "surface", "text", "border"].includes(token))
        .filter(([, value]) => contrast(value, modeColors.background) < 3 || contrast(value, modeColors.surface) < 3)
        .map(([token]) => `${mode}: ${token}`);
      if (contrast(modeColors.text, modeColors.background) < 3) lowContrast.push(`${mode}: text/background`);
      if (contrast(modeColors.text, modeColors.surface) < 3) lowContrast.push(`${mode}: text/surface`);
      return lowContrast;
    });
    warning.textContent = affected.length ? `${message("contrast_warning", "Contrast below 3:1:")} ${affected.join(", ")}` : "";
    warning.classList.toggle("hidden", !affected.length);
  }

  async function request(path = "", method = "GET", body?: unknown) {
    return fetch(`${apiUrl}${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken() },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  }

  async function load() {
    const response = await request();
    if (!response.ok) throw new Error(message("load_failed", "Could not load system settings."));
    const settings = await response.json() as Settings;
    themeInput.value = settings.theme;
    customPalettes = settings.custom_palettes || [];
    customPalettes.forEach((palette) => paletteInput.add(new Option(palette.name, palette.name)));
    paletteInput.value = settings.palette;
    setModeColors("light", settings.palette_colors?.light);
    setModeColors("dark", settings.palette_colors?.dark);
    if (!Object.keys(settings.palette_colors || {}).length && PRESETS[settings.palette]) {
      setModeColors("light", PRESETS[settings.palette].light);
      setModeColors("dark", PRESETS[settings.palette].dark);
    }
    preview();
  }

  paletteInput.addEventListener("change", () => {
    const selected = customPalettes.find((item) => item.name === paletteInput.value);
    if (selected) {
      setModeColors("light", selected.colors.light);
      setModeColors("dark", selected.colors.dark);
    } else if (PRESETS[paletteInput.value]) {
      setModeColors("light", PRESETS[paletteInput.value].light);
      setModeColors("dark", PRESETS[paletteInput.value].dark);
    }
    preview();
    showContrastWarning();
  });
  themeInput.addEventListener("change", preview);
  colors.forEach((input) => input.addEventListener("input", () => { preview(); showContrastWarning(); }));

  document.querySelector("#save-palette")!.addEventListener("click", () => {
    const name = document.querySelector<HTMLInputElement>("#new-palette-name")!.value.trim();
    if (!name) return announce(message("palette_name_required", "Enter a palette name."), true);
    if (customPalettes.some((item) => item.name.toLowerCase() === name.toLowerCase())) return announce(message("duplicate_palette", "A palette with that name already exists."), true);
    customPalettes.push({ name, colors: currentColors() });
    paletteInput.add(new Option(name, name, true, true));
    document.querySelector<HTMLInputElement>("#new-palette-name")!.value = "";
    announce(message("palette_added", "Palette added. Save changes to keep it."));
  });

  document.querySelector("#save-personalization")!.addEventListener("click", async () => {
    const submit = document.querySelector<HTMLButtonElement>("#save-personalization")!;
    submit.disabled = true;
    try {
      const response = await request("", "PUT", {
        theme: themeInput.value,
        palette: paletteInput.value,
        palette_colors: currentColors(),
        custom_palettes: customPalettes,
      });
      if (!response.ok) throw new Error(message("save_failed", "Could not save system settings."));
      announce(message("saved", "Configuration saved."));
    } catch (error) {
      announce(error instanceof Error ? error.message : message("save_failed", "Could not save system settings."), true);
    } finally { submit.disabled = false; }
  });

  document.querySelector("#restore-personalization")!.addEventListener("click", async () => {
    const response = await request("/restore", "POST", {});
    if (!response.ok) return announce(message("restore_failed", "Could not restore defaults."), true);
    customPalettes = (await response.json() as Settings).custom_palettes || [];
    await load();
    announce(message("restored", "Default values restored."));
  });

  load().catch((error: unknown) => announce(error instanceof Error ? error.message : message("load_failed", "Could not load system settings."), true));
}
