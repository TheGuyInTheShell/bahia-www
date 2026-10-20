const element = document.getElementById("script-translations");
const translations: Record<string, string> = element
  ? JSON.parse(element.textContent || "{}")
  : {};

export function translate(
  messageId: string,
  fallback = messageId,
  values: Record<string, string | number> = {},
): string {
  const template = translations[messageId] ?? fallback;
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    Object.prototype.hasOwnProperty.call(values, name)
      ? String(values[name])
      : match,
  );
}
