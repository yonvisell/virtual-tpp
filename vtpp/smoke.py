"""Exercise a packaged executable without a second Python installation."""

import time

from .client import Client


def check(win, app):
    failures = []

    def require(value, why):
        if not value:
            failures.append(why)

    def wait(test, timeout=4):
        end = time.monotonic() + timeout
        while not test() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        require(test(), "Timeout in smoke test")

    c = Client("127.0.0.1", port=win.engine.address[1], timeout=2)
    try:
        app.processEvents()
        require(c.status()["limit_C"] == 700, "Default limit")
        c.command(0.6, 3, [22])
        wait(
            lambda: (
                win.engine.last_command is not None
                and win.engine.history.end > win.engine.last_command["end_us"] + 25000
            )
        )
        win.tick()
        win.last_command()
        require(win.data[:, 34].max() > 10, "No simulated force")
        win.toggle_pixel(12, True)
        require(len(win.tracks.tracks[0].curves) == 2, "Multiple plots")
        win.settings()
        app.processEvents()
        win.options.limit.setText("450.5")
        win.options.apply()
        app.processEvents()
        require(c.status()["limit_C"] == 450.5, "Configuration")
        win.api_btn.click()
        app.processEvents()
        require(win.api.isVisible() and "/train <Np>" in win.reference.toPlainText(), "API reference")
        win.api.close()
        win.help()
        app.processEvents()
        require("Methods" in win.guide.toPlainText(), "Missing documentation")
        win.guide.close()
        require(not win.grab().isNull(), "Could not render")
        require(not win.engine.error, win.engine.error)
    finally:
        c.close()
    if failures:
        raise RuntimeError(", ".join(failures))
