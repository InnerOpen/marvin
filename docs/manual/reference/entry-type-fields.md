# Entry type fields

An entry type's schema is a list of fields. Each entry of the type keeps its values in `data`, keyed by field `key`, and Marvin checks them against the schema whenever an entry is created or updated. The schema travels as `schemaJson` on the entry type (`/api/entry-types`) and has the shape `{ "fields": [ ... ] }`.

```json
{
  "fields": [
    { "key": "body", "label": "Content", "type": "markdown" },
    {
      "key": "difficulty",
      "label": "Difficulty",
      "type": "select",
      "options": ["beginner", "intermediate", "advanced"],
      "defaultValue": "beginner"
    }
  ]
}
```

This page follows `src/marvin/schemas/platform/entry_type_schema.py` and `src/marvin/services/content_validator.py`.

## Properties every field has

| Property | Type | Meaning |
|---|---|---|
| `key` | string | Where the value lives in `data`. Required; letters, digits and `_`, not starting with a digit. |
| `label` | string | What editors see. Required. |
| `type` | string | One of the types below. Required. |
| `required` | boolean | Default `false`. A required field must be present and not `null`. |
| `defaultValue` | any | Used when the field is not provided. |
| `placeholder` | string | Placeholder in an empty input. |
| `helpText` | string | Shown to editors, and given to the AI as context when it writes the field. |
| `aiHint` | string | Guidance for the AI only (length, voice, what to include); not shown as helper text. |
| `readOnly` | boolean | Default `false`. Editors cannot change the field. |
| `exclusive_with` | list of keys | Fields this one takes turns with: one of them may hold something, not both (a script written in a box, or the same script as a file). Either side naming the other is enough. |

## Field types

| `type` | Value | Extra properties |
|---|---|---|
| `text` | single-line string | `min`, `max` (length), `pattern` (regex) |
| `textarea` | multi-line string | `min`, `max` (length), `rows` |
| `markdown` | string | `autoEmbed` (default `true`: a supported media link alone on its own line becomes a player; `false` keeps links plain) |
| `number` | integer or float | `min`, `max`, `step`, `unit` (a label shown after the box, such as `mm` or `kg`; the value stays a plain number) |
| `boolean` | true or false | none |
| `select` | one of `options`, or a list of them | `options` (at least one string), `multiple` (default `false`) |
| `date` | ISO 8601 date string (`YYYY-MM-DD`) | none |
| `datetime` | ISO 8601 date-time string | none |
| `color` | a color as `#rrggbb` (a `#` and six hex digits, either case; an empty value means not set) | none (`defaultValue`, if given, must be a color) |
| `emoji` | one emoji such as 🧵 (a flag, a skin tone, a joined family or a keycap count as one; an empty value means not set) | none (`defaultValue`, if given, must be one emoji) |
| `url` | a link: a web address starting with `http://` or `https://` (with a host name), or a path on the site starting with one `/`; no spaces, at most 2,048 characters; an empty value means not set | none (`defaultValue`, if given, must be a link) |
| `email` | an email address such as `name@example.com` (syntax only; nothing is looked up); an empty value means not set | none (`defaultValue`, if given, must be an address) |
| `text-list` | a list of short texts (tags, keywords, ingredients), each one line, none empty or padded with spaces; no list means not set | `min`, `max` (the fewest and most items), `maxLength` (longest item in characters; default 100, at most 1000), `unique` (default `true`: the same item twice is refused, capitals do not make it different) |
| `color-list` | a list of colors, each `#rrggbb` (upper or lower case); no list means not set | `min`, `max` (the fewest and most colors), `unique` (default `true`: the same color twice, in any case, is refused). The form shows each color as a chip with a swatch, a color picker and a box for typing one, and an Add button |
| `duration` | a length of time as a number of seconds (`90` is a minute and a half, `3723.5` is 1:02:03.5), 0 or more; `null` means not set | `min`, `max` (shortest and longest, in seconds). The form takes `1:30`, `1:02:03.5`, `90s`, `1h 5m 3s` and posts the seconds |
| `rating` | a whole number of stars from 1 to `max`; `null` means not rated | `max` (the number of stars, 2 to 10; default 5). The form shows clickable stars and "Clear" |
| `money` | a plain number in the field's currency (`12.5` is twelve dollars fifty); `null` means not set | `currency` (an ISO 4217 code such as `USD`, `EUR` or `JPY`; default `USD`), `min`, `max`. The form shows the symbol and the code beside the box and takes the currency's decimals; it sorts and filters as a number |
| `location` | a place as map coordinates: `{"lat": 40.7128, "lng": -74.006}` and an optional one-line `name`; `null` means not set | no settings. The form has a latitude box, a longitude box (a pasted `40.7, -74.0` fills both), a name and a "Use my location" button that asks the browser for the device's position. Nothing is looked up or sent anywhere; there is no map. The AI does not fill it in |
| `person` | one member of this workspace, as their user id (a UUID as text); `null` means nobody | no settings. The form offers a list of the workspace's members by name (from `GET /api/platform/people`: id and name only, no email, readable by any member). A person who has since left stays in the entry, shown as "A former member". The AI does not fill it in |
| `table` | a list of rows, each an object with one cell for each column: `[{"date": "2026-12-30", "note": "cut for a vest", "mm": -450}]`; empty cells are left out; `null` means no rows | `columns` (1 to 20; each a field of kind `text`, `number`, `money`, `boolean`, `select` (one choice), `date`, `color` or `url`, with that kind's own settings such as `currency`, `options`, `min` and `max`, and `required` to make the cell required in every row; no default and no read-only on a column), `minRows`, `maxRows` (200 unless set, at most 1000). The form is an editable grid with Add row and up, down and remove buttons; the AI does not fill it in |
| `json` | any JSON value, unchecked | none; use sparingly |
| `embed` | a supported media link (YouTube, Vimeo, Spotify, SoundCloud and so on) | `providers` (allowed provider keys; empty means any) |
| `asset` | one asset id | `role` (the attachment role; default the field's key), `preview` (`text`: the file is text, shown read-only under the field with line numbers) |
| `asset-list` | list of asset ids | `min`, `max`, `role` |
| `resource` | one resource id | `role` |
| `resource-list` | list of resource ids | `min`, `max`, `role` |

**Asset and resource fields attach.** The content model editor offers them as **Image / file** (`asset`), **Images / files**
(`asset-list`), **Resource** (`resource`) and **Resources** (`resource-list`), each with an **Attach as role** box. In the
entry form they are pickers over the workspace's assets or resources (cards with thumbnails and a searchable list), never
ids. Saving brings the entry's attachments in line with the field, with the field's `role` (its key when none is set): what
the field names is attached in that role, and an id the field used to name and dropped is detached. Then the field is set
from the attachments: it is exactly the ones in its role, in their order — a list field all of them, a single field the
first. So a picture given the role by hand in the sidebar appears in the field, one whose role was changed away in the
sidebar leaves it, and a picture chosen in the field that was attached in another role takes the field's role. Attachments
in any other role, or none, are left alone. A site reads the attachment by role (Grace's site reads `featured`, a hero is
often `hero`), so set the role to what the site expects. A note under the field says which role it attaches as.

An `embed` field and a markdown field with `autoEmbed` are published resolved, under the entry's `embeds`; see [Media embeds](../whats-new/media-embeds.md). Asset and resource fields are published resolved too, as the asset or resource object itself; see the [Publishing API reference](publishing-api.md).

**Fields that take turns.** With `exclusive_with`, the entry form shows the other field closed while one holds something: its
label and one line saying where the value is and how to free it ("“Fountain file” holds it. Remove the file to write it here
instead."). Emptying the one opens the other at once, as the person types, chooses or removes. An entry that held both before
the rule shows both, each with a warning, so nothing is hidden. In the content model editor it is **Use one or the other with**.

**A file that reads as text.** An `asset` field with `preview: "text"` (in the editor, **The file is text**) shows a **Read the
file** section under the chosen file: closed until opened, then the file's text with its line numbers (counted as the Fountain
check counts them, so its "line 17" is the 17th), up to 1.5 MB; a bigger file is linked instead. The page address `#L17` opens it
at line 17. It is read-only: to change the file, download it, edit it and upload it again.

## What is checked

- **When an entry type is saved** (from the builder or the API), its field settings are read as a whole, and a setting the server cannot read is refused with the field and the setting named, and nothing is saved: `Invalid field settings: Field 'price': currency: 'ZZZ' is not a currency code this server knows`, `Field 'x': 'swatch' is not a field type this server knows`, `Field '2nd_fabric': key: a key starts with a letter or an underscore…`. In the builder the message appears above the form with everything you typed still in place. Only problems the saved settings did not already have are refused, so a type that is already broken can still be renamed. Packages, imports and seeding are not refused (a package from a newer server may name a field type this one does not know).
- A required field that is missing or `null` is refused: `Field 'key': Required field is missing or null`.
- A `null` value on an optional field is accepted without further checks.
- A value with the wrong type is refused (a number field takes integers and floats, a select field with `multiple` takes a list of strings, an `asset-list` takes a list of id strings).
- `min` and `max` on text fields are lengths; on number fields they are values; `pattern` must match.
- A select value must be one of `options`.
- A color value must be `#rrggbb` (a `#` and six hex digits, either case) or empty: `Field 'key': Not a color. Use #rrggbb…`. The form always saves lower case; the API stores what it is sent.
- An emoji value must be exactly one emoji and nothing else, or empty: `Field 'key': Not an emoji. Use exactly one…`. Letters, digits on their own, spaces and a second emoji are refused.
- A `url` value must be an `http(s)://` address with a host, or a path starting with one `/` (not `//host`); `javascript:`, `data:` and any other scheme are refused: `Field 'key': Not a link: …`.
- An `email` value must be a valid address: `Field 'key': Not an email address: …`.
- A `text-list` value must be a list of strings within `min`, `max` and `maxLength`, with no repeats while `unique` is on: `Field 'key': 'Navy' is in the list twice`, `Takes at most 3 items`. The form saves the list as chips (Enter or a comma adds one; an item may hold a comma when it is added by hand or sent through the API).
- A `color-list` value must be a list of `#rrggbb` strings (nothing before or after them, not even a newline) within `min` and `max`, with no repeats while `unique` is on: `Field 'key': 'blue' is not a color. Use #rrggbb…`, `#1f6feb is in the palette twice`, `Takes at most 3 colors`.
- A `duration` value must be a number (not text such as `"1:30"`, not a boolean, not infinity), 0 or more, within `min` and `max`: `Field 'key': Expected a number of seconds…`, `At most 600 seconds`.
- A `rating` value must be a whole number (not `3.5`, not `"3"`, not a boolean) from 1 to `max`: `Field 'key': A rating is from 1 to 5, not 6`.
- A `money` value must be a plain number (not `"12.50"`, not a boolean) with no more decimals than its currency has (2 for dollars and euros, none for yen, 3 for Kuwaiti dinars), inside `min` and `max`: `Field 'key': An amount in USD has at most 2 decimals, not 12.345`. A trailing zero is not a decimal: `1500.0` is fine for yen. The currency is fixed by the field, so an entry cannot name another one.
- A `location` value must be an object with a numeric `lat` from -90 to 90 and `lng` from -180 to 180 (not strings, not booleans) and at most a `name` of one tidy line (up to 200 characters), nothing else: `Field 'key': Latitude is from -90 to 90 degrees, not 100`, `A place needs both lat and lng`.
- A `person` value must be a user id written as a UUID (any case, with or without hyphens): `Field 'key': A person is a member's user id (a UUID)`. When a person is **newly chosen** (the value differs from the one stored), the server also checks that they belong to the workspace: `Content validation failed: Field 'key': that person is not a member of this workspace`. Leaving the person as it was is never refused, so an entry whose person has left can still be edited.
- A `table` value must be a list of objects within `minRows` and `maxRows`. Each cell is checked by its column, and the message says where: `Field 'key': Row 2, 'Change (mm)': Expected number, got str`, `Row 3, 'Cost': An amount in USD has at most 2 decimals, not 1.005`, `Row 1, 'Date': this cell is required`. A key in a row that is not a column is left alone, so removing a column later does not lock the entries that still hold its cells. Columns are checked when the entry type is saved: two columns with one key, a column with a default or read-only, or a choice column that takes several choices are refused.
- A key that is not in the schema is stored and not checked.
- A write that leaves both fields of an `exclusive_with` pair filled is refused with 422, naming both fields, unless both were
  already filled before it (an entry saved before the rule still saves as it is). Empty means `null`, an empty or blank text, or
  an empty list. This holds for every write: the form, the API, workflows' `set_data`, the AI and its applied suggestions.
