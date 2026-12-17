# Animdown 1

Animdown is a way to write a film down as text. An Animdown file lists a film's cuts in order and says, for each
one, how long it lasts, which drawing it shows, what happens in it, and which sounds and words play over it. A
renderer turns the file into the film (an MP4, an e-konte storyboard, credits). The drawings themselves are not in
the file: it refers to them by path, and they are made by people.

Markdown is a text file with conventions; Animdown is a YAML file with conventions. Any YAML or JSON parser
reads it. This document defines the conventions: what each field means, and the rules that keep the file the same
film for a long time.

Animdown grew out of the `.animatic.yaml` file of *Blushed* (De Anza College, FTV D072G, Fall 2026), a 2:50
animatic. [`examples/blushed/blushed.ad`](examples/blushed/blushed.ad) is that film in Animdown 1 and is the
first conformance file: every Animdown 1 reader must accept it. [`tools/render.py`](tools/render.py) is the
reference renderer: it renders an Animdown file to an MP4, the way a Markdown renderer turns `.md` into HTML.

This is revision 1.1 of Animdown 1. It adds three features to 1.0, each named in `requires` (§9) by the files that
use it: `fps-ratio` (frame rates like 23.976, §3), `colors` (a background and fade colour other than white paper,
§4.2) and `camera` (a framing or a move across a cut's drawing, §4.3). A 1.0 file is a 1.1 file unchanged.

The words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## 1. The file

- **Extension.** `.ad` (for example `blushed.ad`). Readers MUST NOT rely on the extension: a file is identified
  by its first line (below). Readers SHOULD accept any extension a past version of this spec named.
- **Encoding.** UTF-8, without a byte order mark.
- **First line.** The first line of the file is exactly `animdown: 1`, with nothing after it. The number is the
  major version of this spec the file follows. A file written as JSON instead (see below) starts with `{` and has a
  top-level member `"animdown": 1`.
- **Data model.** The file's meaning is defined on the JSON data model: objects, arrays, strings, numbers,
  booleans. YAML is the preferred way to write it, for people. Because JSON is valid YAML 1.2, a program MAY
  write an Animdown file as JSON, and it is still a valid Animdown file.
- **Paths.** Every path in the file is relative to the file's own folder, unless a field says otherwise (sound
  files are relative to `sounds`). Paths use `/` between folders, never `\`, and never start with `/` or a drive
  letter.

### 1.1 The YAML subset

YAML guesses types, and its guesses differ between versions and parsers. Animdown keeps to a subset that reads
the same everywhere:

1. **No anchors, aliases, tags, merge keys (`<<`), or multiple documents.** Readers MUST load with a safe loader
   and MUST reject a file that uses any of them.
2. **The schema decides types, not the parser.** Where this spec says a field is a string, a reader MUST treat a
   value YAML parsed as a number or boolean as the text it was written as. Writers MUST quote any string YAML
   could read as something else (see §2.2 for ids).
3. **Times carry a unit or are plain seconds** (§2.1). A time is never written `1:30`: YAML 1.1 parsers read that
   as the number 90.
4. **One clip per line.** A sound or text clip SHOULD be written as one flow mapping on one line
   (`- {at: 0.3, file: sfx/beep, level: -14}`), so a change to a clip is a change to one line.
5. **Comments are allowed but are not part of the film.** A tool that rewrites the file MAY drop them. A decision
   that must survive belongs in a `note` field (shots, sounds and texts have one).
6. **No key twice** in one object. Readers MUST reject a file that repeats a key.
7. **Only JSON values.** Numbers are finite (no `.inf` or `.nan`) and are written without leading zeros (`10`, not
   `010`, which YAML 1.1 reads as 8); booleans are written `true` and `false`, nothing else (`yes` is a boolean in
   YAML 1.1 and a string in 1.2); keys are strings; nothing is a date (`2026-12-16` must be quoted). Readers MUST
   reject anything else.

## 2. Values

### 2.1 Time

A time is either

- a number: seconds (`2.5`, `-0.94`), or
- a string: a number followed by `s` (seconds) or `f` (frames at the film's `fps`): `"2.5s"`, `"60f"`. In YAML
  the quotes are not needed: `2.5s`.

Nothing else is a time. A reader MUST reject a time it cannot read this way.

### 2.2 Ids

A shot's id (`shot`) names it: `1`, `7A`, `26B2`, `END`. Ids are strings made of letters, digits, `_` and `.`, and
are compared exactly (case-sensitive: `END` and `end` are different). No two shots share an id, and no shot is
named `end`, which §5 reserves for the end of the film.

An id MAY be written unquoted when YAML 1.1 and YAML 1.2 both read it as text (`7A`, `26B2`, `END`), or when it
is a whole number without leading zeros (`1`, `53`), which readers turn into its decimal text (`1` is the id `"1"`).
Anything else MUST be quoted: ids with leading zeros (`"07"`), an `e` or `E` between digits (`"1e3"`, `"27E2"`,
which YAML 1.2 reads as 2700), a `.` (`"4.1"`), `_` (`"1_000"`), a `0x`, `0o` or `0b` prefix, or one of YAML's
words (`y`, `n`, `yes`, `no`, `on`, `off`, `true`, `false`, `null`, in any case).

### 2.3 Level

A sound's level is a number of decibels: the file's loudest sample is set to this level (`-12` is the default;
`-30` is quiet).

## 3. The film

The top level of the file is an object.

| Key | Type | Meaning | Default |
|---|---|---|---|
| `animdown` | integer | The spec's major version. Required, first. | |
| `title` | string | The film's name. | the file name |
| `about` | string | What the film is, in a few sentences. | |
| `fps` | integer or string | Frames per second. Each cut lasts a whole number of frames at this rate (§4.1). A rate that is not whole is a ratio of whole numbers in a string: `"24000/1001"` (23.976), `"30000/1001"` (29.97); a file that writes one requires `fps-ratio`. Never a decimal: `23.976` is not the rate it names. | `24` |
| `size` | string | Picture size in square pixels, `WxH`: `1920x1080`. Both are even (video's colour is stored at half resolution). | `1920x1080` |
| `sounds` | path | The folder sound `file` paths are relative to. | the file's folder |
| `references` | path or list of paths | Pictures to draw from (character sheets): image files or folders of them. | |
| `background`, `fade` | colour | The film's colours (§4.2). Requires `colors`. | white |
| `cut-labels` | boolean | Draw each shot's id in the corner of the compiled picture. | `true` |
| `post` | object | The film's look over the finished picture (§7). | none |
| `styles` | object | Named text styles (§6.1). | |
| `requires` | array of strings | Features a renderer must support to render this film (§9). Revision 1.1 defines `fps-ratio`, `colors` and `camera`. | |
| `export` | path | Where the compiled MP4 goes. | `<name>.mp4` beside the file |
| `ekonte` | path | Where the compiled e-konte PDF goes. | `<name>-ekonte.pdf` beside the file |
| `shots` | array | The cuts, in order (§4). Required. | |

## 4. Shots

`shots` is the film: an array of cuts, played in order. Each is an object.

| Key | Type | Meaning |
|---|---|---|
| `shot` | id | The cut's id (§2.2). Required. |
| `time` | time | How long the cut lasts; at least one frame. Required. |
| `image` | path | The drawing the cut shows: scaled to fit the picture whole, centred, on white paper. Without `image`, the cut is blank paper. |
| `action` | string | What happens (the e-konte's ACTION column). |
| `dialogue` | array | Lines spoken, each `{NAME: line}` or a plain string (the e-konte's DIALOGUE column). |
| `note` | string | A production note: a decision and its reason. Not shown in the film. |
| `card` | boolean | `true` for a title, character or credit card: no cut number is drawn on it. |
| `in`, `out` | time | The picture fades in from, or out to, the fade colour over this long (§4.2). |
| `background` | colour | What shows where the drawing doesn't reach, and the whole of a cut without `image` (§4.2). Requires `colors`. |
| `fade` | colour | The colour `in` and `out` fade from and to (§4.2). Requires `colors`. |
| `camera` | object | Which part of the drawing the cut shows, held or moving (§4.3). Requires `camera`. |
| `post` | object or `false` | Changes the film's look for this cut only, or `false` for none of it (§7). |
| `reviewed` | boolean | `false`: not approved yet (§8). |
| `sounds` | array | Sound clips (§5). |
| `texts` | array | Text clips (§6). |

A cut starts where the previous one ends. Times inside a cut (`at`) are measured from its start, so retiming an
earlier cut moves everything in the later ones with them.

### 4.1 Timing

- **Cuts are whole frames.** A cut lasts `time × fps` frames, rounded to the nearest whole number, halves to the
  even one (`2.5f` is 2 frames, `3.5f` is 4). The result MUST be at least 1. A cut starts on the frame where the
  previous one ends: the film's frames are the sum of each cut's rounded frames.
- **Clips are not snapped.** A sound or text clip starts at its cut's start plus `at`, in seconds, and is placed to
  the millisecond or better; it does not snap to frames.
- **Clips are cut to the film.** The part of a clip before the film's start or after its end is not played or shown.
- **A clip's end comes after its start.** `for` is more than 0; a `crop` ends after it starts; an `until` that
  resolves to a moment at or before the clip's start is an error.
- **A frame is a moment.** Frame `n` of the film (from 0) is shown from `n / fps` seconds. With a ratio `fps`, a
  renderer MUST count in that ratio exactly. A 23.976 film counted as 24 gets a frame ahead of its sound every
  42 seconds; *Sita Sings the Blues* ended 4 seconds early that way.

### 4.2 Colours (`colors`)

A colour is a string `#rrggbb`. Paper is white (`#ffffff`) unless the file says otherwise:

- `background` is what a cut shows where its drawing doesn't reach: the bars around a drawing of another shape,
  the whole of a cut without `image`, and what a `camera` move uncovers past the drawing's edge. A film from
  video wants `background: "#000000"`.
- `fade` is the colour `in` and `out` fade from and to: `fade: "#000000"` fades to black.

Both can be set for the whole film (top level) and changed for one cut. `fade` defaults to the cut's
`background`, so a black film fades to black without saying so twice. A fade mixes the picture with the fade
colour in proportion to time: halfway through `in`, the frame is half picture and half colour. The `post` look
(§7) is laid over the result.

### 4.3 Camera (`camera`)

`camera` says which part of a cut's drawing fills the picture. A **framing** is an object:

| Key | Meaning | Default |
|---|---|---|
| `x`, `y` | The point of the drawing at the picture's centre, as a share of the drawing's width and height: `0.5, 0.5` is its middle, `0, 0` its top left corner. | `0.5` |
| `zoom` | How large the drawing is drawn. `1` is the drawing fitted whole (as without `camera`), `2` twice that size, so half of it shows across. More than 0. | `1` |

`camera` is a framing that holds for the whole cut, or a move from one framing to another:

```yaml
- {shot: "12", time: 4s, image: boards/12.png, camera: {zoom: 1.6, x: 0.3}}                      # held
- {shot: "13", time: 6s, image: boards/13.png, camera: {from: {zoom: 1}, to: {zoom: 2, x: 0.7, y: 0.4}, ease: in-out}}
```

| Key | Meaning | Default |
|---|---|---|
| `from`, `to` | The framings the move starts and ends on. | the default framing |
| `at` | When the move starts, from the cut's start. Before it, `from` holds. | `0` |
| `for` | How long the move takes. After it, `to` holds. More than 0. | until the cut's last frame |
| `ease` | `linear`, `in` (starts slow), `out` (ends slow) or `in-out`. | `linear` |

A move's progress at frame time `t` (seconds from the cut's start) is `p = clamp((t - at) / for, 0, 1)`, eased:
`in` is `p²`, `out` is `1 - (1 - p)²`, `in-out` is `3p² - 2p³`. Then `x` and `y` go from `from` to `to` in
proportion to the eased `p`, and `zoom` goes in proportion on a log scale (`from.zoom × (to.zoom / from.zoom)^p`), so
a zoom moves at an even speed to the eye. Without `for`, the move ends on the cut's last frame: its first frame
shows `from` and its last frame shows `to`. `camera` without `from` or `to` is a held framing. A framing key next
to `from` or `to` is an error, and so is `at`, `for` or `ease` on a held framing.

A camera move covers pans, zooms and trucks across one drawing (a motion comic, a pan over a background). It does
not change the drawing: animation inside a cut is the exposure sheet's (§11).

## 5. Sounds

Each sound clip is an object, written on one line.

| Key | Type | Meaning |
|---|---|---|
| `file` | path | The sound, relative to `sounds`. The extension MAY be left out; readers try `.mp3`, `.wav`, `.m4a`, `.aif`, `.aiff`, `.flac`, `.ogg` in that order. Required. |
| `at` | time | When it starts, from the start of its cut. Negative starts before the cut (a pre-lap). Default `0`. |
| `level` | level | Its loudness (§2.3). Default `-12`. |
| `crop` | string | Which part of the file plays: `"41.5-49"` (from 41.5 s to 49 s) or `"41.5-"` (to the end). Times in it follow §2.1. |
| `from` | time | Where in the file it starts. |
| `for` | time | How long it plays. |
| `until` | string | It plays until a point in the film (below); overrides `for` and the end of a `crop` (the crop's start still applies). |
| `in`, `out` | time | Fade in and fade out. `out` fades the clip's end as set by `for`, `crop` with an end, or `until`; on a clip that plays its file to the end, `out` has no effect. |
| `loop` | boolean | Repeat the file; needs `for` or `until`. |
| `pitch` | number | Speed and pitch ratio: `1.19` plays it 19% faster and higher. |
| `fx` | string | A named effect. Animdown 1 defines `phone` (a phone speaker's narrow band). |
| `label` | string | The clip's name, for people (the e-konte's SE column). |
| `note` | string | A decision and its reason. |
| `reviewed` | boolean | `false`: not approved yet (§8). |

A clip uses either `crop` or `from`/`for`, not both. A renderer that can't find a clip's file MUST say so; it MAY render the film
without that clip (a film shared without sounds whose licences forbid it still renders).

**`until`.** A point in the film: `end` (the end of the film), a cut's id (the moment that cut starts), or either
of those plus or minus a time: `50+2`, `40A-0.1`, `END+2`. Because it names a cut rather than a number of seconds,
it follows retimes. Inside `until` and `crop`, a number without a unit is seconds (`50+2` is two seconds after cut
50 starts).

## 6. Text clips

Words over the picture, timed like sounds. Each text clip is an object on one line, or a plain string (the words,
with every other key at its default).

| Key | Type | Meaning |
|---|---|---|
| `text` | string | The words; `\n` starts a new line. Required. |
| `at` | time | When it appears, from the start of its cut. Default `0`. |
| `for` | time | How long it shows. |
| `until` | string | It shows until a point in the film (§5); overrides `for`. Without `for` or `until`, it shows to the end of its cut. |
| `place` | string | `top`, `center` or `bottom`. Default `center`. |
| `size` | number | Letter height in pixels at 1080 lines. Default `100`. |
| `style` | string | A style's name (§6.1). Default `plain`. |
| `in`, `out` | time | Fade in and fade out. |
| `wiggle` | number | It rocks about its middle by this many degrees either way, about three times a second, a whole number of times over its length, so it starts and ends upright. |
| `note` | string | A decision and its reason. |
| `reviewed` | boolean | `false`: not approved yet (§8). |

A text that changes while it shows is several clips one after another.

### 6.1 Styles

`styles` (§3) names the looks a film's text can have:

```yaml
styles:
  title: {font: fonts/DarumadropOne-Regular.ttf, color: "#ffd6e0", under: title-cheeks.png, under-size: 0.27}
```

| Key | Type | Meaning |
|---|---|---|
| `font` | path | A font file (`.ttf`, `.otf`) that comes with the film. |
| `color` | string | The letters' colour, `#rrggbb`. Default white. |
| `under` | path | A picture (PNG with transparency) drawn centred under the words, its top at the bottom of the last line (a line is 1.18 × `size` tall), such as a mark or a flourish. |
| `under-size` | number | The `under` picture's height, as a share of the text's `size`. Default `0.25`. |

Letters always have a dark outline, so they read on any picture. Every film has the style `plain`: white letters in
the renderer's default typeface. `plain` can't be redefined. A film that needs its text to look the same everywhere
names a font file, since a font installed on one computer is missing on another. A text whose `style` is not
defined is an error. Style names are any text; they are names, not fields, so §9's rules about keys don't apply
to them (the same holds for the speakers' names in `dialogue`).

## 7. Post: the film's look

`post` is a look laid over the whole finished picture, text included, after everything else:

```yaml
post: {paper: 0.1, vignette: 0.18, grain: 0.062, warm: 0.04}
```

| Key | Meaning (each 0 to 1; 0 or absent is off) |
|---|---|
| `paper` | Paper tooth: fine speckle and soft blotches that don't move. How dark the darkest specks get. |
| `vignette` | Darkens toward the corners, by this much at the corners. |
| `grain` | Moving grain, new each frame. `0.08` is light, `0.15` heavy. |
| `warm` | Warms the light end of the picture toward cream paper. |
| `reviewed` | `false`: not approved yet (§8). |

A cut's `post` overrides these keys for that cut only; `post: false` turns the look off there. On a cut with a
look, fades (`in`, `out`) go to the fade colour under the look, so a fade to white ends on the paper. The spec
fixes what each value asks for, not an algorithm. A renderer SHOULD render the same file to the same pixels
every time (the reference renderer seeds its paper and grain).

## 8. Review

`reviewed: false` on a shot, sound, text or `post` means a change that nobody has approved yet; a missing
`reviewed` means approved. A tool or agent that adds or changes something MUST mark it `reviewed: false`. A person
approves by removing the field or setting it to `true`; rejecting means undoing the change.

## 9. Extensions and unknown keys

- **Extensions.** A key that starts with `x-` belongs to a tool, not to this spec (`x-ekonte-template`). Readers
  MUST keep extension keys when they rewrite a file, and MAY ignore them otherwise.
- **Unknown keys.** A reader of version 1 that meets a key this spec doesn't define, without `x-`, MUST keep it
  when it rewrites the file and MUST NOT fail because of it: it may come from a later minor revision. A checker
  SHOULD report it, since it may be a typo.
- **Features that change the film.** An unknown key is safe to ignore only if ignoring it leaves the film the same.
  A later revision that adds something a renderer must draw or play (an exposure sheet, say) also gives it a name,
  and a file that uses it lists that name in `requires`. A renderer MUST refuse to render a file that requires a
  feature it doesn't support, rather than render a different film. Readers that don't render (checkers, editors)
  MAY go on. A file that uses a named feature without listing it is in error, since an older renderer would
  quietly render it as a different film; a checker MUST report it.

## 10. Versions

- The first line's number is the **major** version. It changes only when an existing field's meaning changes or a
  field is removed. This document is version 1.
- Within a major version, revisions only **add** optional fields. A field's meaning never changes, and a field is
  never reused for something else.
- A reader for a later major version MUST still read every earlier one, upgrading it step by step (1 to 2, then 2
  to 3) when it loads.
- `examples/` holds conformance files. Every reader of a version MUST accept them, and a renderer MUST render them
  to the same film: the same number of frames in every cut, every clip starting and ending at the same
  millisecond, the same drawings, words and sounds. Its pixels and samples SHOULD match the reference renderer's
  closely; they need not match exactly, since the post look (§7) is drawn by each renderer's own algorithm.

### 10.1 Revisions

- **1.1** (2026-12-17): `fps-ratio`, `colors` and `camera`, found missing when three free films (*Pepper & Carrot*
  episode 6, *Big Buck Bunny*, *Sita Sings the Blues*) were converted to Animdown.
- **1.0** (2026-12-16): the first.

## 11. Not in Animdown 1

- **Drawings inside a cut.** In version 1 a cut shows one drawing (`image`). When a cut is animated, its exposure
  sheet (which drawing shows on which frame) will be added, interchangeable with XDTS (CELSYS and Toei's exposure
  sheet format) so that CLIP STUDIO PAINT and OpenToonz can read it.
- **The drawings themselves.** Animdown never describes strokes or pixels. It refers to drawings; people make them.
- **Computation.** Animdown is data. Relations between times are references (`until: 50+2`), never expressions,
  variables or conditions. Code that computes a film (templates, "fit to 2:00") belongs in a generator one level
  up, whose output is an Animdown file.
