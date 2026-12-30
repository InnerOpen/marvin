/** The location field's boxes: what the typed latitude, longitude and name become as a saved place (or why they cannot). */

export interface Place {
  lat: number;
  lng: number;
  name?: string;
}

export interface Typed {
  lat: string;
  lng: string;
  name: string;
}

export interface Made {
  /** The place to save; null when the boxes are empty (not set) or cannot be saved yet. */
  place: Place | null;
  /** What to fix before the form is saved; null when the boxes are empty or make a place. */
  problem: string | null;
}

export const MAX_NAME_LENGTH = 200;

/** Degrees to the 6th decimal (about a tenth of a meter): what the device's position is kept to, so a typed place is not 15 digits long. */
export function roundDegrees(degrees: number): number {
  return Math.round(degrees * 1e6) / 1e6;
}

function degrees(text: string, label: string, limit: number): { value: number | null; problem: string | null } {
  const trimmed = text.trim();
  if (trimmed === "") return { value: null, problem: null };
  const value = Number(trimmed);
  if (!Number.isFinite(value)) return { value: null, problem: `${label} is a number of degrees, like 40.7128` };
  if (value < -limit || value > limit) return { value: null, problem: `${label} is from -${limit} to ${limit} degrees` };
  return { value, problem: null };
}

/** The three boxes as a place. Both coordinates or neither: one alone, a name alone or a number out of range is a problem to fix. */
export function placeFrom(typed: Typed): Made {
  const lat = degrees(typed.lat, "Latitude", 90);
  const lng = degrees(typed.lng, "Longitude", 180);
  const name = typed.name.replace(/\s+/g, " ").trim();
  if (lat.problem || lng.problem) return { place: null, problem: lat.problem ?? lng.problem };
  if (lat.value === null && lng.value === null) return { place: null, problem: name === "" ? null : "A name needs coordinates: give a latitude and a longitude" };
  if (lat.value === null || lng.value === null) return { place: null, problem: "Give both a latitude and a longitude" };
  const place: Place = { lat: lat.value, lng: lng.value };
  if (name !== "") place.name = name.slice(0, MAX_NAME_LENGTH);
  return { place, problem: null };
}

const PAIR = /^\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*$/;

/** A pasted "40.7128, -74.006" (how a map copies a point) as its two numbers, or null when the text is not a pair. */
export function pairOf(text: string): { lat: string; lng: string } | null {
  const found = PAIR.exec(text);
  return found ? { lat: found[1], lng: found[2] } : null;
}

/** A saved place as it reads in a line: "40.7128, -74.006". */
export function placeText(place: Place): string {
  return `${place.lat}, ${place.lng}`;
}
