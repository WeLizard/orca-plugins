# Pictures for the plugin page

`description.md` shows these pictures on the plugin's page in Orca Cloud. Orca Cloud takes them from the released commit, so they live here.

## Screenshots

Every screenshot is the plugin's real screen, taken by `capture_media.py` in Microsoft Edge without a window. The printer is `creality_emulator.py`: a K2 Plus with two CFS units, in the middle of a print, under the name `k2plus.local`. Nothing comes from a real printer or a real network.

```
python media/capture_media.py --media
```

retakes `creality-print.png`, `mainsail.png`, `fluidd.png`, `cfs-slot-editor.png`, `send-with-cfs-slots.png`, `exclude-object.png`, `history.png`, `settings.png` and `narrow.png`. It replaces them only when no text on any screen is cut off or sticks out of its box. `--language <locale> --out <folder>` takes the same screens in another language for checking.

The camera and the timelapse player show `camera-example.jpg`, a drawing marked "Example picture" in its corner, because the emulator has no camera.

## Cover and icon

- `cover.jpg`, 1600 × 900: `source/cover.html` rendered at that size. The background `source/cover-background.jpg` is a generated illustration; the text, the FilamentHub mark and the CFS screenshot (`source/cover-cfs.png`, cut from the dark Creality Print screen) are laid over it in HTML.
- `icon.svg` and `icon.png` (512 × 512): the icon for the plugin's page, set by hand on Orca Cloud. A print head with a signal above it, drawn by hand in SVG; `icon.png` is `icon.svg` rendered at 512 × 512 with transparent corners.

Prompt of the cover background, 1536 × 864, with an earlier colored-pencil drawing of a printer attached as the style reference:

> Hand-drawn colored-pencil illustration, dense hatching, rich purple night sky with stars and small planets, glowing warm amber nozzle light. A modern enclosed cube-shaped 3D printer seen from the front at a slight angle, in the right half of the image. Next to it, a box holding four filament spools (purple, amber, white, teal) with thin tubes carrying the filaments up into the printer. Inside the printer a small purple space station is being printed, lit by the warm amber glow of the nozzle. Behind everything: a deep purple (#3B0764) to dark navy night sky with stars, a ringed planet and a small rocket. The left 45% of the image is calm, dark, mostly empty sky for a title. No text, no letters, no numbers, no logos, no brand marks, no paper border.
