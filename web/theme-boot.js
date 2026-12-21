/* Blocking same-origin theme boot: runs before the stylesheet paints. */
(function () {
  var theme = "dark";
  try {
    var stored = localStorage.getItem("subq-studio-theme");
    if (stored === "light" || stored === "dark") theme = stored;
  } catch (e) { /* storage unavailable: default dark */ }
  var root = document.documentElement;
  root.setAttribute("data-theme", theme);
  root.style.colorScheme = theme;
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", theme === "light" ? "#e9edf2" : "#080a0e");
})();
