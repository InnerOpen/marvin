// Ticking "rendered" opens the Rendering and Capabilities sections, unticking closes them (New and Edit entry type).

export function openWithRendered(): void {
  const rendered = document.getElementById("is_rendered") as HTMLInputElement | null;
  rendered?.addEventListener("change", () => {
    for (const id of ["rendering-details", "capabilities-details"]) (document.getElementById(id) as HTMLDetailsElement).open = rendered.checked;
  });
}
