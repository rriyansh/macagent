"""Capture synthetic browser evidence in an isolated, loopback-only test."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import sys

from playwright.sync_api import expect, sync_playwright


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        return


def run(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    web = Path(__file__).resolve().parents[1] / "web"
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(web))) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1100, "height": 920})
                url = f"http://127.0.0.1:{server.server_port}"
                page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url + "/parity-lab.html")

                def button(name):
                    return page.get_by_role("button", name=name, exact=True)

                def seen(selector, text):
                    expect(page.locator(selector)).to_contain_text(text, timeout=3000)

                def shot(name):
                    page.screenshot(path=str(output / f"{name}.png"), full_page=True)

                def visible_ink():
                    return page.locator("#ink").evaluate(
                        "(el) => el.getContext('2d').getImageData(0,0,el.width,el.height).data.some(Boolean)"
                    )

                button("Start mock frames").click()
                seen("#state", "Running")
                expect(page.locator("#frames")).not_to_have_text("0")
                shot("01-continuous-frames")
                button("Simulate partial speech").click()
                seen("#voice", "Partial")
                shot("02-partial-transcript")
                button("Switch to text").click()
                seen("#voice", "Input: text")
                shot("03-voice-text-toggle")
                button("Draw overlay shapes").click()
                seen("#events", "Scoped shapes")
                assert visible_ink()
                shot("04-overlay-draw")
                button("Clear all overlays").click()
                seen("#events", "Overlay cleared")
                assert not visible_ink()
                shot("05-overlay-clear")
                button("Stop session").click()
                seen("#state", "Stopped")
                shot("06-stop-button")
                button("Start mock frames").click()
                page.keyboard.press("Escape")
                seen("#events", "1 of 2")
                shot("07-escape-counter")
                button("Stop session").click()
                button("Start mock frames").click()
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
                seen("#events", "Stopped by double Escape")
                button("Simulate owner input").click()
                seen("#state", "Paused for owner input")
                shot("08-takeover-pause")
                button("Confirm resume").click()
                button("Start 3-second review").click()
                seen("#events", "no action can fire")
                shot("09-confirmation-countdown")
                button("Cancel review").click()
                seen("#events", "Zero actions dispatched")
                button("Show 50% usage notice").click()
                seen("#meter", "50%")
                shot("10-usage-meter")
                page.get_by_label("Custom instructions (mock, not saved)").fill("Explain before acting")
                seen("#preference", "Not sent or stored")
                shot("11-custom-instructions")
                button("Show permission matrix").click()
                expect(page.locator("#permission-list")).to_be_visible()
                shot("12-permissions")
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    run(Path(sys.argv[1] if len(sys.argv) > 1 else "parity-evidence"))
