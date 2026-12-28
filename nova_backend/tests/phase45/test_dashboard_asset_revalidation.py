from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from src import brain_server


def test_changed_dashboard_scripts_have_content_versioned_urls():
    html = brain_server.INDEX_HTML.read_text(encoding="utf-8")
    frontend = Path(__file__).resolve().parents[3] / "Nova-Frontend-Dashboard" / "index.html"
    assert frontend.read_text(encoding="utf-8") == html
    for name in ("dashboard.js", "dashboard-chat-news.js", "dashboard-control-center.js"):
        digest = hashlib.sha256((brain_server.STATIC_DIR / name).read_bytes()).hexdigest()[:16]
        assert f'/static/{name}?v={digest}' in html


def test_dashboard_html_and_javascript_require_revalidation():
    client = TestClient(brain_server.app)
    for path in ("/", "/static/dashboard.js", "/static/dashboard-chat-news.js"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache, must-revalidate"
        assert response.headers["etag"]


def test_matching_cached_javascript_revalidates_with_etag():
    client = TestClient(brain_server.app)
    path = "/static/dashboard-chat-news.js"
    first = client.get(path)
    second = client.get(path, headers={"If-None-Match": first.headers["etag"]})
    assert second.status_code == 304
    assert second.headers["cache-control"] == "no-cache, must-revalidate"


def test_tokenized_dashboard_root_serves_html_without_redirect():
    client = TestClient(brain_server.app, follow_redirects=False)
    response = client.get("/?launch=0123456789abcdef0123456789abcdef")
    assert response.status_code == 200
    assert "location" not in response.headers
    assert 'src="/static/dashboard.js?v=' in response.text
    assert 'src="/static/dashboard-chat-news.js?v=' in response.text
