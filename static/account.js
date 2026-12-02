// Tokens in URL fragments are not sent in HTTP requests or access logs.
const field = document.getElementById('account-token');
if (field && window.location.hash) {
    field.value = new URLSearchParams(window.location.hash.slice(1)).get('token') || '';
    history.replaceState(null, '', window.location.pathname);
}
