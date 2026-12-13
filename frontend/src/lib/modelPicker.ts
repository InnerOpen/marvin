/** The model pickers of the agent forms. */

export interface PickerOption {
  value: string;
  label: string;
}

/**
 * `options` with the agent's stored model among them. One that was disabled or removed, or a list that did not
 * load, would otherwise show "Workspace default", and saving would clear the override.
 */
export function keepCurrentOption(options: PickerOption[], current: string | null | undefined): PickerOption[] {
  if (!current || options.some((o) => o.value === current)) return options;
  return [...options, { value: current, label: `${current} (not available)` }];
}
