import pytest

from hub_web import create_app


@pytest.fixture()
def app():
    return create_app({
        "TESTING": True,
        "NOTIFICATIONS_URL": "http://ntfy.test/topic",
        "CONTACT_RATE_LIMIT": 3,
        # SMTP factice : les tests ne font aucun réseau (pages.send_contact_email est monkeypatché).
        "SMTP_HOST": "smtp.test",
        "SMTP_PORT": 587,
        "SMTP_USERNAME": "bot@orange.fr",
        "SMTP_PASSWORD": "secret",
        "SMTP_FROM": "bot@orange.fr",
        "SMTP_USE_TLS": 1,
        "CONTACT_TO_EMAIL": "dr05@orange.fr",
        # Les notifications de visite ont leurs propres tests (tests/test_visits.py).
        "VISIT_NOTIFICATIONS_ENABLED": 0,
    })


@pytest.fixture()
def client(app):
    return app.test_client()
