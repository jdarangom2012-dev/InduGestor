"use strict";
// Muestra en «Planta» solo las plantas de la empresa elegida en el mismo formulario o fila.
(function () {
  function companyFor(plant) {
    var name = plant.name.replace(/plant$/, "company");
    return plant.form ? plant.form.elements.namedItem(name) : null;
  }

  function filter(plant) {
    var company = companyFor(plant);
    var selected = company && company.value ? company.value : "";
    Array.prototype.forEach.call(plant.options, function (option) {
      var owner = option.getAttribute("data-company");
      var hide = Boolean(selected && owner && owner !== selected);
      option.hidden = hide;
      option.disabled = hide;
    });
    var current = plant.options[plant.selectedIndex];
    if (current && current.disabled) {
      plant.value = "";
    }
  }

  function filterAll() {
    document.querySelectorAll("select[data-plant-by-company]").forEach(filter);
  }

  document.addEventListener("change", function (event) {
    var target = event.target;
    if (!(target instanceof HTMLSelectElement) || !/company$/.test(target.name)) {
      return;
    }
    var plant = target.form
      ? target.form.elements.namedItem(target.name.replace(/company$/, "plant"))
      : null;
    if (plant instanceof HTMLSelectElement && plant.hasAttribute("data-plant-by-company")) {
      filter(plant);
    }
  });
  document.addEventListener("formset:added", filterAll);
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", filterAll);
  } else {
    filterAll();
  }
})();
