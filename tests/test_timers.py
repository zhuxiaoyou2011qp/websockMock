from PySide6.QtTest import QSignalSpy

from ws_mock_client.services.timers import TimerService


def test_timer_fires_repeatedly(qtbot):
    service = TimerService()
    spy = QSignalSpy(service.fired)
    service.start("a", 50)
    qtbot.wait(240)
    assert spy.count() >= 2
    service.stop_all()


def test_pause_and_resume(qtbot):
    service = TimerService()
    spy = QSignalSpy(service.fired)
    service.start("a", 50)
    qtbot.wait(140)
    assert spy.count() >= 1

    service.set_paused(True)
    paused_count = spy.count()
    qtbot.wait(160)
    assert spy.count() == paused_count

    service.set_paused(False)
    qtbot.wait(160)
    assert spy.count() > paused_count
    service.stop_all()


def test_stop_removes_timer(qtbot):
    service = TimerService()
    spy = QSignalSpy(service.fired)
    service.start("a", 50)
    qtbot.wait(80)
    service.stop("a")
    count = spy.count()
    qtbot.wait(160)
    assert spy.count() == count
    assert service.is_running("a") is False


def test_interval_is_clamped_to_minimum():
    service = TimerService()
    service.start("a", 1)
    assert service.interval("a") == 50
    service.stop_all()


def test_multiple_timers_are_independent(qtbot):
    service = TimerService()
    spy = QSignalSpy(service.fired)
    service.start("a", 50)
    service.start("b", 80)
    qtbot.wait(260)
    names = {spy.at(index)[0] for index in range(spy.count())}
    assert {"a", "b"}.issubset(names)
    service.stop_all()
