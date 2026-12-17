Creality Connect puts the screen of your Creality printer inside OrcaSlicer: watch the print, the camera and the CFS, and send a sliced file to the right slots without leaving the slicer. For stock firmware on the K1, K1C, K1 Max, K2 Plus with a CFS, the Hi Combo and the Ender-3 V3 family. It talks to the printer over your local network and needs no cloud account.

![Creality Connect: your Creality printer's screen inside OrcaSlicer](media/cover.jpg)

> **OrcaSlicer asks for permission.** One prompt at install covers background work and reading OrcaSlicer's own `orcaslicer_model` temporary folder, where it puts the plate you send: answer Yes, or the plugin does not load. OrcaSlicer then asks once for each printer you connect to; the plugin waits for your answer and connects after a Yes. After a No it does not ask again until you press **Retry**.

> **Tested on a real K1C.** The K1, K1 Max, K2 Plus, Hi Combo and Ender-3 V3 use the same protocol but have not been tried on hardware yet. If you have one, please try it and tell us how it went in [GitHub issues](https://github.com/WeLizard/orca-plugins/issues): a short "everything works" helps as much as a bug report. Thank you!

## What you can do

![Creality Connect in OrcaSlicer: the current print, the camera and two CFS units](media/creality-print.png)

- **Follow the print.** Progress, layers, times, filament used, nozzle, bed and chamber temperatures with a chart. Pause, stop and heater changes ask first; light, fans and speed act at once, as on the printer's screen.
- **See the CFS.** Every slot with its colour, material, remaining percentage and the slot that feeds. Open a slot to edit colour, material, brand, name, temperatures and Pressure Advance, from the printer's catalog, an OrcaSlicer preset or by hand. Rescan a slot's RFID tag; the printer may move filament to read it.
- **Print through the CFS.** Upload a sliced file and choose a slot for each of its filaments. The same material in the nearest colour is offered first.
- **Exclude an object** that has failed while the rest keeps printing.
- **Files, history and timelapses.** Start or delete files on the printer, search past prints, watch timelapse videos in the plugin's player.
- **Camera.** Press Show to start the printer's WebRTC or MJPEG stream, or your own stream for the printer.

![Edit a CFS slot](media/cfs-slot-editor.png)

![Choose a slot for each filament before the print starts](media/send-with-cfs-slots.png)

![Exclude one object and keep printing the others](media/exclude-object.png)

![Past prints with search and filters](media/history.png)

The camera and timelapse frames in these pictures are an example image.

## Three looks

Pick the look you already know in the settings (the gear at the top right): **Creality Print**, **Mainsail** or **Fluidd**. Mainsail and Fluidd add pages for files, history, timelapses and a G-code console. Every look follows OrcaSlicer's light or dark mode.

![The Mainsail look, dark](media/mainsail.png)

![The Fluidd look, light](media/fluidd.png)

![Settings: look, printer and the Device tab address](media/settings.png)

## Getting started

1. Install the plugin and allow background work.
2. Your Creality printer profiles appear in the plugin's tab. Pick one, or type the printer's address.
3. To send straight from OrcaSlicer, enable **Preferences → Developer → Experimental Features → Use printer agents instead of print hosts** and select the **Creality Connect CFS** agent. **Send** uploads; **Print** uploads and starts one print after the printer confirms the file. OrcaSlicer's send dialog notes that the printer model is unknown: plugins cannot give OrcaSlicer its model id, so check that the printer profile matches the printer. Slot sync alone does not need this option; **▶ Set up CFS synchronization** assigns the agent to the active profile after you confirm; save the profile yourself.

The plugin opens as a tab or a window.

## Show it on OrcaSlicer's Device tab

The same screen can open on OrcaSlicer's own **Device** tab, in place of the printer's web page:

1. In the Creality Connect tab, pick the printer, open the gear and press **Get address**. Allow the local connection if OrcaSlicer asks.
2. Copy the `http://127.0.0.1:…` address that appears.
3. Open the printer's connection settings in OrcaSlicer (the edit button next to the printer) and paste the address into **Device UI / Web Interface**. Leave the printer's IP in **Hostname / IP / URL** as it is. Save.
4. Open the **Device** tab. Keep Creality Connect enabled while you use it.

Once the screen shows on the Device tab, you can switch off the plugin's own page with its **>** button in OrcaSlicer's plugin list, so it no longer appears as a separate tab.

## What the plugin does on your computer and network

- **Reads the name, connection type and address of your printer profiles** to list your Creality printers. It reads no keys and no passwords. From filament presets it reads only name, type, vendor and temperature ranges.
- **Connects to the printer you chose.** Status on port 9999; uploads, file pictures and timelapse playback on its web address (port 80 or the port in the address). The camera uses WebRTC on port 8000 or MJPEG on port 8080, only after you press Show. Advanced settings keep optional port and camera overrides per printer; Check connection tests them.
- **Your own camera address, if you set one.** In Advanced, the camera mode **Own address** shows an MJPEG stream you run yourself (for example go2rtc) from the http or https address you enter. The page loads it only after you press Show; the plugin itself does not connect to it. The address is kept with the printer's settings and refused if it contains a user name or password.
- **Sends commands only when you act:** upload, start, pause, stop, exclude, heaters, fans, light, speed, homing, moving, loading filament, deleting a file or a history entry (the G-code file stays), saving a slot, rescanning an RFID tag. Moving and loading wait until no print runs. The console accepts only G0, G1, G28, G90, G91, M82, M83, M84, M18, M104, M109, M140, M190, M106, M107, M220 and M221, refuses moves, homing, waiting heaters and motors during a print, and checks every line again.
- **Native Send and Print:** OrcaSlicer passes the exact job file from its `orcaslicer_model` temporary folder, which the plugin may read from the install prompt on. For 3MF only the selected plate's G-code is read and sent. Cancelling after the start cannot stop the printer.
- **Estimates filament weight:** if the printer's file list has no sliced length and weight, it reads the first or last 64 KiB of the active G-code from the printer and keeps only the totals in memory.
- **Camera:** the browser sends its WebRTC offer to the saved printer through the plugin's local signaling bridge; video goes directly between browser and printer, with no STUN server and at most one compatibility retry. **Printer player** opens the printer's own camera page in a sandboxed frame after you confirm; that page may contact Google STUN. Players stop after 60 seconds hidden.
- **Background work only where needed:** one status thread while the screen is open, one thread for a requested video download.
- **Keeps its data in its own folder** inside OrcaSlicer's data: settings, the tab icon and downloaded timelapses.
- **Device page over local HTTP, on request:** a server bound only to `127.0.0.1` serves the page for OrcaSlicer's Device tab and keeps its port after a restart. OrcaSlicer may ask to allow listening locally; refusing affects only this page. Printer traffic from that page goes directly to the printer; nothing is reachable from outside your computer.
- **Starts no other program and uses no cloud service.**

## Limits

- The K1C tests ran on earlier builds of this version, and the problems found there were fixed; status and CFS reading are also checked against captures from that K1C. Commands follow public protocol descriptions and OrcaSlicer's own Creality code.
- The K1 Max, K2 Plus, Hi Combo and Ender-3 V3 have not been tried on a physical printer; the K2 Plus, Hi Combo and Ender-3 V3 were tested against an emulator. The Hi Combo's follows a public report of a real Hi on firmware 1.1.0.60. CFS 2 has not been tested.
- A print through the CFS starts while uploading, for files that name their filaments, as OrcaSlicer's do. A print started from the file list takes filament from the spool holder.
- Slots can be edited only when the printer allows writing and no print runs.
- Some recent firmware, first reported on a K2 Pro in November 2026, encrypts the camera video. Creality keeps that camera for Creality Print and Creality Cloud and does not open it to other apps, so the plugin says so instead of showing it. If you run your own stream for the printer, set its address under **Own address**.
- The interface is translated into all 23 languages of OrcaSlicer. The translations are machine-made and not yet reviewed by native speakers.

Source, issues and translations: https://github.com/WeLizard/orca-plugins/tree/main/plugins/creality-connect

Creality Connect is not affiliated with, endorsed by or sponsored by Creality, Mainsail or Fluidd. Printer names are used only to describe compatibility. The Creality Print, Mainsail and Fluidd looks follow the layouts of those interfaces and contain no code from them; the names and logos belong to their owners.
