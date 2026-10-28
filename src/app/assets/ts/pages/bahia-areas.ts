/**
 * Áreas de Knowledge: mantiene el foco en el formulario recién enviado.
 *
 * El formulario es HTML puro; este módulo solo evita que el navegador
 * pierda el contexto de la fila editada.
 */
const form = document.querySelector<HTMLFormElement>("form[action^='/bahia/areas/']");
if (form) {
  form.addEventListener("submit", () => {
    form.dataset.submitted = "true";
  });
}

export {};
