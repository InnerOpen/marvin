// The shape the step readers share.

/** What reading one kind of step is given: its row and number, the step so far, and the row's own helpers. */
export interface StepRead {
  r: Element;
  i: number;
  step: any;
  field: (sel: string) => HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement | null;
  setOrDrop: (key: string, value: unknown) => void;
  readOnce: () => void;
}
