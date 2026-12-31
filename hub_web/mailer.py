"""Envoi des messages du formulaire de contact par e-mail (SMTP)."""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

from .notifications import _header

log = logging.getLogger(__name__)


def _sender(cfg) -> str:
    """Expéditeur : SMTP_FROM si renseigné, sinon le compte authentifié (jamais celui du visiteur)."""
    return cfg.get("SMTP_FROM") or cfg.get("SMTP_USERNAME") or ""


def is_configured(cfg) -> bool:
    """True si hôte, expéditeur, destinataire et mot de passe sont renseignés."""
    return bool(cfg.get("SMTP_HOST") and _sender(cfg) and cfg.get("CONTACT_TO_EMAIL") and cfg.get("SMTP_PASSWORD"))


def send_contact_email(cfg, clean: dict) -> bool:
    """Envoie le message de contact par SMTP. Retourne True si parti, False sinon (jamais d'exception)."""
    try:
        msg = EmailMessage()
        msg["From"] = _header(_sender(cfg))
        msg["To"] = _header(cfg["CONTACT_TO_EMAIL"])
        msg["Reply-To"] = _header(clean["email"])
        msg["Subject"] = _header(f"Mail de : {clean['nom']}")
        msg.set_content(
            f"Nom : {clean['nom']}\n"
            f"E-mail : {clean['email']}\n\n"
            f"{clean['message']}\n"
        )
        with smtplib.SMTP(cfg["SMTP_HOST"], int(cfg["SMTP_PORT"]), timeout=10) as smtp:
            if int(cfg.get("SMTP_USE_TLS", 1)):
                smtp.starttls(context=ssl.create_default_context())
            if cfg.get("SMTP_USERNAME") and cfg.get("SMTP_PASSWORD"):
                smtp.login(cfg["SMTP_USERNAME"], cfg["SMTP_PASSWORD"])
            smtp.send_message(msg)
        return True
    except Exception as exc:  # réseau, TLS, authentification, en-tête invalide…
        log.warning("Envoi e-mail du formulaire de contact échoué : %s", exc)
        return False
