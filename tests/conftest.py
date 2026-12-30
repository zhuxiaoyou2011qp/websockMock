import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")


@pytest.fixture(autouse=True, scope="session")
def isolated_app_settings(tmp_path_factory):
    client_path = tmp_path_factory.mktemp("client_settings") / "settings.ini"
    server_path = tmp_path_factory.mktemp("server_settings") / "settings.ini"
    os.environ["WS_MOCK_CLIENT_SETTINGS"] = str(client_path)
    os.environ["WS_MOCK_SERVER_SETTINGS"] = str(server_path)
    yield client_path
