document.addEventListener('submit', event => {
  const message = event.target.dataset.confirm;
  if (message && !window.confirm(message)) event.preventDefault();
});

// Native GET form preserves class selection without inline scripts.
document.addEventListener("change", event => {
  if (event.target.matches("select[data-auto-submit]")) event.target.form.requestSubmit();
});
