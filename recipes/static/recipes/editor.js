(() => {
  const form = document.querySelector("[data-editor-propose]");
  if (!form) return;
  form.addEventListener("submit", () => {
    const button = form.querySelector("button[type=submit]");
    if (!form.checkValidity() || !button) return;
    button.disabled = true;
    button.textContent = button.dataset.waitText;
    form.setAttribute("aria-busy", "true");
  });
})();
