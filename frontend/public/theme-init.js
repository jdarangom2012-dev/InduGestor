// Tema antes del primer pintado (ver index.html). Sin dependencias ni módulos.
(function () {
  var pref = "system";
  try { pref = localStorage.getItem("indugestor.theme") || "system"; } catch (e) {}
  var dark = pref === "dark" || (pref === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();
