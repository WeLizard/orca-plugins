"""The pictures of the plugin page, taken from the plugin's own screen.

A development tool, not part of the package. The screen is the real plugin code
in Microsoft Edge without a window; the printer is ``creality_emulator.py`` (a
K2 Plus with two CFS units), reached under the name ``k2plus.local`` so no real
address appears. The camera and timelapses show ``camera-example.jpg``, which is
marked as an example picture.

    python media/capture_media.py --out <folder> [--language de] [--only name,name]
    python media/capture_media.py --media      # replace the pictures in media/

Every shot is checked for text that is cut off or sticks out of its box; any
such text, or a script error on the page, makes the run fail.
Needs Playwright for Python and Microsoft Edge.
"""
import argparse
import base64
import asyncio
import os
import shutil
import tempfile
import json
import socket
import sys
from pathlib import Path

MEDIA = Path(__file__).resolve().parent
ROOT = MEDIA.parent
sys.path.insert(0, str(ROOT))

from creality_emulator import EmulatedPrinter  # noqa: E402
from fake_orca_host import FakeHost  # noqa: E402
from test_creality_connect import load_module  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

LOCALES = {"en": "en-US", "zh_CN": "zh-CN", "zh_TW": "zh-TW", "pt_BR": "pt-BR"}
EDGE = os.environ.get("CC_EDGE", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
# Shots that go on the plugin page, and their names in media/.
MEDIA_SHOTS = {
    "creality-print-light": "creality-print.png", "mainsail-dark": "mainsail.png", "fluidd-light": "fluidd.png",
    "cfs-slot-editor": "cfs-slot-editor.png", "send-with-cfs-slots": "send-with-cfs-slots.png",
    "exclude-object": "exclude-object.png", "history": "history.png", "settings": "settings.png", "narrow-dark": "narrow.png",
}
NAME = "k2plus.local"
PORTS = {}  # printer port -> local emulator port

_real_getaddrinfo = socket.getaddrinfo


def _getaddrinfo(host, port, *args, **kwargs):
    if host == NAME:
        port = PORTS.get(int(port), port) if port is not None else port
        host = "127.0.0.1"
    return _real_getaddrinfo(host, port, *args, **kwargs)


socket.getaddrinfo = _getaddrinfo


async def main(args):
    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="cc-media-"))
    out.mkdir(parents=True, exist_ok=True)
    only = set(filter(None, (args.only or "").split(","))) or (set(MEDIA_SHOTS) if args.media else set())
    frame = (MEDIA / "camera-example.jpg").read_bytes()
    lang = args.language
    loop = asyncio.get_running_loop()
    storage = Path(tempfile.mkdtemp(prefix="cc-media-storage-"))
    with EmulatedPrinter("k2_plus", ws_port=9999, tick=30) as emu:
        emu.status["webrtcSupport"] = 0
        # The plugin's own code connects to k2plus.local:80 and :9999; both lead to the emulator.
        PORTS.update({80: emu.http_port, 9999: emu.ws_port})
        host = FakeHost(language=lang, storage=storage, presets=(
            ("Creality K2 Plus", {"host_type": "crealityprint", "print_host": NAME}),
        ), filament_presets=(
            ("Generic PLA", {"filament_type": "PLA", "filament_vendor": "Generic"}, True, True),
            ("Creality Hyper PLA", {"filament_type": "PLA", "filament_vendor": "Creality"}, True, True),
            ("Generic PETG", {"filament_type": "PETG", "filament_vendor": "Generic"}, True, True),
        ))
        module = load_module(host)
        module.CC_WS_PORT = 9999
        screen = host.load_plugin()
        screen.on_load()
        html = screen.get_ui()
        locale = LOCALES.get(lang, lang.replace("_", "-"))
        async with async_playwright() as pw:
            # --lang sets how number fields show decimals; the page locale alone does not.
            browser = await pw.chromium.launch(executable_path=EDGE, headless=True, args=[
                "--mute-audio", "--lang=%s" % locale, "--host-resolver-rules=MAP %s 127.0.0.1" % NAME])
            page = await browser.new_page(viewport={"width": 1280, "height": 860}, device_scale_factor=args.scale, locale=locale)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.route("http://cc-showcase.test/**", lambda r: r.fulfill(status=200, content_type="text/html", body=html))

            async def to_emulator(route):
                url = route.request.url.replace("http://%s/" % NAME, "http://127.0.0.1:%d/" % emu.http_port, 1)
                try:
                    response = await route.fetch(url=url)
                    await route.fulfill(response=response)
                except Exception:
                    await route.abort()
            await page.route("http://%s/**" % NAME, to_emulator)
            await page.expose_function("nativeMessage", screen.on_message)
            await page.add_init_script("window.orca={onMessage:cb=>window.deliverPrinter=cb,postMessage:m=>window.nativeMessage(m)}")

            def post(msg):
                if not page.is_closed():
                    asyncio.run_coroutine_threadsafe(page.evaluate("m=>window.deliverPrinter(m)", msg), loop)
            screen.post_message = post
            report = []

            async def shot(name, locator=None, full=False):
                if only and name not in only:
                    return
                await page.wait_for_timeout(350)
                overflow = await page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
                path = out / (name + ".png")
                if locator is not None:
                    await locator.screenshot(path=str(path))
                elif full:
                    size = page.viewport_size
                    height = await page.evaluate("document.documentElement.scrollHeight")
                    await page.set_viewport_size({"width": size["width"], "height": max(size["height"], height)})
                    await page.wait_for_timeout(300)
                    await page.screenshot(path=str(path))
                    await page.set_viewport_size(size)
                else:
                    await page.screenshot(path=str(path))
                clipped = await page.evaluate("""() => {
                  const out = [];
                  for (const e of document.querySelectorAll('body *')) {
                    if (!e.offsetParent || !e.parentElement) continue;
                    if (!e.textContent.trim()) continue;
                    const st = getComputedStyle(e);
                    const scrolls = st.overflowX === 'auto' || st.overflowX === 'scroll';
                    if (!scrolls && e.scrollWidth > e.clientWidth + 1 && st.overflow !== 'visible' && st.display !== 'inline') { out.push('cut ' + e.className + ': ' + e.textContent.trim().slice(0, 40)); continue; }
                    let box = e.parentElement;
                    while (box && /^(inline|contents)/.test(getComputedStyle(box).display)) box = box.parentElement;
                    if (!box) continue;
                    const pb = getComputedStyle(box);
                    if (pb.overflowX === 'auto' || pb.overflowX === 'scroll') continue;
                    if (st.position === 'absolute' || st.position === 'fixed') continue;
                    const r = e.getBoundingClientRect(), b = box.getBoundingClientRect();
                    if (r.width && r.right > b.right + 2) out.push('out ' + e.className + ': ' + e.textContent.trim().slice(0, 40));
                  }
                  return out;
                }""")
                if clipped:
                    print("  clipped", name, clipped[:8], flush=True)
                report.append({"name": name, "overflow": overflow, "clipped": clipped})
                print("shot", name, "overflow" if overflow else "", flush=True)

            T = json.loads((ROOT / "creality_connect_locales" / ("%s.json" % lang)).read_text(encoding="utf-8"))
            T = {**json.loads((ROOT / "creality_connect_locales" / "en.json").read_text(encoding="utf-8")), **T}

            # The printer's MJPEG stream (port 8080) shows the example picture.
            async def camera_frame(route):
                await route.fulfill(status=200, content_type="image/jpeg", body=frame)
            await page.route("http://%s:8080/**" % NAME, camera_frame)

            async def close():
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(150)

            async def look(name):
                await page.locator(".bar-gear").click()
                await page.locator(".settings select").select_option(name)
                await close()

            async def cr_tab(index):
                await page.locator(".cr-tab").nth(index).click()
                await page.wait_for_timeout(250)

            async def web_page(index):
                await page.locator(".nav-item").nth(index).click()
                await page.wait_for_timeout(250)

            try:
                await page.goto("http://cc-showcase.test/")
                await page.emulate_media(color_scheme="light")
                await shot("connect")
                await page.locator("button.pick").first.click()
                await page.locator(".cr-tab").first.wait_for()
                await cr_tab(0)
                await page.locator(".slot-frame").first.wait_for()
                emu.push({"modelFanPct": 0, "webrtcSupport": 0, "boxTemp": 31})
                await page.wait_for_timeout(800)

                # Idle printer: send a sliced file through the CFS.
                gcode = "\n".join([
                    "; generated by OrcaSlicer",
                    "; filament_colour = #FFFFFF;#D62828;#2F6FDE",
                    "; filament_type = PLA;PLA;ABS",
                    '; filament_settings_id = "Creality Hyper PLA";"Creality Hyper PLA";"Creality Hyper ABS"',
                    "; filament used [g] = 12.40, 3.10, 8.75",
                    "G1 X1", ""]).encode()
                await cr_tab(2)
                await page.locator("input[type=file]").set_input_files({"name": "phone stand.gcode", "mimeType": "text/plain", "buffer": gcode})
                await page.locator(".dialog").wait_for()
                await page.locator(".dialog select").first.select_option("cfs")
                await page.wait_for_timeout(400)
                await shot("send-with-cfs-slots")
                await close()

                emu.begin_print("benchy.gcode", progress=63, layer=88, total_layers=140)
                emu.push({"modelFanPct": 100, "fan": 1, "caseFanPct": 40, "fanCase": 1,
                          "auxiliaryFanPct": 30, "fanAuxiliary": 1, "boxTemp": 38})
                await cr_tab(0)
                await page.locator(".camera-start-actions .btn.primary").click()
                await page.wait_for_timeout(2500)
                for scheme in ("light", "dark"):
                    await page.emulate_media(color_scheme=scheme)
                    await shot("creality-print-%s" % scheme, full=True)
                await page.emulate_media(color_scheme="light")
                await shot("cfs-slots", page.locator("#cr-tabs"))
                await page.locator(".slot-pencil").nth(2).click()
                await page.locator(".material-dialog select").first.wait_for()
                await page.wait_for_timeout(400)
                await shot("cfs-slot-editor")
                await close()

                await page.evaluate("window.scrollTo(0, 0)")
                await shot("camera")
                await page.get_by_role("button", name=T["btn_exclude_object"], exact=True).click()
                await page.locator(".exclude-object.available").first.wait_for()
                await page.locator('.exclude-object.available[aria-label="cap"]').click()
                await page.wait_for_timeout(300)
                await shot("exclude-object")
                await close()

                await cr_tab(2)
                await shot("files")
                await cr_tab(3)
                await page.wait_for_timeout(500)
                await shot("history")

                # A finished print's timelapse, played in the plugin's player.
                clip = await page.evaluate('''async (frame) => {
                  const img = new Image(); img.src = "data:image/jpeg;base64," + frame; await img.decode();
                  const c = document.createElement("canvas"); c.width = 935; c.height = 526;
                  const x = c.getContext("2d"); x.drawImage(img, 0, 0, 935, 526);
                  const stream = c.captureStream(10), chunks = [];
                  const rec = new MediaRecorder(stream, {mimeType: "video/webm"});
                  const done = new Promise(r => rec.onstop = r); rec.ondataavailable = e => chunks.push(e.data);
                  rec.start(); const timer = setInterval(() => x.drawImage(img, 0, 0, 935, 526), 100);
                  await new Promise(r => setTimeout(r, 1200)); clearInterval(timer); rec.stop(); await done;
                  const a = new Uint8Array(await new Blob(chunks).arrayBuffer());
                  let s = ""; for (const b of a) s += String.fromCharCode(b); return btoa(s);
                }''', base64.b64encode(frame).decode())
                clip = base64.b64decode(clip)

                async def video(route):
                    await route.fulfill(status=200, content_type="video/webm", body=clip)
                await page.route("**/downloads/video/**", video)
                await cr_tab(4)
                await page.wait_for_timeout(1000)
                emu.push({"elapseVideoList": [
                    {"id": 2, "name": "bracket v2.gcode", "video": "bracket_v2.webm", "starttime": 1794900000},
                    {"id": 3, "name": "calibration_cube.gcode", "video": "calibration_cube.webm", "starttime": 1795000000}]})
                await page.get_by_role("button", name=T["btn_watch"], exact=True).first.wait_for()
                await shot("timelapses")
                await page.get_by_role("button", name=T["btn_watch"], exact=True).first.click()
                await page.wait_for_function('document.querySelector(".timelapse-video") && document.querySelector(".timelapse-video").readyState >= 2', timeout=8000)
                await shot("timelapse-player")
                await close()

                await page.locator(".bar-gear").click()
                await page.wait_for_timeout(300)
                await shot("settings")
                await close()

                for name in ("mainsail", "fluidd"):
                    await look(name)
                    await web_page(0)
                    await page.set_viewport_size({"width": args.web_width, "height": 900})
                    for scheme in ("light", "dark"):
                        await page.emulate_media(color_scheme=scheme)
                        await shot("%s-%s" % (name, scheme), full=True)
                    await page.set_viewport_size({"width": 1280, "height": 860})
                await page.emulate_media(color_scheme="light")
                await look("creality")
                await cr_tab(0)

                await page.set_viewport_size({"width": 400, "height": 1000})
                for scheme in ("light", "dark"):
                    await page.emulate_media(color_scheme=scheme)
                    # Show the CFS units, with the print speed above them.
                    await page.evaluate("document.querySelector('#cr-tabs').scrollIntoView({block: 'start'}); scrollBy(0, -260)")
                    await shot("narrow-%s" % scheme)
                    await shot("narrow-cfs-%s" % scheme, page.locator("#cr-tabs"))
                await page.set_viewport_size({"width": 1280, "height": 860})
                await page.emulate_media(color_scheme="light")
            finally:
                (out / "report.json").write_text(json.dumps({"shots": report, "errors": errors}, indent=2), encoding="utf-8")
                screen.on_unload()
                await browser.close()
    shutil.rmtree(storage, ignore_errors=True)
    problems = errors + ["%s: %s" % (item["name"], ", ".join(item["clipped"])) for item in report if item["clipped"] or item["overflow"]]
    if args.media and not problems:
        for name, target in MEDIA_SHOTS.items():
            (MEDIA / target).write_bytes((out / (name + ".png")).read_bytes())
        print("media updated", flush=True)
    for problem in problems:
        print("PROBLEM", problem, flush=True)
    return 1 if problems else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", help="folder for the shots; a temporary one by default")
    parser.add_argument("--media", action="store_true", help="replace the pictures in media/ when every check passes")
    parser.add_argument("--language", default="en")
    parser.add_argument("--only", default="")
    parser.add_argument("--web-width", type=int, default=1440)
    parser.add_argument("--scale", type=float, default=1.0)
    raise SystemExit(asyncio.run(main(parser.parse_args())))
