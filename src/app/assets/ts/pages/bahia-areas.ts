/**
 * Áreas de Knowledge: crea en todas las categorías por defecto.
 *
 * El formulario es HTML puro; este módulo deshabilita el selector de
 * categoría mientras "En todas las categorías" está marcado y mantiene
 * el contexto de la fila editada.
 */
const allCategories = document.querySelector<HTMLInputElement>("#area-all-categories");
const category = document.querySelector<HTMLSelectElement>("#area-category");

function syncCategoryField(): void {
  if (allCategories && category) {
    category.disabled = allCategories.checked;
  }
}

if (allCategories && category) {
  syncCategoryField();
  allCategories.addEventListener("change", syncCategoryField);
}

const form = document.querySelector<HTMLFormElement>("form[action^='/bahia/areas/']");
if (form) {
  form.addEventListener("submit", () => {
    form.dataset.submitted = "true";
  });
}

export {};
