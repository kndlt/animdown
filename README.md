# Animdown

**A film, written down.** Animdown is a way to write an animated film as text: its cuts in order, how long each
lasts, which drawing it shows, what happens, and which sounds and words play over it. A renderer turns the file
into the film, the way a Markdown renderer turns `.md` into HTML or PDF. The drawings are not in the file; people make them, and the file refers to them.

Markdown is a text file with conventions. Animdown is a YAML file with conventions, saved as `.ad`:

```yaml
animdown: 1
title: Blushed
fps: 24
shots:
  - shot: 2
    time: 2.5s
    image: panels_drawn/2.png
    action: Ena taps her card at the door
    sounds:
      - {at: 0.3, file: sfx/beep_card_single, level: -14}
      - {at: -0.94, file: sfx/steps_heels_concrete, level: -16, from: 6.18, for: 1.15, out: 0.1}
```

- [`SPEC.md`](SPEC.md): Animdown 1 (revision 1.1), the specification.
- [`schema/animdown-1.schema.json`](schema/animdown-1.schema.json): its JSON Schema.
- [`examples/blushed/blushed.ad`](examples/blushed/blushed.ad): *Blushed*, a 2:50 animatic, the first
  conformance file, with its drawings and sounds (all but seven sounds whose licences don't allow it).
- [`examples/revision-1.1/`](examples/revision-1.1/revision-1.1.ad): a few seconds that use each of revision 1.1's
  features: a 23.976 frame rate, background and fade colours, and a camera that holds and pans.
- [`tools/check.py`](tools/check.py): checks a file against the spec.
- [`tools/render.py`](tools/render.py): the reference renderer, `.ad` to `.mp4` (or `.wav` for the sound alone).
  Needs ffmpeg.
- [`tools/from_video.py`](tools/from_video.py): writes any finished film down as Animdown, one cut per detected
  scene change, its middle frame as the drawing and the soundtrack under all of it. It found what 1.0 was missing:
  *Pepper & Carrot*, *Big Buck Bunny* and *Sita Sings the Blues* converted and rendered back frame for frame.

```sh
uv run --with pyyaml --with jsonschema python tools/check.py examples/blushed/blushed.ad
uv run --with pyyaml --with pillow --with numpy python tools/render.py examples/blushed/blushed.ad blushed.mp4
```

The *Blushed* example renders without the seven sounds it can't include; with them, it renders the film as it
was presented, with the same sound to the sample.

## Why

An animated film is made of decisions: which drawing, for how long, which sound lands where. They usually live
inside an editing program's project file, where no other tool, person or agent can read them, and where they
disappear when the program does. Animdown keeps them in a plain file that any program can read, any person can
review line by line, and that will still open in twenty years.

Animdown came out of making *Blushed* in Fall 2026, where the whole film lived in one YAML file that a person
and an agent both edited, and a compiler turned into the animatic. `tools/render.py` is that compiler.

## License

The specification and schema are licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); the
tools under the [Apache License 2.0](LICENSE).

Animdown is made by Jin ([@kndlt](https://github.com/kndlt)).
