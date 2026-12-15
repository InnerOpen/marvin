// A play button a script draws: a clone of the server's <PlayButton /> (kept in a <template>), so there is one markup.

export function playButtonFrom(template: HTMLTemplateElement, src: string, label: string): HTMLElement {
  const button = template.content.firstElementChild!.cloneNode(true) as HTMLElement;
  button.dataset.src = src;
  button.title = label;
  button.setAttribute("aria-label", label);
  return button;
}
