// Loaded before the page is drawn so the right theme shows from the start.
(() => {
  const KEY = "yourtube-theme";
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: dark)");
  const saved = () => {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  };
  const apply = () => {
    const choice = saved();
    root.dataset.theme = ["light", "dark"].includes(choice) ? choice : system.matches ? "dark" : "light";
    for (const option of document.querySelectorAll('input[name="theme"]')) {
      option.checked = option.value === root.dataset.theme;
    }
  };

  apply();
  system.addEventListener("change", apply);
  addEventListener("storage", apply);
  addEventListener("DOMContentLoaded", apply);
  addEventListener("change", (event) => {
    if (event.target.name !== "theme") return;
    root.dataset.theme = event.target.value;
    try {
      localStorage.setItem(KEY, event.target.value);
    } catch {
      // The choice still applies until the page is closed.
    }
  });
})();
