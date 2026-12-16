import pytest

from app.live_session.lifecycle import Lifecycle, LocalUsage


class Listener:
    recipient = None

    def subscribe(self, callback):
        self.recipient = callback
        return self.unsubscribe

    def unsubscribe(self):
        self.recipient = None

    def press(self, key):
        if self.recipient is not None:
            self.recipient(key)


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_minimized_remains_active_and_button_stop_releases_listener():
    listener = Listener()
    stops = []
    lifecycle = Lifecycle(listener=listener, on_stop=lambda: stops.append(1))
    assert not lifecycle.view.indicator_visible
    lifecycle.start()
    lifecycle.set_minimized(True)
    assert lifecycle.view.state == "active_minimized"
    assert lifecycle.view.indicator_visible
    assert not stops
    lifecycle.set_minimized(False)
    assert lifecycle.view.state == "active"
    lifecycle.stop()
    lifecycle.stop()
    assert lifecycle.view.state == "stopped"
    assert not lifecycle.view.indicator_visible
    assert listener.recipient is None
    assert stops == [1]
    with pytest.raises(RuntimeError):
        lifecycle.start()


def test_two_escape_edges_stop_within_one_second_even_when_minimized():
    listener, clock, stops = Listener(), Clock(), []
    lifecycle = Lifecycle(listener=listener, clock=clock, on_stop=lambda: stops.append(1))
    lifecycle.start()
    lifecycle.set_minimized(True)
    listener.press("Escape")
    clock.now = 1.01
    listener.press("Escape")
    assert lifecycle.view.state == "active_minimized"
    clock.now = 2.0
    listener.press("Escape")
    assert stops == [1]
    assert listener.recipient is None


@pytest.mark.parametrize("shortcut", [None, "Ctrl+Shift+Space"])
def test_shortcut_only_requests_activation(shortcut):
    listener, stops = Listener(), []
    options = {"activate_shortcut": shortcut} if shortcut else {}
    lifecycle = Lifecycle(listener=listener, on_stop=lambda: stops.append(1), **options)
    listener.press("Space")
    if shortcut:
        listener.press("Ctrl+Space")
    assert not lifecycle.view.activation_requested
    listener.press(shortcut or "Ctrl+Space")
    assert lifecycle.view.state == "ready"
    assert lifecycle.view.activation_requested
    assert not lifecycle.view.indicator_visible
    lifecycle.start()
    assert not lifecycle.view.activation_requested


def test_bad_shortcut_is_rejected_before_subscription():
    listener = Listener()
    with pytest.raises(ValueError):
        Lifecycle(listener=listener, on_stop=lambda: None, activate_shortcut="Ctrl+A")
    assert listener.recipient is None


def test_usage_notices_are_exact_and_pause_preserves_local_count():
    usage = LocalUsage(10)
    assert [usage.reserve_request().notices for _ in range(10)] == [
        (10,), (20,), (30,), (40,), (50,), (60,), (70,), (80,), (90,), (),
    ]
    assert usage.view.paused
    with pytest.raises(RuntimeError):
        usage.reserve_request()
    assert usage.view.local_requests == 10
    assert not usage.extend_reference(20).paused
    assert usage.reserve_request().local_requests == 11


def test_custom_pause_and_no_pause():
    usage = LocalUsage(10, pause_percent=30)
    assert not usage.reserve_request().paused
    assert not usage.reserve_request().paused
    assert usage.reserve_request().paused
    with pytest.raises(RuntimeError):
        usage.reserve_request()
    assert not usage.extend_reference(20).paused
    assert usage.reserve_request().local_requests == 4
    usage = LocalUsage(2, pause_percent=None)
    assert usage.reserve_request().notices == (10, 20, 30, 40, 50)
    assert usage.reserve_request().notices == (60, 70, 80, 90)
    assert not usage.reserve_request().paused
