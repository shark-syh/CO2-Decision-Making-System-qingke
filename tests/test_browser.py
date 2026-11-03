"""打开浏览器：优先 Edge/Chrome，避免落到 IE11。"""

from __future__ import annotations

from pathlib import Path

from app.browser import find_modern_browser, open_url


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"stub")
    return path


def test_find_prefers_edge_over_chrome(tmp_path: Path) -> None:
    edge = _touch(tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    _touch(tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe")
    assert find_modern_browser([tmp_path]) == edge


def test_find_falls_back_to_chrome(tmp_path: Path) -> None:
    chrome = _touch(tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe")
    assert find_modern_browser([tmp_path]) == chrome


def test_find_returns_none_when_nothing_installed(tmp_path: Path) -> None:
    assert find_modern_browser([tmp_path]) is None


def test_open_url_launches_found_browser(monkeypatch, tmp_path: Path) -> None:
    exe = _touch(tmp_path / "msedge.exe")
    calls: list[list[str]] = []
    monkeypatch.setattr("app.browser.find_modern_browser", lambda: exe)
    monkeypatch.setattr("app.browser.subprocess.Popen", lambda args, **kwargs: calls.append(args))

    assert open_url("http://127.0.0.1:8765/") == str(exe)
    assert calls == [[str(exe), "http://127.0.0.1:8765/"]]


def test_open_url_falls_back_to_edge_protocol(monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr("app.browser.find_modern_browser", lambda: None)
    monkeypatch.setattr("app.browser.sys.platform", "win32")
    monkeypatch.setattr("app.browser.os.startfile", lambda target: opened.append(target), raising=False)
    monkeypatch.setattr("app.browser.webbrowser.open", lambda url: opened.append(url))

    assert open_url("http://127.0.0.1:8765/") == "microsoft-edge:"
    assert opened == ["microsoft-edge:http://127.0.0.1:8765/"]
