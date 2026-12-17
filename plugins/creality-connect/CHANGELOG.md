# Creality Connect - changelog

Newest first. The top section is the text of the release: it goes into the GitHub release and from there into Orca Cloud.

## 0.0.2
Fixes.

- Native Send and Print through the **Creality Connect CFS** agent: OrcaSlicer no longer calls the printer incompatible and keeps the Send button on. The agent used to report the model name where OrcaSlicer expects its model id. It now reports the model as unknown, so the send dialog asks you to check that the printer profile matches the printer. Printers added with 0.0.1 are fixed on the next connection.
- On Android builds of OrcaSlicer, **Upload G-code** explains that the app cannot open a file chooser on plugin pages instead of doing nothing.
- Creality Hi Combo is checked against an emulator profile.
- Printers whose firmware encrypts the camera video, first reported on a K2 Pro, no longer show "no video frames arrived". Creality keeps that camera for Creality Print and Creality Cloud and does not open it to other apps; the camera card now says so and does not try to connect.
- New camera mode **Own address** in Advanced: shows an MJPEG stream you run for the printer yourself, for example with go2rtc, on any printer.

## 0.0.1
First version.

- The screen of a Creality printer on stock firmware inside OrcaSlicer: K1, K1C, K1 Max, K2 Plus with a CFS and the Ender-3 V3 family. It opens as a tab, a window, or a page for OrcaSlicer's Device tab served only on `127.0.0.1`.
- Print state, progress, layers, times, filament used and an estimated weight; nozzle, bed and chamber temperatures with a chart; head, fans, light and speed modes. Pausing, stopping, heaters, uploads and deletions ask first.
- CFS: colours, remaining percentage and the feeding slot. Edit a writable slot (colour, material, brand, name, temperatures, Pressure Advance) from the printer's catalog, an OrcaSlicer preset or by hand, and rescan its RFID tag.
- Print through the CFS: choose a slot for each filament of the uploaded file.
- Native Send and Print through the **Creality Connect CFS** printer agent, and a confirmed action that assigns this agent to the active printer profile.
- Exclude an object during a print. Files with their pictures, print history with search, timelapses in the plugin's player, and the printer's camera over WebRTC or MJPEG.
- Three looks that follow OrcaSlicer's light or dark mode: Creality Print, Mainsail and Fluidd, with a limited G-code console in the last two.
- Known Creality error codes are explained in plain words; the original number stays visible.
- OrcaSlicer's permission prompts: one at install for background work and OrcaSlicer's own `orcaslicer_model` folder, then one per printer. The plugin waits for the answer and connects after a Yes; after a No it asks again only on **Retry**.
- All 23 interface languages of OrcaSlicer. Translations other than English are machine-made and not yet reviewed by native speakers.
- Earlier builds of this version ran on a real K1C, and the problems found there were fixed. The other models were tested against an emulator; reports from their owners are welcome.
