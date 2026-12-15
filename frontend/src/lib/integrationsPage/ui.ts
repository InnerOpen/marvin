// The small things every part of the Integrations page does: reload, say something in passing, show an error in a panel.

export function reload() {
  window.location.reload();
}

export function toast(message: string, ok = true) {
  const el = document.createElement("div");
  el.className = `mv-toast ${ok ? "ok" : "err"}`;
  el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

export function showError(el: HTMLElement, message: string) {
  el.textContent = message;
  el.hidden = false;
}
