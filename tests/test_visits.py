import re

import pytest
import requests

import hub_web.visits as visits
from hub_web import create_app

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
BOT_UA = "Googlebot/2.1 (+http://www.google.com/bot.html)"
GEO_OK = {
    "status": "success",
    "country": "France",
    "regionName": "Île-de-France",
    "city": "Paris",
}
GEO_URL = "http://ip-api.com/json/{ip}?fields=status,country,regionName,city"


class FakeGeoResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


@pytest.fixture(autouse=True)
def clear_geo_cache():
    visits._GEO_CACHE.clear()
    yield
    visits._GEO_CACHE.clear()


@pytest.fixture()
def visit_app():
    return create_app({
        "TESTING": True,
        "NOTIFICATIONS_URL": "http://ntfy.test/topic",
        "VISIT_NOTIFICATIONS_ENABLED": 1,
        "AUTH_PUBLIC_URL": "",
        "AUTH_INTERNAL_URL": "",
        "APP_URL": "",
    })


@pytest.fixture()
def visit_client(visit_app):
    return visit_app.test_client()


@pytest.fixture()
def calls(monkeypatch):
    """Capture les appels à notify() et simule ip-api.com, sans aucun réseau."""
    recorded = []

    def fake_notify(url, **kwargs):
        recorded.append({"url": url, **kwargs})
        return True

    monkeypatch.setattr(visits, "notify", fake_notify)
    monkeypatch.setattr(visits.requests, "get", lambda *a, **k: FakeGeoResponse(GEO_OK))
    return recorded


def get(client, path, ua=UA, ip=None):
    extra = {"environ_base": {"REMOTE_ADDR": ip}} if ip else {}
    return client.get(path, headers={"User-Agent": ua}, **extra)


# ── is_bot ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ua", ["", "   ", BOT_UA, "curl/8.0.1", "Wget/1.21", "python-requests/2.31", "HeadlessChrome"])
def test_is_bot_true(ua):
    assert visits.is_bot(ua) is True


@pytest.mark.parametrize("ua", [UA, "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X)"])
def test_is_bot_false(ua):
    assert visits.is_bot(ua) is False


# ── approx_location ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("ip", ["10.0.0.1", "127.0.0.1", "192.168.1.5", "::1", "not-an-ip", ""])
def test_approx_location_local_ips_no_network(monkeypatch, ip):
    def fail(*a, **k):
        raise AssertionError("aucun appel réseau attendu")

    monkeypatch.setattr(visits.requests, "get", fail)
    assert visits.approx_location(ip, GEO_URL) == "réseau local"


def test_approx_location_success_and_cache(monkeypatch):
    fetched = []

    def fake_get(url, timeout=None):
        fetched.append((url, timeout))
        return FakeGeoResponse(GEO_OK)

    monkeypatch.setattr(visits.requests, "get", fake_get)
    assert visits.approx_location("8.8.8.8", GEO_URL) == "Paris, Île-de-France, France"
    assert visits.approx_location("8.8.8.8", GEO_URL) == "Paris, Île-de-France, France"
    assert len(fetched) == 1
    assert fetched[0][0] == "http://ip-api.com/json/8.8.8.8?fields=status,country,regionName,city"
    assert fetched[0][1] == 2


def test_approx_location_ignores_empty_fields(monkeypatch):
    payload = {"status": "success", "country": "France", "regionName": "", "city": "Lyon"}
    monkeypatch.setattr(visits.requests, "get", lambda *a, **k: FakeGeoResponse(payload))
    assert visits.approx_location("8.8.4.4", GEO_URL) == "Lyon, France"


def test_approx_location_failure_returns_unknown(monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("réseau coupé")

    monkeypatch.setattr(visits.requests, "get", boom)
    assert visits.approx_location("8.8.4.4", GEO_URL) == "lieu inconnu"


def test_approx_location_timeout_returns_unknown(monkeypatch):
    def boom(*a, **k):
        raise requests.Timeout("trop lent")

    monkeypatch.setattr(visits.requests, "get", boom)
    assert visits.approx_location("1.0.0.1", GEO_URL) == "lieu inconnu"


def test_approx_location_status_fail_returns_unknown(monkeypatch):
    monkeypatch.setattr(
        visits.requests, "get", lambda *a, **k: FakeGeoResponse({"status": "fail", "message": "private range"})
    )
    assert visits.approx_location("8.8.4.4", GEO_URL) == "lieu inconnu"


# ── Déclenchement dans l'app ─────────────────────────────────────────────────

def test_one_notification_per_browser_session(visit_client, calls):
    assert get(visit_client, "/").status_code == 200
    assert get(visit_client, "/apropos").status_code == 200
    assert len(calls) == 1


def test_cookie_cleared_triggers_new_notification(visit_client, visit_app, calls):
    get(visit_client, "/")
    assert len(calls) == 1
    visit_client.delete_cookie(visits.VISIT_COOKIE)
    get(visit_client, "/")
    assert len(calls) == 2

    other = visit_app.test_client()
    get(other, "/contact")
    assert len(calls) == 3


def test_bot_does_not_trigger(visit_client, calls):
    resp = get(visit_client, "/", ua=BOT_UA)
    assert resp.status_code == 200
    assert calls == []


@pytest.mark.parametrize("path", ["/healthz", "/robots.txt", "/sitemap.xml", "/static/css/base.css", "/nope"])
def test_ignored_paths_do_not_trigger(visit_client, calls, path):
    get(visit_client, path)
    assert calls == []
    assert not visit_client.get_cookie(visits.VISIT_COOKIE)


def test_message_contains_time_page_ip_location(visit_client, calls):
    resp = get(visit_client, "/apropos", ip="8.8.8.8")
    assert resp.status_code == 200
    assert len(calls) == 1
    call = calls[0]
    assert call["url"] == "http://ntfy.test/topic"
    assert call["titre"] == "Nouvelle visite du site"
    assert call["priorite"] == "low"
    assert call["tags"] == ["Visite"]
    msg = call["message"]
    assert "/apropos" in msg
    assert "8.8.8.8" in msg
    assert "Paris, Île-de-France, France" in msg
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", msg)


def test_geo_failure_does_not_break_page(visit_client, calls, monkeypatch):
    def boom(*a, **k):
        raise requests.ConnectionError("ip-api en panne")

    monkeypatch.setattr(visits.requests, "get", boom)
    resp = get(visit_client, "/apropos", ip="8.8.4.4")
    assert resp.status_code == 200
    assert len(calls) == 1
    assert "lieu inconnu" in calls[0]["message"]


def test_notify_failure_does_not_break_page(visit_client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("ntfy en panne")

    monkeypatch.setattr(visits, "notify", boom)
    resp = get(visit_client, "/")
    assert resp.status_code == 200


def test_cookie_is_dedicated_and_session_scoped(visit_client, calls):
    resp = get(visit_client, "/")
    cookies = resp.headers.getlist("Set-Cookie")
    assert len(cookies) == 1
    raw = cookies[0]
    assert raw.startswith(f"{visits.VISIT_COOKIE}=1")
    assert "session=" not in raw
    lowered = raw.lower()
    assert "max-age" not in lowered
    assert "expires" not in lowered
    assert "httponly" in lowered
    assert "samesite=lax" in lowered
    assert "path=/" in lowered


def test_disabled_feature_does_not_notify(monkeypatch, calls):
    app = create_app({
        "TESTING": True,
        "NOTIFICATIONS_URL": "http://ntfy.test/topic",
        "VISIT_NOTIFICATIONS_ENABLED": 0,
        "AUTH_PUBLIC_URL": "",
        "AUTH_INTERNAL_URL": "",
        "APP_URL": "",
    })
    client = app.test_client()
    resp = get(client, "/")
    assert resp.status_code == 200
    assert calls == []
    assert not client.get_cookie(visits.VISIT_COOKIE)


def test_empty_notifications_url_does_not_notify(visit_client, calls):
    visit_client.application.config["NOTIFICATIONS_URL"] = ""
    resp = get(visit_client, "/")
    assert resp.status_code == 200
    assert calls == []
    assert not visit_client.get_cookie(visits.VISIT_COOKIE)
