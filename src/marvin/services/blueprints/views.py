"""Views: a package's ways of looking at an entry, shipped as plain data.

A view draws one entry and its children in a shape the edit page cannot: today the one kind is ``timeline``, which lays a story out as
time, the way a video editor does. Core knows nothing about stories, beats or lines: the package declares which entry type is the *spine*
(the items laid end to end, a story's beats), which fields carry each item's seconds, picture and status, and which child types are drawn
in *lanes* under it (the speech lines of a beat, the sounds placed inside one). Nothing in a view is code: it names entry types and fields by
slug, and the page reads the entries through the entries API like anyone else.

A timeline definition::

    {
      "kind": "timeline", "title": "Timeline", "entry_type": "story",
      "spine": {
        "entry_type": "beat", "of": "story", "order": "number",
        "group": {"entry_type": "chapter", "field": "chapter", "order": "number"},
        "picture": "still", "text": "picture", "status": "status",
        "seconds": {"hold": "hold_seconds", "lead": "lead_seconds", "gap": "gap_seconds", "tail": "tail_seconds",
                    "defaults": {"hold": 4, "lead": 0.3, "gap": 0.25, "tail": 0.35}}
      },
      "lanes": [
        {"id": "lines", "title": "Lines", "entry_type": "speech-line", "of": "story", "in": "beat", "order": "number",
         "text": "text", "who": "speaker", "audio": "audio", "seconds": "duration_seconds", "estimate_from": "text", "status": "status"},
        {"id": "sounds", "title": "Sounds", "entry_type": "sound", "placed": {"field": "sounds", "ref": "sound", "at": "at"},
         "audio": "audio", "seconds": "duration_seconds", "volume": "volume", "status": "status"},
        {"id": "ambience", "title": "Ambience", "entry_type": "sound", "audio": "audio", "seconds": "duration_seconds", "loop": "loop",
         "volume": "volume",
         "bed": {"via": "scene", "entry_type": "scene", "field": "ambience", "volume": "ambience_volume", "item_volume": "ambience_volume"}},
        {"id": "music", "title": "Music", "entry_type": "sound", "bed": {"field": "music"}, "audio": "audio", "seconds": "duration_seconds",
         "loop": "loop", "volume": "volume"}
      ],
      "actions": [{"label": "Guided setup", "wizard": "narrate-a-story"}]
    }

- ``entry_type`` is the type the view is of (a story); the page opens as ``/workspace/views/<slug>?entry=<slug or id>``.
- ``unit`` is what every length and offset the view reads counts: ``seconds`` (the default), ``minutes``, ``hours`` or ``days``. The keys keep
  their names (``spine.seconds``, its ``hold`` and ``defaults``, a lane's ``seconds``, a ``placed`` lane's ``at``, a card's ``seconds``), so a
  view that names no unit reads exactly as before; in a view in ``minutes`` a ``hold`` of 45 is three quarters of an hour. The page writes
  every time in the unit (the ruler in round steps of it, "1 h 30 min", "Day 3", "2 weeks"). Sound runs in seconds, so a view in another unit
  has none: it may not name a lane's ``audio``, ``bed``, ``cover``, ``estimate_from``, ``words``, ``nudge``, ``recording``, ``volume``,
  ``loop``, ``waveform`` or ``placed.volume``, nor ``spine.clip``, ``spine.word_cues``, ``spine.starts_during``, ``spine.cut_in``,
  ``seconds.picture_lead`` (on the item or ``seconds.entry``) or ``picker.play``, and its page has no Play, mute or waveform. Its defaults are
  a ``hold`` of 1 and no ``lead``, ``gap`` or ``tail`` (the render's pauses around speech), and an ``in`` piece with no length of its own
  spans its item (a post on its day). An older Marvin ignores ``unit`` and draws such a view in seconds.
- ``spine.start`` (a view in minutes, hours or days only) names a ``date`` or ``datetime`` field on each item: the item is placed at its date,
  not after the one before, and lasts its ``hold``; empty time is drawn as empty time and items that overlap stack on rows. A lane's ``start``
  does the same for its entries, which then belong to no item and last the lane's ``seconds`` (one unit when empty): a lane shape of its own,
  with ``of`` required as for ``in``; a piece of an ``in`` or ``placed`` lane keeps following its item. ``range`` ({from?, to?}) names date
  fields on the view's entry that widen what is shown (an empty week still shows); the range runs from the earliest start to the latest end of
  what is drawn, rounded out to whole days, hours or quarter hours. A plain date has no zone (that day, for everyone; a ``date`` field is read
  by its day alone), a datetime written without a zone is that time on the wall, and one with a zone is read in the viewer's zone, its length
  in real time. An item or lane entry with no date is listed apart, not drawn. A view placed by date has no ``group``, ``bands``, ``cards`` or
  ``scene_break`` (they follow items one after another). An older Marvin refuses a lane with ``start``.
- A lane of pieces (``in``, ``placed`` or ``start``) may name ``per``, a field on its entries: it is drawn as one row per value, with its own
  label. A reference (a field with ``ref``) titles its row by the entry it names, sorted by that entry's ``per_order`` field, else by title;
  any other value is its row's title; pieces with none go on a last row. ``per`` may not go with a key of sound or of an ``in`` lane's timing
  (``audio``, ``words``, ``nudge``, ``simultaneous``...), nor, in seconds, on a ``placed`` lane (its pieces are dragged).
- ``spine``: the items laid out in time. ``of`` is the field on each that holds the entry's slug, ``order`` the field they sort by,
  ``group`` an optional type the items are grouped under (chapters: ``field`` on an item holds the group's slug). ``picture`` is an asset
  field, ``text`` a text shown when there is no picture, ``status`` a status field drawn as a dot. ``seconds`` names the fields that time an
  item: ``hold`` is how long an item with nothing in its lanes lasts (the view's default when the item sets none) and, when the item sets its own,
  the least it lasts even with pieces in its lanes (the picture stays up after the last one); ``lead``, ``gap`` and ``tail`` are the
  silences around and between the pieces of a lane that has ``seconds``; ``defaults`` fill in when a field is empty. ``seconds.entry``
  ({hold?, lead?, gap?, tail?, picture_lead?}) names fields on the view's entry that set them for every item that sets none (a story's
  ``line_lead``): the item's own field wins, then the entry's, then ``defaults``. ``seconds.picture_lead`` is a field on each item: its picture
  comes in that many seconds before its first word (a silent item's, before it starts) while the sound stays put, never closer than half a
  second after the picture before; empty is where its sound starts and 0 is its first word. The pictures are cut from the sound, so the film
  is as long either way, and the strip, beds, overlays, marks, bands and chapters follow the pictures, as the render does.
- ``spine.starts_during`` is a field on each item holding ``{line, word}``: the item is an overlay whose picture comes in at that word of an
  ``in`` lane's piece laid before it (at the start of the word after ``word`` words: from the take's word timings, else from the text). It adds
  no time of its own; its own ``hold`` keeps it up that long from the word. An item whose piece is not laid before it is an ordinary item.
- ``spine.cut_in`` is a boolean field on each item (or ``{field, transition?, transition_seconds?}``): the item's picture is a cut-in, laid over
  the film for the item's own ``hold`` seconds (else until its words and sounds end; a silent item with no hold, the default hold) instead of taking
  a turn of its own. The item lasts only as long as its words and sounds (and the scene's pause), the picture before it runs on underneath and shows
  again when the cut-in goes, and the film waits for one that is still up when its last word is done, as for a sound that rings. An item with
  nothing before it in its group (the first of the film or of a chapter, or after the title card) has nothing to cut over and is an ordinary item.
  A cut-in that comes in within 0.6 s after another has gone hands over to it (the first stays until the second is fully in). ``transition`` names
  a field holding ``cut``, ``fade`` or ``dissolve`` (the last two cross-fade in and out; empty or any other is a cut, and the entry's own
  transition is not used) and ``transition_seconds`` one holding how long each way (0.4 s when empty, never more than half the time it is up);
  with the bare field key every cut-in is drawn as a cut. The Timeline draws it as its own card on a row under the pictures. The package's render
  must lay the same cut-ins; a Marvin that does not know the key draws the item as an ordinary one.
- ``spine.word_cues`` ({field, lane, sounds?}) names a JSON list on each item of cues on words, ``[{line, word, sound?, volume?, camera?,
  pic?}]``: ``line`` a piece of the ``in`` lane ``lane`` (its slug), ``word`` how many of its words come before the cue, ``sound`` an entry of
  the ``placed`` lane ``sounds`` that plays at the end of the word before (at ``volume``, 0 to 1, else its own), ``camera`` a move there
  ({kind: punch|shake|nudge|whip-pan|sway, amount?, x?, y?, seconds?}) and ``pic`` the item whose picture comes in at the start of the word
  after. ``look`` ({kind: flash|burn|dip|freeze|tint|blur|vignette|glitch, amount?, seconds?, color?}) changes the picture from there, ``mix``
  ({kind: dead-air|duck, seconds?, amount?}) what is heard under the voice, and ``emphasis`` (true or {scale?}) marks the word after it in the
  captions; ``nudge`` (seconds) moves all of these but the picture. The kinds, their numbers and defaults live in the frontend's
  ``lib/cueKinds.ts``; the editor offers only those enabled there. The Timeline draws each cue on its piece, its sound in the sounds lane
  (lengthening the item as a placed sound does) and dead air or a duck over the bed lanes (changing no timing); the item's page edits the field
  as rows, keeping keys and kinds it does not know. A cue plays in the item that holds its line now: a row left on another item when its line
  was moved is drawn there, marked, and its own item's page offers to move it.
- ``spine.clip`` ({field, lane?, look?, corner?, size?, shape?, audio?, volume?, start?, end?, seconds?, has_audio?, poster?, text?, words?,
  width?, height?}) names the fields of a video of the author on each item (a webcam take), played in a corner of its picture from the moment
  the picture comes in, with its own sound mixed in like a spoken line: ``field`` the video asset, ``start`` / ``end`` a trim (seconds into
  the file), ``audio`` (on unless set off) and ``volume`` (0 to 1) its sound, ``corner`` / ``shape`` where and how it sits, and ``seconds``
  (the file's measured length), ``has_audio``, ``poster`` (a frame, an image asset) and ``text`` (what is said) what a later job may fill in.
  The item lasts at least as long as the clip plays, counted from where its sound starts, and an item with a clip has no default hold. Its
  length is ``seconds``, else the length the browser's recorder saved on the asset, else drawn as a marked guess. The strip draws it as a
  tile in its card; when it is heard, its sound is drawn in the ``in`` lane ``lane`` on a row of its own, lit by the playhead and played by
  Play (the music dips under it). The render must play it the same way.
- ``spine.clip.recording`` and a lane's ``recording`` name a field holding the slug of the entry's *Recording* (the Media package's
  ``recording`` type: one entry per audio or video file, with what the file says about itself). The Timeline then reads the file's facts from
  that Recording first: a clip's length (``duration_seconds``), whether it has a sound (``has_audio``), its ``poster`` and its ``text``; a lane
  piece's length and ``waveform``. A fact the Recording lacks is read from the entry's own field, as without the key. A Recording is trusted
  only when its ``asset`` is the very file the entry's ``clip.field`` (a lane's ``audio``, which a lane with ``recording`` must name) holds
  now: a pointer left from an earlier file, or to another file's Recording, is ignored, and a workspace with no such entries reads the
  entry's own fields. A piece's word timings stay the asset's (what the render places cues by).
- On an ``in`` lane, ``nudge`` is a field holding seconds a piece starts later (+) or earlier (-) than it falls (-10 to 10; the pieces after it
  follow it and the item lasts until its latest piece ends), ``simultaneous`` a boolean field that starts it with the piece before (dual
  dialogue), and ``words`` the key in the recording's asset metadata holding its word timings ([{text, start, end}]). The render must lay
  pieces the same way.
- A ``lane`` is a child type drawn under the spine, in one of four shapes. ``in`` names the field that holds the spine item's slug (a line
  belongs to a beat; ``of`` is then required and scopes the lane's entries to the view's entry). ``placed`` says the spine item lists them:
  ``field`` is a JSON list on the item whose objects name a lane entry in ``ref`` and its offset in seconds in ``at``, negative to start
  before the item over the one before, never before the film starts (the entries come by
  those slugs, so a library sound shared by stories is found; ``of`` is optional; ``volume`` names the key inside each cue that holds its
  own level (0 to 1), which replaces the sound's own for that cue and gets a slider in the cue editor; ``filter`` limits what the item's
  page offers to pick to entries whose fields hold those values, e.g. ``{"kind": "effect"}``). ``bed`` is a sound that runs under a stretch:
  ``field`` names the lane entry's slug on the view's entry itself (a story's music, one block under everything), or on each spine item, or,
  with ``via`` and ``entry_type``, on the entry a spine item's ``via`` field names (a beat's scene names its ambience); consecutive items
  with the same bed merge into one block. ``bed.volume`` is the level field on that entry and ``bed.item_volume`` an override on the spine
  item; a level set there *replaces* the sound's own (not multiplied), and ``bed.default_volume`` (0 to 1) plays when none is set.
  ``bed.fade_in`` / ``bed.fade_out`` name the sound's fade fields (seconds), ``bed.default_fade_in`` / ``default_fade_out`` what the render
  does when they are empty, and ``bed.end_fade`` a field on the view's entry for how long every bed fades out at the end of the film; the
  block draws them and Play follows them; ``bed.start_fade`` is the same for the start of the film, and ``bed.entry_fade_in`` /
  ``entry_fade_out`` (on the entry) and ``bed.item_fade_in`` / ``item_fade_out`` (on each item) make the lane's own fades cascade: the
  sound's, then the entry's, then the item's. ``bed.item_field`` (a field on each spine item) names that item's own sound, a second bed laid
  over the ``via`` entry's (which runs on unbroken under it), heard as ``bed.item_heard`` on the item says (muffled or clear; empty follows
  the ``via`` entry's muffling), and ``bed.entry_field`` / ``bed.entry_volume`` name a sound under the whole film and its level: it plays
  together with the others, as the render layers them. ``bed.duck`` is a field on the view's entry holding none, light or strong: how far the bed goes
  down under each The story's bed can be turned down (or muffled) where the story is: ``bed.entry_item_volume`` is a field on each spine
  item (a beat's level for the story's bed), ``bed.entry_via_volume`` and ``bed.entry_via_muffled`` fields on the entry the item's ``via``
  names (a scene's level, and whether it is heard from inside). The item's level wins over the entry's, which wins over the story's; the
  block shows each stretch as a step, says who set it (the story, a scene or a beat) and marks the muffled ones. ``order`` is the field the
  lane's entries sort by (a number: those with none come after, by slug), ``off`` a boolean field that leaves an entry out when it is on
  (not timed, drawn or played: tried out and set aside); ``audio`` is an asset field, ``seconds`` a duration field, ``volume`` (0 to 1) and
  ``loop`` the lane entry's own level and whether it repeats, and ``estimate_from`` a text field whose length stands in for the seconds
  while there is no recording (drawn hatched). On a bed that runs under the whole story, ``bed.item_volume`` *replaces* the level while that
  spine item plays (a beat that takes the music to silence) and shows as steps in the block, and the level eases between two steps over
  ``bed.ramp`` seconds (0 to 30, default 0: a hard edge), or over the later step's first item's ``bed.item_ramp_in`` field, else the earlier
  step's last item's ``bed.item_ramp_out``, as the render does: the block draws the slope. ``cover`` is a video laid over each item's
  picture: ``field`` is the asset field, ``blend`` and ``opacity`` its settings; the item's own field wins, then the entry ``via`` (with
  ``entry_type``) names, then the view's entry itself, and a blend of ``none`` at one of them switches the overlay off from there up;
  ``cover.card`` ({title, text?, delay?, default_delay?, name?}) adds a card the item writes itself (an info card): it is drawn as a block
  named ``name`` and the title (else the text), starting ``delay`` seconds (the item's field, else ``default_delay``) into the item, and
  takes the place of any overlay file for that item, as the render does. ``marks`` writes one choice per spine item in its block, for
  something about the shot that is not sound or picture (the camera's move, the time of day): ``field`` holds the choice (a select's value),
  read from the item, else the entry ``via`` (with ``entry_type``) names, else the view's entry, so a scene or a story can set it for the
  beats that do not; ``labels`` and ``icons`` ({value: text}) say how a value reads, and ``other`` ({field, label}) names what the item
  shows when that other field holds something of its own (an exact camera move written out): written on purpose, it wins over the item's own
  choice, which wins over what the scene or the story chose. ``merge`` lists the values whose effect carries on across a cut (a ship's
  rocking): consecutive items with the same one from the same scene or story are drawn as one block, not a chip each.
- ``spine.review`` ({ready, keep, redo}) puts Keep and Redo buttons on each item whose ``spine.status`` is one of ``ready`` (a still that was
  made and waits to be looked at): Keep writes the status ``keep``, Redo the status ``redo`` into the item's status field, and the page shows
  the new status at once. What the package does with those statuses (a redo made again) is its own workflows' business.
- ``spine.bands`` adds bands over the strip, each wrapping the consecutive items that share a value in its ``field`` (the beats of one scene),
  titled by the ``entry_type`` entry that value names; at most two. They draw only: nothing is reordered. A band with ``run: true`` (it
  needs ``spine.run``) gets a button on each of its strips that runs ``spine.run``'s workflow for every item holding that value (all its
  stretches, not only the one clicked), the ``item`` input getting their ``field`` values joined by commas in timeline order. A band with
  ``assign: true`` adds "Add to <title>…" beside the selected items: it writes the slug of the ``entry_type`` entry chosen (or nothing, for
  None) into ``field`` on each selected item the person may edit. It offers the entries the spine type's ``field`` offers in the entry form
  (its ``ref_match``; every entry of the type without one), and it never names ``spine.of``.
- ``spine.cards`` adds a title card (``intro``) and an end card (``outro``): each reads its ``title`` field (the card exists when it has
  text) and ``seconds`` field (else ``default_seconds``) from the view's entry. A card is laid out as an item of its own, so everything after it
  starts when the render starts it; the package's render must make the same cards.
- ``spine.scene_break`` ({field, seconds}) adds a pause where a scene ends: after an item whose next item holds a different value in ``field``
  (both non-empty), the view's entry's ``seconds`` field (when above 0) of quiet, part of the item's length; the render must add the same.
- ``spine.run`` puts a small button on each item that runs a ``workflow`` for just that item: ``entry`` is the workflow input that gets the
  entry's slug, ``item`` the input that gets the item's ``field`` value (a beat's number), ``inputs`` fixed values (a draft's quality).
- ``actions`` are buttons on the page: each starts a ``wizard`` or a ``workflow`` the same package brings. A workflow action with ``run``
  (``{entry, inputs?}``) starts it at once, ``entry`` naming the input that gets the entry's slug, and the page follows the job it makes.
- ``sidebar`` (``true`` or ``{label?, icon?}``) puts a link to the view's page (its picker of entries) in the sidebar, at the top of the
  package's group (else under Guided setups): ``label`` defaults to the view's title, ``icon`` is a short emoji. Without it there is no link;
  an entry's page offers its views as buttons either way.
- ``picker`` turns the view's page without an entry (the list of entries to open in it) into a grid of cards, each a link that opens the
  entry in the view: ``{picture?, subtitle?, badges?, strip?, play?}``, all optional. ``picture`` is an asset field on the entry shown as the
  card's picture (else the first picture of the strip, else the title's first letters); ``subtitle`` a field key, or a list of up to three,
  each a key or ``{field, before?}`` (``before``: a few characters put before the value, ``"Ep "``), joined with a dot (a field with a
  ``ref`` shows the title of the entry it names); ``badges`` up to three field keys shown as chips (a story's status); ``strip`` (``true`` or
  ``{limit?}``, 1 to 24, default 16) a filmstrip of the spine's pictures (``spine.picture``, which it needs) under the card's picture, evenly
  sampled when there are more, with the number of items in the card's counts; ``play`` an asset field on the entry holding a video (a
  story's latest render): a Play button plays it in the card, and its length (the asset's ``seconds``) is in the counts. The page reads
  the spine's items for all the cards in one query; nothing else is fetched. Without ``picker`` the page is the plain list it was.
"""

from __future__ import annotations

import re
from typing import Any

from marvin.services.blueprints.field_keys import NAME, SLUG, VIEW_FIELD

VIEW_KINDS = ("timeline",)
MAX_LANES = 6
MAX_ACTIONS = 6
MAX_SIDEBAR_LABEL = 40
MAX_SIDEBAR_ICON = 8
PICKER_KEYS = ("picture", "subtitle", "badges", "strip", "play")
MAX_PICKER_FIELDS = 3
MAX_PICKER_BEFORE = 12
MAX_STRIP = 24
UNITS = ("seconds", "minutes", "hours", "days")
# Sound runs in seconds: in a view in another unit nothing plays, mixes or is timed by speech, so these keys have no place in it.
SOUND_LANE_KEYS = ("audio", "bed", "cover", "estimate_from", "words", "nudge", "recording", "volume", "loop", "waveform")
SOUND_SPINE_KEYS = ("clip", "word_cues", "starts_during", "cut_in")
SECONDS_KEYS = ("hold", "lead", "gap", "tail")
ENTRY_SECONDS_KEYS = (*SECONDS_KEYS, "picture_lead")
IN_LANE_KEYS = ("nudge", "simultaneous", "words")
# A view placed by date (`spine.start`) has no order to follow, so these, which wrap or pause between consecutive items, have no place in it.
IN_ORDER_SPINE_KEYS = ("group", "bands", "cards", "scene_break")
RANGE_KEYS = ("from", "to")
# The lane shapes made of pieces, which `per` can split into rows; a bed, a cover and marks are drawn per item.
PIECE_SHAPES = ("in", "placed", "start")

_ID = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")


def _field(spec: dict, key: str, label: str, *, required: bool = False) -> str | None:
    value = spec.get(key)
    if value is None:
        return f"{label} needs {key}, a field key" if required else None
    return None if isinstance(value, str) and VIEW_FIELD.match(value) else f"{label}: {key} must be a field key"


def _fields(spec: dict, keys: tuple[str, ...], label: str) -> str | None:
    return next((problem for key in keys if (problem := _field(spec, key, label))), None)


def _slug(spec: dict, key: str, label: str) -> str | None:
    value = spec.get(key)
    return None if isinstance(value, str) and SLUG.match(value) else f"{label} needs {key}, an entry type slug"


def payload_problem(payload: dict, slug: str) -> str | None:
    """Why this view payload is not acceptable (None when it is). Pure: it looks at the definition alone, never at the workspace, so a package
    installs even before its entry types exist; a missing type is the view page's message to give."""
    label = f"view {slug!r}"
    if payload.get("kind") not in VIEW_KINDS:
        return f"{label} has kind {payload.get('kind')!r}; it must be one of {', '.join(VIEW_KINDS)}"
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        return f"{label} needs a title"
    if problem := _slug(payload, "entry_type", label) or _field(payload, "aspect", label):
        return problem
    spine = payload.get("spine")
    if not isinstance(spine, dict):
        return f"{label} needs a spine: the entry type laid out in time, {{entry_type, of, ...}}"
    if (
        problem := _check_spine(spine, f"{label} spine")
        or _check_item_run(spine.get("run"), f"{label} spine")
        or _check_review(spine, f"{label} spine")
        or _check_bands(spine, f"{label} spine")
        or _check_cards(spine.get("cards"), f"{label} spine")
        or _check_scene_break(spine.get("scene_break"), f"{label} spine")
        or _check_cut_in(spine.get("cut_in"), f"{label} spine")
    ):
        return problem
    lanes = payload.get("lanes", [])
    if not isinstance(lanes, list) or len(lanes) > MAX_LANES:
        return f"{label}: lanes is a list of at most {MAX_LANES}"
    seen: set[str] = set()
    for n, lane in enumerate(lanes, 1):
        if not isinstance(lane, dict):
            return f"lane {n} of {label} is not an object"
        lid = lane.get("id")
        if not isinstance(lid, str) or not _ID.match(lid):
            return f"lane {n} of {label} needs an id of lowercase letters, digits, - or _"
        if lid in seen:
            return f"lane {lid!r} of {label} is used twice"
        seen.add(lid)
        if problem := _check_lane(lane, f"lane {lid!r} of {label}"):
            return problem
    if problem := _check_word_cues(spine.get("word_cues"), lanes, f"{label} spine"):
        return problem
    if problem := _check_clip(spine.get("clip"), lanes, f"{label} spine"):
        return problem
    return (
        _check_unit(payload, spine, lanes, label)
        or _check_dates(payload, spine, lanes, label)
        or _check_rows(payload, lanes, label)
        or _check_actions(payload.get("actions"), label)
        or _check_sidebar(payload.get("sidebar"), label)
        or _check_picker(payload.get("picker"), spine, label)
    )


def _check_unit(payload: dict, spine: dict, lanes: list[dict], label: str) -> str | None:
    """``unit``: what the view's lengths and offsets count. Any but seconds refuses the keys of sound, which runs in seconds."""
    unit = payload.get("unit", "seconds")
    if unit not in UNITS:
        return f"{label}: unit is one of {', '.join(UNITS)}, what every length and offset of the view counts"
    if unit == "seconds" or not (key := _sound_key(payload, spine, lanes)):
        return None
    return f"{label} counts in {unit}, but {key} is for sound or video, which run in seconds: a view in {unit} has none (leave unit out for seconds)"


def _check_dates(payload: dict, spine: dict, lanes: list[dict], label: str) -> str | None:
    """``spine.start``, a lane's ``start`` and ``range``: a view placed by date, in a unit of the calendar, instead of one item after another."""
    dated_lane = next((lane.get("id") for lane in lanes if lane.get("start") is not None), None)
    if spine.get("start") is None:
        if dated_lane is not None:
            return f"lane {dated_lane!r} of {label}: start places its pieces by date, which needs spine.start (a view is placed by date or in order)"
        return None if payload.get("range") is None else f"{label}: range widens a view placed by date, so the spine needs start"
    unit = payload.get("unit", "seconds")
    if unit == "seconds":
        return f"{label}: spine.start places items by date, which needs a unit of minutes, hours or days (in seconds items run one after another)"
    if key := next((k for k in IN_ORDER_SPINE_KEYS if spine.get(k) is not None), None):
        return f"{label}: spine.{key} follows items one after another, so a view placed by date (spine.start) has none"
    found = payload.get("range")
    if found is None:
        return None
    if not isinstance(found, dict) or not found or set(found) - set(RANGE_KEYS):
        return f"{label}: range is {{from?, to?}}, date fields on the view's entry that widen what the view shows (an empty week still shows)"
    return _fields(found, RANGE_KEYS, f"{label} range")


def _check_rows(payload: dict, lanes: list[dict], label: str) -> str | None:
    """A lane's ``per``: its pieces drawn on one row per value of a field (a person, a room), sorted by ``per_order``."""
    for lane in lanes:
        where = f"lane {lane.get('id')!r} of {label}"
        if lane.get("per") is None:
            if lane.get("per_order") is not None:
                return f"{where}: per_order sorts the rows of per, so it needs per"
            continue
        if problem := _fields(lane, ("per", "per_order"), where):
            return problem
        if not any(lane.get(k) is not None for k in PIECE_SHAPES):
            return f"{where}: per splits a lane's pieces into rows, so it is for a lane with in, placed or start, not a bed, cover or marks"
        # The player, the mixer and dragging go by a lane's own rows; a lane drawn per value keeps out of their way rather than teach them rows.
        if key := next((k for k in (*SOUND_LANE_KEYS, *IN_LANE_KEYS) if lane.get(k) is not None), None):
            return f"{where}: per draws a row per value, which sound and dragging do not follow: leave out {key} or per"
        if payload.get("unit", "seconds") == "seconds" and lane.get("placed") is not None:
            return f"{where}: in seconds a placed lane's pieces are dragged on its own rows, so per is not for it"
    return None


def _sound_key(payload: dict, spine: dict, lanes: list[dict]) -> str | None:
    """The first key of the view that plays, mixes or times by speech, as a reader would find it; None when there is none."""
    seconds = spine.get("seconds") if isinstance(spine.get("seconds"), dict) else {}
    entry = seconds.get("entry") if isinstance(seconds.get("entry"), dict) else {}
    picker = payload.get("picker") if isinstance(payload.get("picker"), dict) else {}
    found = [f"spine.{k}" for k in SOUND_SPINE_KEYS if spine.get(k) is not None]
    found += [f"spine.seconds.{where}picture_lead" for where, keys in (("", seconds), ("entry.", entry)) if keys.get("picture_lead") is not None]
    for lane in lanes:
        placed = lane.get("placed") if isinstance(lane.get("placed"), dict) else {}
        found += [f"lane {lane.get('id')!r} {k}" for k in SOUND_LANE_KEYS if lane.get(k) is not None]
        found += [f"lane {lane.get('id')!r} placed.volume"] if placed.get("volume") is not None else []
    found += ["picker.play"] if picker.get("play") is not None else []
    return found[0] if found else None


def _check_picker(spec: Any, spine: dict, label: str) -> str | None:
    """``picker``: the entries to open drawn as cards, ``{picture?, subtitle?, badges?, strip?, play?}`` (absent: the plain list)."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or set(spec) - set(PICKER_KEYS):
        return f"{label}: picker is {{{', '.join(f'{k}?' for k in PICKER_KEYS)}}}, how the entries to open are drawn as cards"
    if problem := _fields(spec, ("picture", "play"), f"{label} picker"):
        return problem
    sub = spec.get("subtitle")
    items = [sub] if isinstance(sub, str | dict) else sub
    if sub is not None and not (isinstance(items, list) and 1 <= len(items) <= MAX_PICKER_FIELDS and all(_subtitle_item(i) for i in items)):
        return (
            f"{label}: picker.subtitle is a field key, or a list of up to {MAX_PICKER_FIELDS}, each a key or {{field, before?}} "
            f"(before: up to {MAX_PICKER_BEFORE} characters)"
        )
    badges = spec.get("badges")
    if badges is not None and not (
        isinstance(badges, list) and 1 <= len(badges) <= MAX_PICKER_FIELDS and all(isinstance(b, str) and VIEW_FIELD.match(b) for b in badges)
    ):
        return f"{label}: picker.badges is a list of up to {MAX_PICKER_FIELDS} field keys"
    strip = spec.get("strip")
    if strip is None or strip is False:
        return None
    if not (strip is True or (isinstance(strip, dict) and not set(strip) - {"limit"})):
        return f"{label}: picker.strip is true or {{limit?}}, a filmstrip of the spine's pictures"
    limit = strip.get("limit") if isinstance(strip, dict) else None
    if limit is not None and not (isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= MAX_STRIP):
        return f"{label}: picker.strip.limit is a whole number from 1 to {MAX_STRIP}"
    if not spine.get("picture"):
        return f"{label}: picker.strip shows the spine's pictures, so the spine needs picture"
    return None


def _subtitle_item(item: Any) -> bool:
    if isinstance(item, str):
        return bool(VIEW_FIELD.match(item))
    if not isinstance(item, dict) or set(item) - {"field", "before"} or not (isinstance(item.get("field"), str) and VIEW_FIELD.match(item["field"])):
        return False
    before = item.get("before")
    return before is None or (isinstance(before, str) and 0 < len(before) <= MAX_PICKER_BEFORE)


def _check_sidebar(spec: Any, label: str) -> str | None:
    """``sidebar``: a link to the view in the sidebar, ``true`` or ``{label?, icon?}`` (``false`` or absent: none)."""
    if spec is None or isinstance(spec, bool):
        return None
    shape = f"{label}: sidebar is true or {{label?, icon?}}, a link to the view in the sidebar"
    if not isinstance(spec, dict) or set(spec) - {"label", "icon"}:
        return shape
    for key, most in (("label", MAX_SIDEBAR_LABEL), ("icon", MAX_SIDEBAR_ICON)):
        value = spec.get(key)
        if value is not None and not (isinstance(value, str) and value.strip() and len(value) <= most):
            return f"{label}: sidebar.{key} is a text of 1 to {most} characters"
    return None


def _check_word_cues(spec: Any, lanes: list[dict], label: str) -> str | None:
    """`spine.word_cues`: {field, lane, sounds?}: a JSON list on each item of cues on words of the `in` lane `lane`, with sounds from the
    placed lane `sounds`."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or set(spec) - {"field", "lane", "sounds"}:
        return f"{label}: word_cues is {{field, lane, sounds?}}"
    if problem := _field(spec, "field", f"{label} word_cues", required=True):
        return problem
    shapes = {lane.get("id"): ("in" if lane.get("in") is not None else "placed" if lane.get("placed") is not None else "") for lane in lanes}
    if shapes.get(spec.get("lane")) != "in":
        return f"{label}: word_cues.lane must be the id of a lane with `in` (the pieces the cues sit on)"
    if spec.get("sounds") is not None and shapes.get(spec.get("sounds")) != "placed":
        return f"{label}: word_cues.sounds must be the id of a lane with `placed` (the sounds a cue plays)"
    return None


CLIP_KEYS = (
    *("field", "look", "corner", "size", "shape", "audio", "volume", "start", "end"),
    *("seconds", "has_audio", "poster", "text", "words", "width", "height"),  # what a job that looks at the file fills in
    "recording",  # the item's field naming its Recording, read before those (the Media package's `recording`)
)


def _check_clip(spec: Any, lanes: list[dict], label: str) -> str | None:
    """`spine.clip`: {field, lane?, ...}: the fields of each item's clip, its sound drawn in the `in` lane `lane`."""
    if spec is None:
        return None
    if not isinstance(spec, dict) or set(spec) - {*CLIP_KEYS, "lane"}:
        return f"{label}: clip is {{field, lane?, {', '.join(f'{k}?' for k in CLIP_KEYS[1:])}}}"
    if problem := _field(spec, "field", f"{label} clip", required=True) or _fields(spec, CLIP_KEYS[1:], f"{label} clip"):
        return problem
    if spec.get("lane") is not None and not any(lane.get("id") == spec["lane"] and lane.get("in") is not None for lane in lanes):
        return f"{label}: clip.lane must be the id of a lane with `in` (where its sound is drawn)"
    return None


CUT_IN_KEYS = ("field", "transition", "transition_seconds")


def _check_cut_in(spec: Any, label: str) -> str | None:
    """`spine.cut_in`: the boolean field that makes an item's picture a cut-in over the film, or {field, transition?, transition_seconds?}."""
    if spec is None:
        return None
    if isinstance(spec, str):
        return None if VIEW_FIELD.match(spec) else f"{label}: cut_in must be a field key (or {{field, transition?, transition_seconds?}})"
    if not isinstance(spec, dict) or set(spec) - set(CUT_IN_KEYS):
        return f"{label}: cut_in is a field key, or {{field, transition?, transition_seconds?}}"
    return _field(spec, "field", f"{label} cut_in", required=True) or _fields(spec, CUT_IN_KEYS[1:], f"{label} cut_in")


MAX_BANDS = 2
CARD_KINDS = ("intro", "outro")


def _check_scene_break(spec: Any, label: str) -> str | None:
    """`spine.scene_break`: {field, seconds}: a pause after an item whose next item holds a different value in `field`."""
    if spec is None:
        return None
    if not isinstance(spec, dict):
        return f"{label}: scene_break is {{field, seconds}}"
    return _fields({k: spec.get(k) for k in ("field", "seconds")}, ("field", "seconds"), f"{label} scene_break") or next(
        (f"{label} scene_break needs {k}, a field key" for k in ("field", "seconds") if spec.get(k) is None), None
    )


def _check_cards(cards: Any, label: str) -> str | None:
    """`spine.cards`: a title card before the items and an end card after them, from fields on the view's entry."""
    if cards is None:
        return None
    if not isinstance(cards, dict) or any(k not in CARD_KINDS for k in cards):
        return f"{label}: cards is {{intro?, outro?}}, each {{title, seconds?, default_seconds?, label?}}"
    for kind, card in cards.items():
        where = f"{label} cards.{kind}"
        if not isinstance(card, dict):
            return f"{where} is {{title, seconds?, default_seconds?, label?}}"
        if (problem := _field(card, "title", where, required=True)) or (problem := _field(card, "seconds", where)):
            return problem
        if not _number_between(card, "default_seconds", 0.1, 60):
            return f"{where}: default_seconds must be a number of seconds from 0.1 to 60"
        if card.get("label") is not None and (not isinstance(card["label"], str) or not card["label"].strip() or len(card["label"]) > 30):
            return f"{where}: label is a short text"
    return None


def _check_bands(spine: dict, label: str) -> str | None:
    """`spine.bands`: extra bands over the strip, each wrapping the consecutive items that share a value (the beats of one scene). A band's
    `run` runs `spine.run` for its items, so it needs one; its `assign` writes its field on the items picked, so it never names the field that
    puts an item in the view (`spine.of`): a beat moved to another story would only vanish from this one."""
    bands = spine.get("bands")
    if bands is None:
        return None
    shape = "{entry_type, field, id?, title?, run?, assign?}"
    if not isinstance(bands, list) or len(bands) > MAX_BANDS:
        return f"{label}: bands is a list of at most {MAX_BANDS}, each {shape}"
    seen: set[str] = set()
    for band in bands:
        if not isinstance(band, dict):
            return f"{label}: each band is {shape}"
        if (problem := _slug(band, "entry_type", f"{label} band")) or (problem := _field(band, "field", f"{label} band", required=True)):
            return problem
        if band.get("id") is not None and not (isinstance(band["id"], str) and _ID.match(band["id"])):
            return f"{label}: band id must be a short lowercase name"
        if band.get("title") is not None and (not isinstance(band["title"], str) or not band["title"].strip() or len(band["title"]) > 40):
            return f"{label}: band title is a short text"
        key = band.get("id") or band["field"]
        if key in seen:
            return f"{label}: band {key!r} is used twice"
        seen.add(key)
        if flag := next((k for k in ("run", "assign") if band.get(k) is not None and not isinstance(band[k], bool)), None):
            return f"{label}: band {key!r} {flag} is true or false"
        if band.get("run") and spine.get("run") is None:
            return f"{label}: band {key!r} has run, which runs spine.run for the band's items, so it needs spine.run"
        if band.get("assign") and band["field"] == spine.get("of"):
            return f"{label}: band {key!r} has assign, which writes {band['field']!r}, the field that puts an item in this view (spine.of)"
    return None


def _check_item_run(run: Any, label: str) -> str | None:
    """`spine.run`: a button on each item that runs a workflow for just that item (a quick draft of one beat)."""
    if run is None:
        return None
    shape = f"{label}: run is {{workflow, entry, item, field, label?, inputs?}}"
    if not isinstance(run, dict):
        return shape
    if not isinstance(run.get("workflow"), str) or not SLUG.match(run["workflow"]):
        return f"{label}: run.workflow is the slug of a workflow the package brings"
    if problem := _fields(run, ("entry", "item", "field"), f"{label} run"):
        return problem
    if any(run.get(k) is None for k in ("entry", "item", "field")):
        return shape
    if run.get("label") is not None and (not isinstance(run["label"], str) or not run["label"].strip() or len(run["label"]) > 40):
        return f"{label}: run.label is a short text"
    return _check_run({"entry": run["entry"], "inputs": run.get("inputs")}, ["workflow"], "run", label)


def _check_review(spine: dict, label: str) -> str | None:
    """`spine.review`: Keep and Redo buttons on the items whose status says they are waiting to be looked at (a still that was made)."""
    review = spine.get("review")
    if review is None:
        return None
    shape = f"{label}: review is {{ready: [statuses], keep: status, redo: status}}"
    if not isinstance(review, dict):
        return shape
    if not isinstance(spine.get("status"), str):
        return f"{label}: review writes the item's status, so the spine needs `status`, the field that holds it"
    ready = review.get("ready")
    if not isinstance(ready, list) or not 1 <= len(ready) <= 6 or any(not isinstance(v, str) or not _ID.match(v) for v in ready):
        return f'{label}: review.ready is one to six statuses (the ones that show the buttons), e.g. ["made"]'
    for key in ("keep", "redo"):
        if not isinstance(review.get(key), str) or not _ID.match(review[key]):
            return f"{label}: review.{key} is the status the {key} button writes"
    return None


def _check_spine(spine: dict, label: str) -> str | None:
    if (problem := _slug(spine, "entry_type", label)) or (problem := _field(spine, "of", label, required=True)):
        return problem
    if problem := _fields(spine, ("order", "picture", "text", "status", "title", "starts_during", "start"), label):
        return problem
    group = spine.get("group")
    if group is not None:
        if not isinstance(group, dict):
            return f"{label}: group is {{entry_type, field, order?}}"
        if (problem := _slug(group, "entry_type", f"{label} group")) or (problem := _field(group, "field", f"{label} group", required=True)):
            return problem
        if problem := _field(group, "order", f"{label} group"):
            return problem
    seconds = spine.get("seconds")
    if seconds is None:
        return None
    if not isinstance(seconds, dict):
        return f"{label}: seconds names the fields that time an item, {{hold, lead, gap, tail, defaults}}"
    if problem := _fields(seconds, (*SECONDS_KEYS, "picture_lead"), f"{label} seconds"):
        return problem
    entry = seconds.get("entry", {})
    if not isinstance(entry, dict) or any(k not in ENTRY_SECONDS_KEYS for k in entry):
        return f"{label}: seconds.entry names fields on the view's entry for {', '.join(ENTRY_SECONDS_KEYS)}"
    if problem := _fields(entry, ENTRY_SECONDS_KEYS, f"{label} seconds.entry"):
        return problem
    defaults = seconds.get("defaults", {})
    if not isinstance(defaults, dict) or any(k not in SECONDS_KEYS for k in defaults):
        return f"{label}: seconds.defaults holds numbers for {', '.join(SECONDS_KEYS)}"
    bad = next((k for k, v in defaults.items() if isinstance(v, bool) or not isinstance(v, int | float) or v < 0), None)
    return None if bad is None else f"{label}: seconds.defaults.{bad} must be a number of seconds, 0 or more"


def _number_between(spec: dict, key: str, low: float, high: float) -> bool:
    value = spec.get(key)
    return value is None or (not isinstance(value, bool) and isinstance(value, int | float) and low <= value <= high)


def _check_bed(bed: Any, label: str) -> str | None:
    if not isinstance(bed, dict):
        return f"{label}: bed is {{field, via?, entry_type?, volume?, item_volume?}}"
    if problem := _field(bed, "field", f"{label} bed", required=True):
        return problem
    if problem := _fields(
        bed,
        (
            "via",
            "volume",
            "item_volume",
            "muffled",
            "fade_in",
            "fade_out",
            "start_fade",
            "end_fade",
            "entry_fade_in",
            "entry_fade_out",
            "item_fade_in",
            "item_fade_out",
            "item_ramp_in",
            "item_ramp_out",
            "duck",
            "item_field",
            "item_heard",
            "entry_field",
            "entry_volume",
            "entry_item_volume",
            "entry_via_volume",
            "entry_via_muffled",
        ),
        f"{label} bed",
    ):
        return problem
    if (bed.get("via") is None) != (bed.get("entry_type") is None):
        return f"{label}: bed.via (the spine item's field naming the entry) and bed.entry_type go together"
    if bed.get("entry_type") is not None and (problem := _slug(bed, "entry_type", f"{label} bed")):
        return problem
    for key in ("default_fade_in", "default_fade_out", "ramp"):
        if not _number_between(bed, key, 0, 30):
            return f"{label}: bed.{key} must be a number of seconds from 0 to 30"
    if not _number_between(bed, "default_volume", 0, 1):
        return f"{label}: bed.default_volume must be a number from 0 to 1"
    return None


def _check_lane(lane: dict, label: str) -> str | None:
    if not isinstance(lane.get("title"), str) or not lane["title"].strip():
        return f"{label} needs a title"
    if problem := _slug(lane, "entry_type", label):
        return problem
    shapes = [k for k in ("in", "placed", "start", "bed", "cover", "marks") if lane.get(k) is not None]
    if len(shapes) != 1:
        return (
            f"{label}: one of `in` (the field holding the spine item's slug), `placed` ({{field, ref, at}}), "
            "`start` (a date field: each piece placed by its own date), `bed` ({field, via?}), `cover` ({field, via?}) or `marks` ({field, via?})"
        )
    if problem := _field(lane, "of", label, required=shapes in (["in"], ["start"])):
        return problem
    if shapes in (["in"], ["start"]) and (problem := _field(lane, shapes[0], label)):
        return problem
    if (placed := lane.get("placed")) is not None:
        if not isinstance(placed, dict):
            return f"{label}: placed is {{field, ref, at}}"
        for key in ("field", "ref", "at"):
            if problem := _field(placed, key, f"{label} placed", required=True):
                return problem
        if problem := _field(placed, "volume", f"{label} placed"):  # the key inside each cue holding its own level (0 to 1)
            return problem
        if (filt := placed.get("filter")) is not None and not (
            isinstance(filt, dict) and filt and all(VIEW_FIELD.match(k) and isinstance(v, str) and v for k, v in filt.items())
        ):
            return f"{label}: placed.filter is {{field: text}}, the values an entry must hold to be offered (kind: effect)"
    if (bed := lane.get("bed")) is not None and (problem := _check_bed(bed, label)):
        return problem
    if (cover := lane.get("cover")) is not None:
        if problem := _check_cover(cover, label):
            return problem
    if (marks := lane.get("marks")) is not None and (problem := _check_marks(marks, label)):
        return problem
    if (opens := lane.get("open")) is not None:
        if not isinstance(opens, dict):
            return f"{label}: open is {{wizard}}, the guided setup a piece opens on instead of its own page"
        if problem := _slug(opens, "wizard", f"{label} open"):
            return problem
    if shapes != ["in"] and any(lane.get(k) is not None for k in IN_LANE_KEYS):
        return f"{label}: {', '.join(IN_LANE_KEYS)} are for an `in` lane (pieces timed one after another)"
    keys = ("order", "off", "text", "who", "audio", "waveform", "seconds", "volume", "loop", "estimate_from", "status", "recording", *IN_LANE_KEYS)
    if problem := _fields(lane, keys, label):
        return problem
    if lane.get("recording") is not None and lane.get("audio") is None:
        return f"{label}: recording needs audio, the file its Recording must be of"
    return None


def _check_cover(cover: Any, label: str) -> str | None:
    if not isinstance(cover, dict):
        return f"{label}: cover is {{field, blend?, opacity?, via?, entry_type?, card?}}"
    if problem := _field(cover, "field", f"{label} cover", required=True):
        return problem
    if problem := _fields(cover, ("blend", "opacity", "via"), f"{label} cover"):
        return problem
    if (cover.get("via") is None) != (cover.get("entry_type") is None):
        return f"{label}: cover.via (the spine item's field naming the entry) and cover.entry_type go together"
    if cover.get("entry_type") is not None and (problem := _slug(cover, "entry_type", f"{label} cover")):
        return problem
    if (card := cover.get("card")) is not None:
        if not isinstance(card, dict):
            return f"{label}: cover.card is {{title, text?, delay?, default_delay?, name?}}"
        where = f"{label} cover.card"
        if (problem := _field(card, "title", where, required=True)) or (problem := _fields(card, ("text", "delay"), where)):
            return problem
        default = card.get("default_delay")
        if default is not None and (isinstance(default, bool) or not isinstance(default, int | float) or default < 0 or default > 60):
            return f"{label}: cover.card.default_delay is seconds, 0 to 60"
        name = card.get("name")
        if name is not None and (not isinstance(name, str) or not name.strip() or len(name) > 40):
            return f"{label}: cover.card.name is a short text"
    return None


MAX_MARK_WORDS = 40  # how many values a marks lane may name, and the longest a label or icon may be
_MARK_TEXT = 40


def _check_marks(marks: Any, label: str) -> str | None:
    if not isinstance(marks, dict):
        return f"{label}: marks is {{field, via?, entry_type?, labels?, icons?, other?}}"
    if problem := _field(marks, "field", f"{label} marks", required=True):
        return problem
    if problem := _field(marks, "via", f"{label} marks"):
        return problem
    if (marks.get("via") is None) != (marks.get("entry_type") is None):
        return f"{label}: marks.via (the spine item's field naming the entry) and marks.entry_type go together"
    if marks.get("entry_type") is not None and (problem := _slug(marks, "entry_type", f"{label} marks")):
        return problem
    for key in ("labels", "icons"):
        words = marks.get(key)
        if words is None:
            continue
        if not (
            isinstance(words, dict)
            and 0 < len(words) <= MAX_MARK_WORDS
            and all(isinstance(k, str) and k and isinstance(v, str) and v.strip() and len(v) <= _MARK_TEXT for k, v in words.items())
        ):
            return f"{label}: marks.{key} is {{value: text}}, at most {MAX_MARK_WORDS} values and {_MARK_TEXT} characters each"
    if (merge := marks.get("merge")) is not None and not (
        isinstance(merge, list) and 0 < len(merge) <= MAX_MARK_WORDS and all(isinstance(v, str) and v and len(v) <= _MARK_TEXT for v in merge)
    ):
        return f"{label}: marks.merge is a list of the values whose blocks run together, at most {MAX_MARK_WORDS}"
    if (other := marks.get("other")) is not None:
        if not isinstance(other, dict) or not isinstance(other.get("label"), str) or not other["label"].strip() or len(other["label"]) > _MARK_TEXT:
            return f"{label}: marks.other is {{field, label}}, what an item shows when that field holds something of its own"
        return _field(other, "field", f"{label} marks.other", required=True)
    return None


def _check_run(run: Any, targets: list[str], action_label: str, label: str) -> str | None:
    """`run` makes a workflow action start the workflow at once: {entry: the input that receives the entry's slug, inputs?: fixed values}."""
    if targets != ["workflow"]:
        return f"{label}: action {action_label!r} runs a workflow, so it needs `workflow`, not a wizard"
    if not isinstance(run, dict) or not isinstance(run.get("entry"), str) or not NAME.match(run["entry"]):
        return f"{label}: action {action_label!r} run is {{entry, inputs?}}: entry is the workflow input that gets the entry's slug"
    inputs = run.get("inputs")
    if inputs is not None and not (
        isinstance(inputs, dict) and len(inputs) <= 8 and all(NAME.match(k) and isinstance(v, str | int | float | bool) for k, v in inputs.items())
    ):
        return f"{label}: action {action_label!r} run.inputs is up to 8 input names with text, number or yes/no values"
    return None


def _check_actions(actions: Any, label: str) -> str | None:
    if actions is None:
        return None
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
        return f"{label}: actions is a list of at most {MAX_ACTIONS} buttons, each {{label, wizard}} or {{label, workflow}}"
    for action in actions:
        if not isinstance(action, dict) or not isinstance(action.get("label"), str) or not action["label"].strip():
            return f"{label}: each action needs a label"
        targets = [k for k in ("wizard", "workflow") if action.get(k) is not None]
        if len(targets) != 1 or not isinstance(action[targets[0]], str) or not SLUG.match(action[targets[0]]):
            return f"{label}: action {action['label']!r} names either a wizard or a workflow by slug"
        if (run := action.get("run")) is not None and (problem := _check_run(run, targets, action["label"], label)):
            return problem
    return None
