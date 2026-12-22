"""Native Qt mouse, keyboard and window interaction tests."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import time

import pytest
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W
from PySide6.QtTest import QTest

from vtpp.app import Window
from vtpp.model import IDS, client

Qt = C.Qt


@pytest.fixture(scope="module")
def app():
    q = W.QApplication.instance() or W.QApplication(["Virtual PulseTile"])
    q.setQuitOnLastWindowClosed(False)
    q.setStyle("Fusion")
    yield q


@pytest.fixture
def ui(app):
    w = Window(port=0)
    w.show()
    QTest.qWait(65)
    yield w
    w.close()
    w.deleteLater()
    app.processEvents()


def wait(condition):
    start = time.monotonic()
    while not condition() and time.monotonic() - start < 4:
        QTest.qWait(20)
    assert condition()


def click(w):
    QTest.mouseClick(w, Qt.LeftButton)


def pixel(w, code, shift=False):
    rect = dict(w.map.rects())[code]
    QTest.mouseClick(
        w.map, Qt.LeftButton, Qt.ShiftModifier if shift else Qt.NoModifier, rect.center().toPoint()
    )


def test_map_and_playback(ui):
    pixel(ui, 21)
    for code in (22, 23, 33):
        pixel(ui, code, True)
    assert ui.chosen == [21, 22, 23, 33]
    assert len(ui.tracks.tracks[-1].curves) == 4
    pixel(ui, 23, True)
    assert ui.chosen == [21, 22, 33]
    pixel(ui, 22)
    ui.map_name.setCurrentText("Peak force")
    before = ui.map.values.copy()
    click(ui.play)
    QTest.qWait(100)
    assert ui.playing and ui.map_name.currentText() == "Blocked force"
    assert abs(ui.map.values[4] - before[4]) > 0.1
    click(ui.play)
    assert not ui.playing
    click(ui.metrics[0])
    assert ui.cursor == ui.data[ui.data[:, 34].argmax(), 0]
    ui.map_name.setCurrentText("Peak temperature")
    click(ui.play)
    assert ui.map_name.currentText() == "Local wire maximum"
    click(ui.play)
    click(ui.fit)
    assert ui.span == 200000
    ui.span_edit.setFocus()
    ui.span_edit.selectAll()
    QTest.keyClicks(ui.span_edit, "10.5 ms")
    QTest.keyClick(ui.span_edit, Qt.Key_Return)
    assert ui.span == 10500
    original = ui.span
    pos = C.QPoint(round(ui.rail.scale(ui.left + ui.span)), 10)
    QTest.mousePress(ui.rail, Qt.LeftButton, pos=pos)
    QTest.mouseMove(ui.rail, pos + C.QPoint(35, 0))
    QTest.mouseRelease(ui.rail, Qt.LeftButton, pos=pos + C.QPoint(35, 0))
    assert ui.span > original


def test_settings_and_layout(ui):
    click(ui.settings_btn)
    QTest.qWait(30)
    s = ui.options
    s.slider.setValue(230)
    assert float(s.buffer.text().split()[0]) == pytest.approx(200.0)
    s.buffer.setText("1500. s")
    assert s.slider.maximum() >= 317
    s.buffer.setText("10. s")
    assert s.slider.value() == 100
    s.limit.setText("300.25")
    s.theme.setCurrentIndex(1)
    s.signals[4].setChecked(True)
    s.signals[7].setChecked(True)
    click(s.apply_btn)
    QTest.qWait(50)
    assert ui.engine.config.limit == 300.25 and ui.dark
    assert ui.hold.events[0]["result"] == "temperature_limit"
    assert len(ui.tracks.tracks) == 5
    ui.resize(850, 650)
    QTest.qWait(80)
    assert ui.editor.height() > ui.editor.fontMetrics().height() + 12
    assert ui.map.isVisible() and ui.metrics[1].isVisible()
    pixel(ui, 33, True)
    assert len(ui.tracks.tracks[-1].curves) == 2
    click(ui.settings_btn)
    QTest.qWait(30)
    s = ui.options
    s.rows.setValue(4)
    s.cells.setValue(3)
    s.assembly.setCurrentIndex(s.assembly.findText("DP", Qt.MatchStartsWith))
    click(s.apply_btn)
    QTest.qWait(50)
    assert ui.engine.config.assembly == "DP" and ui.map.rows == 4
    assert ui.map.hit(dict(ui.map.rects())[43].center()) is None
    assert not ui.grab().isNull()
    click(ui.help_btn)
    assert ui.guide.isVisible() and "Methods" in ui.guide.toPlainText()
    ui.guide.close()


def test_editor_pause_live_export(ui, tmp_path, monkeypatch):
    ui.editor.setFocus()
    ui.editor.selectAll()
    QTest.keyClicks(ui.editor, "/tpp/ta/1/pattern 2 11 .5 22 .25")
    QTest.keyClick(ui.editor, Qt.Key_Return)
    wait(lambda: ui.hold and not ui.demo)
    assert ui.data[:, 6].max() > 20 and ui.engine.accepted == 1
    c = client.Client("127.0.0.1", port=ui.engine.address[1], timeout=2)
    try:
        frozen = ui.hold.end
        c.command(0.5, 3, [33])
        wait(
            lambda: (
                ui.engine.accepted == 2
                and ui.engine.history.end > ui.engine.last_command["end_us"] + 50000
            )
        )
        assert ui.hold.end == frozen
        click(ui.recent)
        wait(lambda: ui.hold and ui.hold.end > frozen)
        assert ui.data[:, 62].max() > 10
        outfile = tmp_path / "sample.json"
        monkeypatch.setattr(W.QFileDialog, "getSaveFileName", lambda *a: (str(outfile), ""))
        ui.save(ui.left, ui.data[-1, 0], "json")
        wait(lambda: not ui.saving)
        payload = json.loads(outfile.read_text())
        assert payload["pixels"] == list(IDS) and payload["commands"][-1]["origin"] == "udp"
        click(ui.live_btn)
        assert ui.hold is None
        assert ui.span == 2e6
        for track in ui.tracks.tracks:
            assert track.pw.viewRange()[0] == pytest.approx([-2.0, 0.0])
        t = ui.cursor
        # Exercise the normal event dispatcher. QTest.qWait can keep draining
        # repaints indefinitely on a slow Windows offscreen renderer.
        loop = C.QEventLoop()
        deadline = C.QTimer(loop)
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        frames = []

        def observe():
            if ui.cursor > (frames[-1] if frames else t):
                frames.append(ui.cursor)
            if len(frames) == 6:
                loop.quit()

        ui.timer.timeout.connect(observe)
        deadline.start(4000)
        try:
            loop.exec()
        finally:
            deadline.stop()
            ui.timer.timeout.disconnect(observe)
        assert len(frames) >= 6 and ui.cursor > t
        assert ui.zero == ui.cursor
        for track in ui.tracks.tracks:
            assert track.pw.viewRange()[0] == pytest.approx([-2.0, 0.0])
        click(ui.live_btn)
        assert ui.hold is not None and ui.zero == ui.hold.end
        click(ui.listen)
        assert ui.engine.address is None
        click(ui.listen)
        assert c.status()["state"] == "ready"
    finally:
        c.close()


def test_terminal_compact_and_reception(ui):
    click(ui.terminal_btn)
    terminal = ui.terminal
    assert terminal.isVisible()
    assert int(terminal.port.text()) == ui.engine.address[1]
    draft = terminal.entry.text()
    click(terminal.check)
    wait(lambda: "Reply  ready" in terminal.output.toPlainText())
    assert not ui.engine.accepted and terminal.entry.text() == draft and not terminal.history
    QTest.keyClick(terminal.entry, Qt.Key_Return)
    wait(
        lambda: (
            ui.engine.accepted == 1
            and not ui.demo
            and ui.engine.history.end > ui.engine.board_end + 30000
        )
    )
    assert ui.engine.last_command["origin"] == "udp"
    terminal.entry.setText("/tpp/ta/1/status")
    QTest.keyClick(terminal.entry, Qt.Key_Return)
    wait(lambda: terminal.output.toPlainText().count("Reply  ready") == 2)
    QTest.keyClick(terminal.entry, Qt.Key_Up)
    assert terminal.entry.text().endswith("/status")
    terminal.entry.setText("/tpp/ta/1 1.0 3.0 99")
    QTest.keyClick(terminal.entry, Qt.Key_Return)
    assert "Not sent" in terminal.output.toPlainText()
    assert ui.engine.received == 3
    click(ui.recent)
    wait(lambda: ui.hold is not None)
    click(ui.compact_btn)
    assert ui.compact and not ui.wrapper.isVisible() and ui.map.isVisible()
    assert ui.metrics[0].text().startswith(f"{ui.data[:, 34].max():.3g} mN")
    # The terminal default is a single full-power pulse, including when clipped.
    on = ui.data[:, 29] > 1
    assert sum(on[1:] & ~on[:-1]) + int(on[0]) == 1
    assert ui.width() < 460
    terminal.entry.setText("/tpp/ta/1 1.0 3.0 22")
    QTest.keyClick(terminal.entry, Qt.Key_Return)
    wait(lambda: ui.engine.accepted == 2 and "New input" in ui.state.text())
    click(ui.small_live)
    wait(lambda: ui.hold is None and ui.small_live.isChecked())
    ui.toggle_compact()
    assert ui.wrapper.isVisible() and ui.width() > 800
    terminal.close()


def test_receiver_collision(ui):
    other = Window(port=ui.engine.address[1])
    try:
        other.show()
        assert "in use" in other.problem.text()
        assert other.problem.isVisible() and other.engine.address is None
        assert not other.listen.icon().isNull() and other.listen.text() == "Listen"
        click(ui.listen)
        click(other.listen)
        assert other.engine.address and other.listen.text() == "Listening"
        assert not other.problem.isVisible()
    finally:
        other.close()


def test_api_help_preserves_draft_and_live_receiver(ui):
    ui.resize(834, 625)
    ui.editor.setPlainText("/tpp/ta/1/train 20 3.0")
    draft = ui.editor.toPlainText()
    click(ui.api_btn)
    wait(lambda: ui.api.isVisible())
    assert not ui.api.isModal()
    assert ui.reference.horizontalScrollBar().maximum() == 0
    bar = ui.reference.verticalScrollBar()
    drive, config, usb = ui.api.findChildren(W.QPushButton)
    click(config)
    wait(lambda: bar.value() > 0)
    middle = bar.value()
    click(usb)
    wait(lambda: bar.value() > middle)
    click(drive)
    wait(lambda: bar.value() < middle)
    assert ui.engine.received == ui.engine.accepted == 0
    c = client.Client("127.0.0.1", port=ui.engine.address[1], timeout=2)
    try:
        assert c.status()["state"] == "ready"
    finally:
        c.close()
    QTest.keyClick(ui.api, Qt.Key_Escape)
    assert not ui.api.isVisible() and ui.editor.toPlainText() == draft
