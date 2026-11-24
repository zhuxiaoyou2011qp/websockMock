import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")


@pytest.fixture(autouse=True, scope="session")
def isolated_app_settings(tmp_path_factory):
    path = tmp_path_factory.mktemp("settings") / "settings.ini"
    os.environ["WS_MOCK_CLIENT_SETTINGS"] = str(path)
    yield path
