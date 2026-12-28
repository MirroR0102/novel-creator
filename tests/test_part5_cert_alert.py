import logging
import socket
import ssl
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from novel_assistant.cert_status import (
    CertWatcher,
    evaluate_cert_expiry,
    format_alert_message,
    get_certificate_status,
)

WEB = Path(__file__).resolve().parents[1] / "src" / "novel_assistant" / "web"


def test_evaluate_cert_expiry_thresholds():
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    ok = evaluate_cert_expiry(now + timedelta(days=5), now)
    assert ok["status"] == "ok"
    assert ok["days_remaining"] == 5.0

    warning = evaluate_cert_expiry(now + timedelta(days=1, hours=12), now)
    assert warning["status"] == "warning"

    critical = evaluate_cert_expiry(now + timedelta(hours=12), now)
    assert critical["status"] == "critical"

    expired = evaluate_cert_expiry(now - timedelta(hours=1), now)
    assert expired["status"] == "expired"
    assert expired["days_remaining"] == 0.0


def test_format_alert_message_mentions_days_and_urgency():
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    warning = format_alert_message(evaluate_cert_expiry(now + timedelta(days=1, hours=12), now))
    assert "1.5 天" in warning
    assert "certbot" in warning
    expired = format_alert_message(evaluate_cert_expiry(now - timedelta(minutes=5), now))
    assert "已过期" in expired


def test_get_certificate_status_unavailable_without_https():
    status = get_certificate_status("127.0.0.1", 1, timeout=0.5)
    assert status["status"] == "unavailable"
    assert status["days_remaining"] is None
    assert status["not_after"] is None


def _make_self_signed(tmp_path: Path, days: float) -> tuple[Path, Path]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .sign(key, hashes.SHA256())
    )
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    return cert_path, key_path


def _serve_tls_once(cert_path: Path, key_path: Path):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    server.settimeout(5)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    def handle() -> None:
        try:
            conn, _ = server.accept()
            with conn:
                with context.wrap_socket(conn, server_side=True):
                    pass
        except Exception:
            pass
        finally:
            server.close()

    thread = threading.Thread(target=handle, daemon=True)
    thread.start()
    return server.getsockname()[1], thread


def test_get_certificate_status_reads_certificate_over_tls(tmp_path: Path):
    cert_path, key_path = _make_self_signed(tmp_path, days=5)
    port, thread = _serve_tls_once(cert_path, key_path)
    status = get_certificate_status("127.0.0.1", port, timeout=3)
    thread.join(timeout=5)
    assert status["status"] == "ok"
    assert 4.5 < status["days_remaining"] <= 5.1
    assert status["not_after"]


def test_get_certificate_status_warns_for_nearly_expired_certificate(tmp_path: Path):
    cert_path, key_path = _make_self_signed(tmp_path, days=1.5)
    port, thread = _serve_tls_once(cert_path, key_path)
    status = get_certificate_status("127.0.0.1", port, timeout=3)
    thread.join(timeout=5)
    assert status["status"] == "warning"


def test_cert_watcher_logs_alert_once(monkeypatch, caplog):
    from novel_assistant import cert_status

    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    status = evaluate_cert_expiry(now + timedelta(days=1, hours=12), now)
    monkeypatch.setattr(cert_status, "get_certificate_status", lambda host, port: status)

    watcher = CertWatcher("127.0.0.1", 443, interval=3600)
    with caplog.at_level(logging.WARNING, logger="novel_assistant.cert_status"):
        watcher.check_once()
        watcher.check_once()
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert "HTTPS 证书" in messages[0]
    assert "1.5 天" in messages[0]


def test_cert_watcher_stays_quiet_when_ok_or_unavailable(monkeypatch, caplog):
    from novel_assistant import cert_status

    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    ok = evaluate_cert_expiry(now + timedelta(days=5), now)
    monkeypatch.setattr(cert_status, "get_certificate_status", lambda host, port: ok)
    watcher = CertWatcher("127.0.0.1", 443, interval=3600)
    with caplog.at_level(logging.WARNING, logger="novel_assistant.cert_status"):
        watcher.check_once()
        monkeypatch.setattr(
            cert_status,
            "get_certificate_status",
            lambda host, port: {"status": "unavailable", "days_remaining": None, "not_after": None},
        )
        watcher.check_once()
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_certificate_alert_is_not_exposed_to_web(client):
    assert client.get("/api/system/certificate").status_code == 404
    html = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    styles = (WEB / "app.css").read_text(encoding="utf-8")
    assert "cert-alert" not in html
    assert "/api/system/certificate" not in script
    assert "checkCertAlert" not in script
    assert ".cert-alert" not in styles
