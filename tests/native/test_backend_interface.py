from app.native.backend import APPS
from app.native.mock_backend import MockBackend


def test_mock_implements_methods_without_touching_system():
    backend = MockBackend()
    app = APPS["finder"]
    assert backend.is_available() and backend.name == "mock"
    assert backend.app_open(app).ok and backend.app_quit(app).ok
    assert backend.ax_menu(app, ["View"]).ok
    assert backend.ax_type(app, "e1", "fixture").ok
    assert backend.ax_click(app, "e1").ok
    assert len(backend.windows(app)) == 1
