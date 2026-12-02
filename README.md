# Pixelbian retro wallpapers

Original wallpapers in the general look of mid-2000s phone themes. The
Pixelbian owner asked for them "in the style of Symbian S60". Their elements
are glossy gradients, light ribbons, bokeh, glass shapes, aurora waves and fine
grain. The look is all they borrow. They are not copies or tracings of any
particular wallpaper, theme, logo or trademark, and no outside artwork was used
as a reference. `generate.py` draws every image from scratch (numpy + Pillow)
with fixed seeds. This repository is the source of truth for the generator.
The Pixelbian repository (`phone/ui/wallpapers/s60-style`) only points here.

## Layout

    generate.py                      the generator
    install.sh, pixelbian-retro.xml  example install for GNOME/Phosh (Pixel 6 set)
    <resolution>/<design>-<palette>[-dark].png
    contact-sheets/<resolution>-overview.png   all designs in their own colours
    contact-sheets/<resolution>/<design>.png   one design in every palette
    index.json                       catalogue: designs, palettes, every file with size and SHA-256
    thumbs/pixel6/<design>-<palette>[-dark].jpg  small previews for apps

`-dark` is the OLED variant: mostly black. `aurora-lake` is a night scene and
exists only in its dark form, so its files have no suffix.

## Designs

| Design | Description | Native palette |
|---|---|---|
| `tidewater` | Glossy light ribbons sweeping up from the lower left, with bokeh and glints. | blue |
| `citrus-arc` | A warm glow with wide curved swooshes of light, glass orbs and sparks. | orange |
| `aurora-lake` | Aurora curtains over a starry night sky, reflected in a still lake (dark only). | green |
| `grape-glass` | Overlapping translucent glass squares with gloss caps and soft shadows. | purple |
| `lime-bubbles` | Glass bubbles rising through soft light, smaller as they climb. | green |
| `spectrum` | A twisting bundle of thin glowing strands, like a ribbon turning in space. | rainbow |
| `still-water` | Ripples spreading from a glass drop (on the Pixel 6, on the fingerprint sensor). | blue |
| `horizon` | The glowing limb of a planet at dawn, the sun behind it, lens flare and sky swooshes. | purple |
| `chrome-dunes` | Layered metallic waves with bright polished edges under a night sky. | blue |
| `bloom` | An abstract flower of translucent glowing petals with drifting light specks. | pink |

The native palette is the design's original look. Some designs keep secondary
hues there: the aurora's violet tops, the sunrise in `horizon`, the mixed
petals in `bloom`, the rainbow in `spectrum`.

## Palettes

`orange`, `blue`, `green`, `red`, `purple`, `pink`, `teal`, `gold` for every
design, plus `graphite` (silver/grey) where it suits. Graphite is left out for
`aurora-lake` and `bloom`. `spectrum` also has `rainbow`, its original.

A palette is a target hue in OKLCH plus a chroma factor and a small lightness
lift (`PALETTES` in `generate.py`). The design's colours are turned so that
its key colour lands on the target hue. Perceived lightness is kept, so dark
variants stay dark and no colour gets brighter than the original design. Each
design has a hue spread. 1 keeps the secondary hues of a multi-coloured
design. Lower values pull them towards the target, so that for example the
aurora takes the palette's colour. Where a turned colour falls outside sRGB,
it gives up a little lightness before it gives up chroma, so saturated lights
stay saturated. Some parts keep their own colours in every palette: the night
sky, stars, ridge and lake of `aurora-lake` stay as they are, and only the
aurora takes the palette's colour. To add a colour, add a line to `PALETTES`
and the name to `COLOURS`.

## Resolutions

| Name | Size | Safe areas kept calm |
|---|---|---|
| `pixel6` | 1080x2400 | status bar, punch-hole camera, lock-screen clock |
| `iphone17` | 1206x2622 | status bar, Dynamic Island, lock-screen clock |
| `fhd-portrait` | 1080x1920 | status bar, clock area |
| `mac-m1` | 2560x1600 | menu bar, top area (MacBook Air/Pro 13" M1) |
| `fhd-landscape` | 1920x1080 | top bar, top area |

Each design has a portrait and a landscape layout, written in reference units
(1080x2400 portrait, 1920x1080 landscape). Positions are mapped to the screen
and sizes scale with its short side, so the images are composed for each screen
rather than cropped. Every image darkens the top bar band and the camera
cut-out. It also softens and dims the area where a lock-screen clock sits, so
white text stays readable. There are no large white areas. To add a screen,
add an entry to `FRAMES`.

## Regenerate

Needs `python3-numpy` and `python3-pil`. If `pngquant` and `optipng` are
present, they shrink the PNGs: 256-colour palettes with dithering, which the
grain hides.

    ./generate.py --list                                   # what exists
    ./generate.py --out . --jobs 4 --sheets --index        # everything
    ./generate.py --out . --res pixel6 --only bloom --palette pink teal
    ./generate.py --out . --palette native                 # original colours only
    ./generate.py --out . --sheets-only                    # just the contact sheets
    ./generate.py --out . --index-only                     # just index.json and thumbs/

`--skip-existing` resumes a run that was interrupted. The full set has 850
images, 170 per resolution: 9 designs x 9 or 10 palettes x vivid and dark,
plus 8 aurora colours. It is about 1 GB and takes about 25 minutes at
`--jobs 4`. Each design has its own seed, so the same
tool versions always give the same pixels. The colour versions of a design
share its composition.

On a Mac, run it in a Debian container:

    podman build -t wallpaper-tools - <<'EOF'
    FROM docker.io/library/debian:trixie
    RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-numpy python3-pil optipng pngquant
    EOF
    podman run --rm -e OPENBLAS_NUM_THREADS=1 -v "$PWD":/w -w /w wallpaper-tools \
        python3 generate.py --out /w --jobs 4 --sheets --index

## Catalogue (`index.json`)

Apps download single wallpapers on demand instead of cloning this
repository. `--index` (or `--index-only`) describes every PNG present in the
output directory in `index.json` and writes a JPEG thumbnail of each Pixel 6
image to `thumbs/pixel6/` (400 px tall, about 4 to 11 KB, 1.5 MB for all
170). Only the Pixel 6 set has thumbnails: the Pixelbian app that reads the
catalogue offers the phone's own size. Images and thumbnails are deterministic,
so a rerun changes nothing unless the images changed.

```
{
 "schema": 1,                       bumped on any change older readers would get wrong
 "thumb_height": 400,
 "resolutions": {"pixel6": {"width": 1080, "height": 2400, "description": "..."}, ...},
 "palettes": {"blue": {"chip": ["#4699fe"]}, "rainbow": {"chip": ["#fd7468", ...]}, ...},
 "designs": [{"id": "tidewater", "name": "Tidewater", "description": "...",
              "native": "blue", "palettes": ["orange", ...], "variants": ["vivid", "dark"]}, ...],
 "files": [
  {"resolution": "pixel6", "design": "tidewater", "palette": "blue", "variant": "vivid",
   "path": "pixel6/tidewater-blue.png", "size": 974970, "sha256": "...",
   "thumb": {"path": "thumbs/pixel6/tidewater-blue.jpg", "size": 6315, "sha256": "..."}},
  ...
 ]
}
```

`chip` holds swatch colours for a palette picker: one colour, or several for
a mixed palette (`rainbow`). Paths are relative to the repository root, so a
reader fetches `https://raw.githubusercontent.com/<owner>/pixelbian-wallpapers/<commit>/<path>`
from a pinned commit and checks each file against its `size` and `sha256`.
A design whose only variant is `dark` (`aurora-lake`) has no `-dark` suffix.
`files` has one entry per line, so diffs stay readable.

## Installing on Pixelbian (example)

`install.sh [ROOT]` copies the Pixel 6 images in the native palettes to
`/usr/share/backgrounds/pixelbian/retro/`. It also installs
`pixelbian-retro.xml` into `/usr/share/gnome-background-properties/`, so GNOME
Settings lists them, each with its dark version. Phosh reads
`org.gnome.desktop.background` and, on the lock screen,
`org.gnome.desktop.screensaver`. The Pixelbian image build does not install
these wallpapers, and its default wallpaper is "Oriole". Its app "Fundos"
downloads single wallpapers through `index.json` when the user asks.

## Licence

MIT, like Pixelbian (see `LICENSE`). This covers the script and the images.
