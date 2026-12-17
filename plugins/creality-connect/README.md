# Creality Connect

An OrcaSlicer plugin that shows the screen of a Creality printer on stock firmware: K1, K1C, K1 Max, K2 Plus with a CFS, the Hi Combo, and the Ender-3 V3 family.

The plugin connects to the printer's stock LAN service on port 9999. Other models can use the same screen when they speak the same protocol. The controls shown depend on the printer's reported capabilities.

- Print state, progress, layers, times and filament used. It shows metres reported by the printer and an estimated weight when the active file has both sliced length and weight.
- **Exclude object** next to Pause. Select a named object or its outline, when the printer provides one, and confirm. Availability depends on the firmware and the current G-code.
- Nozzle, bed and chamber temperatures. In Fluidd and Mainsail each temperature trace has its own scale with 10 °C of headroom above and below its visible range.
- Head position, homing and moving the head; fans and their speed; the light; print speed modes.
- CFS slots with their colours, the remaining percentage reported by the printer and which slot feeds. Open a card to see its parameters and, when the printer allows writing, edit its colour, material, brand, name, nozzle temperatures and Pressure Advance.
- Files on the printer with their pictures: upload, start and delete.
- Printing through the CFS, with a slot chosen for each filament of the file.
- Past prints and timelapse videos. Videos open in the plugin's player and can be expanded to full screen. Cards show the print's G-code thumbnail when the printer still has it. On the Creality Connect tab, **Download** saves the video in the plugin's `timelapses` folder and shows its path.
- A G-code console in the Mainsail and Fluidd looks, limited to a list of commands and ranges.
- The printer's camera. Press **Show** to start the local WebRTC or MJPEG stream; camera signaling passes through the Python bridge while browser-to-printer media/UDP stays direct. It reports the first decoded frame and makes at most one compatibility retry after a readable response. A separate **Printer player** action opens the printer's built-in WebRTC page after confirmation; that vendor page may contact Google STUN. Both players release their page/RTC resources after 60 seconds hidden or on pagehide; resume is manual. The local player has pause, reconnect and full-screen controls; its sound button appears when the stream has audio.
- Three looks, each with its own layout: Creality Print (camera and current print beside print settings and tabs), Mainsail (side menu of pages, two-column dashboard) and Fluidd (icon rail, three columns of cards that fold away).

All three looks follow OrcaSlicer's light or dark mode when the host supplies it. Mainsail uses red accents in light mode and blue in dark mode. The saved Device page uses the browser's colour preference when the host palette is unavailable.

Upload, start, pause, stop, excluding an object, the two heater targets, loading or unloading filament and deleting a file each ask for confirmation. The light, fans, speed, homing and moving the head act at once, as on the printer's own screen. Moving the head and feeding wait until no print runs.

The current changes were tested on an emulated printer and against captures from a real K1C. Verification of these changes on the K1C is still pending. See [Limits](#limits).

## Install

1. Build the package (see [Development](#development)) or take a released wheel.
2. In OrcaSlicer open **Plugins**, choose **Install local plugin** and pick `creality_connect-<version>-py3-none-any.whl`.
3. Tick **Activate**. OrcaSlicer asks to let the plugin work in the background and read its own `orcaslicer_model` temporary folder, where it puts the plate you send; allow it.

A **Creality Connect** tab appears next to OrcaSlicer's own tabs. To open it as a window, expand the plugin in **Plugins**, disable its **Pages** capability and press **▶ Open Creality Connect**. In **Config**, choose the look, create the local Device page address and copy it after connecting a printer. OrcaSlicer builds without plugin tabs expose the window action directly.

## Connect a printer

Choose a printer by name from the **Creality Print** profiles in OrcaSlicer. For a printer outside the list, open **Enter address manually**. If the list is empty, the address field is shown directly. The first time, OrcaSlicer asks to let the plugin reach that address. The plugin asks before it connects and waits for the answer: after a Yes it connects, after a No it shows that access was refused and asks again only when you press **Retry**.

The plugin remembers the printer and the look. It connects when you open the tab and closes the connection about a minute after you leave it.

The gear in the top bar opens the settings: the look, the printer, the local Device page address and **Advanced**. Advanced stores the camera mode and custom printer ports for the selected printer. The camera mode **Own address** shows an MJPEG stream the owner runs for the printer (for example go2rtc) instead of the printer's camera; the address must be http or https, without a user name, password or fragment. **Check connection** reports the individual services, and the camera's connection icon shows when the browser received the answer, connected and saw video.

The refresh button in **Filament** reads the latest spool list from the connected printer. It does not rescan RFID tags or move filament. Each CFS slot has its own RFID rescan button; scanning asks for confirmation and may feed filament. The spool editor groups material choices from the printer's catalog, the current spool and visible compatible OrcaSlicer presets; it also supports manual entry. To use these slots for a print, choose **Upload G-code** and then **Print through the CFS**.

History shows each print's file size and elapsed time when reported by the printer. Search by name, filter by result, and sort by date, duration or size. The trash button removes the selected history record after confirmation and leaves its G-code file on the printer. The screen waits for the printer's refreshed history before confirming deletion.

## Send the current plate from OrcaSlicer

To route print jobs through the **Creality Connect CFS** printer agent, open **Preferences → Developer → Experimental Features** and enable **Use printer agents instead of print hosts**, then select **Creality Connect CFS** in the printer preset. The plugin does not change this global setting. It is not needed just to synchronize CFS slots. **Send** uploads the current sliced plate and never starts it. The job file lies in OrcaSlicer's `orcaslicer_model` temporary folder, which the plugin declares at install, so Send does not stop for a prompt. A file from anywhere else may prompt for `fs_read`; allow it, then retry Send. Choosing **Print** in OrcaSlicer is your authorization to print: after upload is confirmed in a fresh printer file list, the plugin sends one start command without another confirmation window. For CFS printing, map each filament to a loaded slot; if the spools change before start, map them again. The agent reads only the one job file OrcaSlicer passes, outside the plugin folder. For a 3MF project it reads the selected plate's G-code locally and sends only that G-code. Granting file access does not send the job; retry the operation in OrcaSlicer. The manual **Upload G-code** form in the Creality Connect screen remains available. OrcaSlicer shows its own transfer progress and errors. The send dialog also notes that the printer model is unknown and asks you to verify the printer preset. OrcaSlicer compares the profile's vendor model id with the model the agent reports, and a plugin cannot read that id, so the agent reports none; a wrong guess would make OrcaSlicer call the printer incompatible and switch Send off.

The native Send/Print path is implemented and emulator-tested. The actual Orca permission prompt and checks on a physical printer remain pending.

## Synchronize CFS slots in OrcaSlicer

Select the Creality printer preset in **Prepare**. In **Plugins**, enable the **Creality Connect CFS** printer agent, then run **▶ Set up CFS synchronization** and confirm the preset shown. This sets **Printer Agent** on the current preset. Save the edited preset when prompted by your workflow. On OrcaSlicer builds without the preset setup API, choose the agent directly in the printer preset's advanced settings. The physical printer keeps its **CrealityPrint** host type and network address.

If OrcaSlicer still associates that address with the previous agent, use **Add LAN printer by IP** for the same printer to update the association. Once OrcaSlicer connects through Creality Connect CFS, use **Synchronize filament list from AMS** in **Prepare** to read the colours and material types into the project.

## Show the screen on OrcaSlicer's Device tab

The plugin serves its Device page over local HTTP on `127.0.0.1` while Creality Connect is active. The server starts when you request a Device page address and reuses its saved port after plugin restart. This is not a site proxy: the browser sends printer status, commands, files, uploads and MJPEG directly to the selected printer. Only camera signaling passes through the Python bridge to its saved printer target; WebRTC UDP stays between the browser and printer. The local URL contains no secret.

1. In the Creality Connect tab, select a printer, open the gear and choose **Get address**. Allow OrcaSlicer's local-listener prompt if it appears. If permission is denied, reopen Config and retry; native Send is unaffected.
2. After the address appears, copy the new `127.0.0.1` URL once into **Web Interface / Device UI** in the physical printer profile. Leave the printer's LAN IP unchanged in **Hostname / IP / URL**. Save the profile.
3. If the saved local port is busy, retry that address or choose **Get new address**. Confirming a new port changes all Device URLs; update the Web Interface field in every printer profile that uses one.
4. Keep Creality Connect active while using this Device page. Camera mode and custom ports are read-only here; edit them in **Creality Connect → Settings → Advanced**. The plugin's Creality Connect tab or window remains separate; Device(Web)/Printer(Web) and OrcaSlicer's native Device monitor do not replace it.

Older `file://` Device links are legacy. Reopen the Device page after upgrading to use the local HTTP address.

## What the plugin does on your computer and network

`description.md` lists it in full. The plugin reads the connection type and address of your printer profiles. Its local Device HTTP server binds only to `127.0.0.1`; printer status, files, commands and uploads still go directly from the browser to the chosen printer. The Python bridge carries only camera signaling. The separate CFS setup action can change the current preset's **Printer Agent** field after confirmation. A video download saves a file in the plugin folder.

## Printer messages

The status banner explains reported keys in English, Russian and Simplified Chinese and keeps the original numbers for troubleshooting. For example, key `2851` (`FR2851`) points to a filament retraction problem at the buffer. Unrecognized keys show the numbers from the printer. Some bare numbers have more than one meaning across firmware versions. The banner then asks you to check the printer's own message.

The offline catalog covers [Creality OS](https://wiki.creality.com/en/printers-general-documents), [K1](https://store.creality.com/blogs/all/creality-k1-fault-codes-list), [K2 Plus](https://store.creality.com/au/blogs/all/creality-k2-plus-error-code-guide), [CFS 2](https://wiki.creality.com/en/cfs-2) and [Ender-3 V3](https://wiki.creality.com/en/ender-series) documentation. The catalog and translations live in `creality_connect_locales/`.

## Limits

- Earlier wheels were tried on a friend's K1C and exposed bugs. **The current changes have not yet been confirmed on that printer.** Status and CFS slot reads are also checked against two captures from a real K1C 2025 with a CFS, idle and printing. The file list, upload and start follow OrcaSlicer's Creality code; other device commands follow protocol descriptions or requests sent by Creality Print. History and timelapse answers have not been captured from real firmware.
- A print through the CFS is started while uploading a file: the screen reads the file's filaments from its settings comments (`; filament_colour`, `; filament_type`) and you choose the slot for each. A file without them, and any print started from the file list, takes filament from the spool holder.
- Editing a CFS slot is available for writable slots while the printer is idle and requires a response from the printer confirming the new values. The remaining percentage comes from the printer. Object exclusion requires the active job's object list.
- The console sends one command a line from a fixed list: G0, G1, G28, G90, G91, M82, M83, M84, M18, M104, M109, M140, M190, M106, M107, M220, M221, each with its letters and ranges. Moving, homing, waiting heaters and the motors are refused while a print runs or is paused; heater targets stop at the limit the printer reports. The page checks a line first (`protocol.js`), the plugin checks it again (`checked_console` in the driver); both are tested against `fixtures/console_commands.json`. The printer's answers are not shown.
- The upload goes from the page straight to the printer, the way a browser posts a form. It shows no progress, and it counts as done only when the printer lists the file.
- The Device tab page has not been tried against real firmware, which may refuse a connection that comes from a page.
- A printer whose status lists `videoInfo.videoEncryption` (first reported on a K2 Pro on firmware 1.1.8.3) answers the local camera request but sends no video: Creality keeps that camera for Creality Print and Creality Cloud. The screen explains this instead of starting a player and offers **Own address**. The emulator's `k2_pro` profile reproduces the flag.
- The saved Device page asks its browser to download a timelapse. The printer's HTTP response determines whether the browser saves or opens the file. Use the Creality Connect tab to save it directly into the plugin's folder.
- The **Creality Connect CFS** agent (`creality-connect-cfs`) supports slot synchronization. For standard print-host uploads, keep **Use printer agents instead of print hosts** off; enable it only when you want OrcaSlicer to route Send/Print through the native agent, as described above.

## Development

Requires Python 3.12 or newer. Node.js is needed for one test and is skipped without it.

```
python -m pytest            # the plugin against an emulated printer and a strict host fake
node --test test_protocol.js test_exclusion_protocol.js test_history.js test_camera_ui.js test_job_upload_protocol.js test_filament_catalog.js
python validate_locales.py  # translations are complete
python build_package.py     # dist/release-<version>/wheels/creality_connect-<version>-py3-none-any.whl
python dev_preview.py --printing   # the screen in a browser, with an emulated printer
```

| File | What it is |
| --- | --- |
| `creality_connect_plugin.py` | The plugin: the tab, settings, one worker thread per connected printer |
| `creality_connect_driver.py` | The printer's channel (WebSocket on port 9999) and the check every request passes |
| `creality_connect_ui/protocol.js` | What the printer's messages mean; the only place that reads their fields |
| `creality_connect_ui/app.js`, `panels.js`, `start.js`, `app.css`, `page.html` | The screen: state, connection, the parts every look shares |
| `creality_connect_ui/look_*.js`, `look_*.css` | The layout of each look: Creality Print, Mainsail, Fluidd |
| `creality_connect_locales/` | Translations |
| `creality_emulator.py` | A stand-in printer for tests and previews |
| `fake_orca_host.py` | A stand-in for OrcaSlicer's `orca` module that fails on anything OrcaSlicer does not have |
| `build_package.py` | Merges all of the above into the one module OrcaSlicer installs; also checks a release before it is published |

The wire facts and their sources are listed at the top of `creality_connect_driver.py` and `protocol.js`. How a version is released is in `PUBLISHING.md`.

## Licence

MIT. The plugin is not affiliated with Creality, Mainsail or Fluidd; their names are used to describe what it works with and what its looks resemble. It contains no code from those projects. The mark in the bar of each look is drawn for this plugin after that project's logo; the names and logos belong to their owners.
