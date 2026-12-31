import logging

from markupsafe import escape
import pytest
import requests

from hub_web import notifications
from hub_web.routes import pages


@pytest.mark.parametrize("url", ["/", "/apropos", "/contact", "/projets/", "/healthz", "/robots.txt", "/sitemap.xml"])
def test_static_pages(client, url):
    assert client.get(url).status_code == 200


def test_every_project_page_renders(app, client):
    with app.test_request_context():
        from hub_web.routes.projets import project_url

        urls = [(p, project_url(p)) for p in app.extensions["content"].all()]
    assert len(urls) >= 20
    for project, url in urls:
        resp = client.get(url)
        assert resp.status_code == 200, url
        assert str(escape(project.nom)) in resp.get_data(as_text=True), url


def test_old_urls_are_preserved(client):
    # URLs de l'ancien site Flask
    for url in ("/projets/splendor/", "/projets/homelab/", "/projets/homelab/wikijs/", "/projets/loup-garou/"):
        assert client.get(url).status_code == 200, url


def test_homelab_lists_its_services(client):
    html = client.get("/projets/homelab/").get_data(as_text=True)
    assert "Services du HomeLab" in html and "/projets/homelab/wikijs/" in html


def test_child_back_link_goes_to_parent(client):
    html = client.get("/projets/homelab/wikijs/").get_data(as_text=True)
    assert 'href="/projets/homelab/"' in html and "Retour au HomeLab" in html


def test_hub_lists_only_top_level(client):
    html = client.get("/projets/").get_data(as_text=True)
    assert "/projets/splendor/" in html and "/projets/homelab/wikijs/" not in html


@pytest.mark.parametrize("url", ["/nope", "/projets/nope/", "/projets/homelab/nope/", "/projets/splendor/nope/"])
def test_404(client, url):
    resp = client.get(url)
    assert resp.status_code == 404
    assert "404" in resp.get_data(as_text=True)


def test_sitemap_contains_projects(client):
    xml = client.get("/sitemap.xml").get_data(as_text=True)
    assert "/projets/splendor/" in xml and "/projets/homelab/vpn/" in xml


# ── Formulaire de contact ────────────────────────────────────────────────────

GOOD = {"nom": "Alice", "email": "alice@example.org", "message": "Bonjour !"}


@pytest.fixture()
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(pages, "send_contact_email", lambda cfg, clean: calls.append(clean) or True)
    monkeypatch.setattr(pages, "notify", lambda *a, **k: True)  # pas de réseau ntfy dans les tests
    return calls


def test_contact_ok(client, sent):
    resp = client.post("/contact/send", json=GOOD)
    assert resp.status_code == 200 and resp.json["success"] is True
    assert len(sent) == 1
    assert sent[0]["email"] == "alice@example.org"
    assert sent[0]["message"] == "Bonjour !"


@pytest.mark.parametrize("bad", [
    {}, {"nom": "A"}, {**GOOD, "email": "pas-un-mail"}, {**GOOD, "message": "x" * 5001}, {**GOOD, "nom": "   "},
])
def test_contact_validation(client, sent, bad):
    resp = client.post("/contact/send", json=bad)
    assert resp.status_code == 400 and resp.json["success"] is False
    assert not sent


def test_contact_rejects_non_json(client, sent):
    assert client.post("/contact/send", data="x").status_code == 400


def test_contact_honeypot_is_silent(client, sent):
    resp = client.post("/contact/send", json={**GOOD, "website": "http://spam"})
    assert resp.status_code == 200 and resp.json["success"] is True
    assert not sent


def test_contact_rate_limit(client, sent):
    codes = [client.post("/contact/send", json=GOOD).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_contact_unconfigured(app, client):
    app.config["SMTP_PASSWORD"] = ""
    assert client.post("/contact/send", json=GOOD).status_code == 503


def test_contact_mail_failure(client, sent, monkeypatch):
    monkeypatch.setattr(pages, "send_contact_email", lambda cfg, clean: False)
    assert client.post("/contact/send", json=GOOD).status_code == 502


def test_contact_notification_failure_is_best_effort(client, sent, monkeypatch):
    monkeypatch.setattr(pages, "notify", lambda *a, **k: False)
    resp = client.post("/contact/send", json=GOOD)
    assert resp.status_code == 200 and resp.json["success"] is True
    assert len(sent) == 1


def test_contact_ok_without_notifications_url(app, client, sent):
    app.config["NOTIFICATIONS_URL"] = ""
    resp = client.post("/contact/send", json=GOOD)
    assert resp.status_code == 200 and resp.json["success"] is True
    assert len(sent) == 1


def test_contact_get_not_allowed_returns_json(client):
    resp = client.get("/contact/send")
    assert resp.status_code == 405 and resp.json["success"] is False


def test_contact_unexpected_mail_exception_returns_json(client, sent, monkeypatch):
    def boom(cfg, clean):
        raise RuntimeError("erreur imprévue")

    monkeypatch.setattr(pages, "send_contact_email", boom)
    resp = client.post("/contact/send", json=GOOD)
    assert resp.status_code == 502
    assert resp.is_json
    assert resp.json["success"] is False
    assert "erreur imprévue" not in resp.get_data(as_text=True)


def test_contact_invalid_notifications_url_is_best_effort(app, client, monkeypatch, caplog):
    app.config["NOTIFICATIONS_URL"] = "ntfy.test/topic-secret"
    monkeypatch.setattr(pages, "send_contact_email", lambda cfg, clean: True)
    caplog.set_level(logging.WARNING)
    resp = client.post("/contact/send", json=GOOD)
    assert resp.status_code == 200 and resp.json["success"] is True
    assert "topic-secret" not in caplog.text


def test_unexpected_error_other_path_is_html(app, client):
    @app.get("/_boom-test")
    def _boom():
        raise RuntimeError("erreur imprévue")

    resp = client.get("/_boom-test")
    assert resp.status_code == 500
    assert resp.mimetype == "text/html"
    assert "erreur imprévue" not in resp.get_data(as_text=True)


def test_notify_invalid_url_no_request_and_no_log(monkeypatch, caplog):
    called = []

    def fail_post(*args, **kwargs):
        called.append((args, kwargs))
        raise AssertionError("requests.post ne doit pas être appelé")

    monkeypatch.setattr(notifications.requests, "post", fail_post)
    caplog.set_level(logging.WARNING)
    assert notifications.notify("ntfy.test/topic-secret", "Titre", "Message") is False
    assert not called
    assert "ntfy.test" not in caplog.text and "topic-secret" not in caplog.text


def test_notify_request_exception_does_not_log_url(monkeypatch, caplog):
    def boom(url, **kwargs):
        raise requests.ConnectionError(f"connexion impossible vers {url}")

    monkeypatch.setattr(notifications.requests, "post", boom)
    caplog.set_level(logging.WARNING)
    assert notifications.notify("https://ntfy.test/topic-secret", "Titre", "Message") is False
    assert "ntfy.test" not in caplog.text and "topic-secret" not in caplog.text
    assert "ConnectionError" in caplog.text


# ── Thème clair / sombre ─────────────────────────────────────────────────────

def test_theme_toggle_is_on_every_page(client):
    for url in ("/", "/apropos", "/contact", "/projets/", "/projets/splendor/", "/nope"):
        html = client.get(url).get_data(as_text=True)
        assert 'id="theme-toggle"' in html and "js/theme.js" in html, url
