"""Envoi des messages du formulaire de contact par e-mail (SMTP)."""
from __future__ import annotations

import logging
import smtplib
import ssl
import threading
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
        host = cfg["SMTP_HOST"]
        port = int(cfg["SMTP_PORT"])
        try:
            timeout = float(cfg.get("SMTP_TIMEOUT", 5))
        except (TypeError, ValueError):
            timeout = 5.0
        use_tls = bool(int(cfg.get("SMTP_USE_TLS", 1)))
        username = cfg.get("SMTP_USERNAME")
        password = cfg.get("SMTP_PASSWORD")
    except Exception as exc:  # en-tête invalide, configuration incomplète…
        log.warning("Envoi e-mail du formulaire de contact échoué : %s", exc)
        return False

    result = [False]

    def _worker() -> None:
        # Thread sans contexte requête/app : uniquement des valeurs simples.
        try:
            with smtplib.SMTP(host, port, timeout=timeout) as smtp:
                if use_tls:
                    smtp.starttls(context=ssl.create_default_context())
                if username and password:
                    smtp.login(username, password)
                smtp.send_message(msg)
            result[0] = True
        except Exception as exc:  # réseau, TLS, authentification…
            log.warning("Envoi e-mail du formulaire de contact échoué : %s", exc)

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()
    # Deadline globale : DNS/STARTTLS/auth cumulés ne peuvent pas dépasser le budget.
    worker.join(timeout=timeout)
    if worker.is_alive():
        log.warning("Envoi e-mail du formulaire de contact interrompu : délai de %ss dépassé", timeout)
        return False
    return result[0]
