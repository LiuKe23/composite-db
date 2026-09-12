document.querySelectorAll('form[data-saving]').forEach(form => {
  form.addEventListener('submit', () => {
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    button.textContent = '正在处理…';
  });
});
window.addEventListener('pageshow', event => {
  if (event.persisted) window.location.reload();
});
