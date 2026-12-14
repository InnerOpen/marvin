// Deleting a collection from its page or the list: the delete form is posted by script, so a refusal (409, still in
// use by entries) shows in the page's #delete-error banner instead of navigating to the route's raw JSON.

export function guardCollectionDelete(): void {
  document.addEventListener("submit", async (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (!/\/api\/collections\/[^/]+\/delete$/.test(form.getAttribute("action") || "")) return;

    // The button's own confirm() has already gated the submit, so no second prompt here.
    event.preventDefault();
    const res = await fetch(form.action, { method: "POST" });
    if (res.ok) {
      window.location.href = "/workspace/collections";
      return;
    }

    let message = "Failed to delete collection";
    try {
      const data = await res.json();
      if (data?.error) message = data.error;
    } catch {
      // keep the generic message
    }
    const banner = document.getElementById("delete-error");
    if (!banner) return;
    const strong = document.createElement("strong");
    strong.textContent = "Couldn't delete collection:";
    const line = document.createElement("p");
    line.append(strong, ` ${message}`);
    banner.replaceChildren(line);
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth", block: "center" });
  });
}
