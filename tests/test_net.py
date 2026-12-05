"""Downloads check certificates with the system's trust store, and still refuse a certificate it does not know."""

import datetime
import http.server
import ssl
import threading
import urllib.error
import urllib.request

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from ccc_mcp.infra.net import tls_context


def test_the_system_store_is_used_and_verification_stays_on():
    import truststore

    context = tls_context()
    assert isinstance(context, truststore.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname is True


def test_a_certificate_nobody_vouches_for_is_refused(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                   .not_valid_after(now + datetime.timedelta(days=1))
                   .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
                   .sign(key, hashes.SHA256()))
    (tmp_path / "c.pem").write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    (tmp_path / "k.pem").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    serving = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    serving.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")

    class Quiet(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("localhost", 0), Quiet)
    server.socket = serving.wrap_socket(server.socket, server_side=True)
    server.handle_error = lambda *args: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises((urllib.error.URLError, ssl.SSLError, ConnectionError)):
            urllib.request.urlopen(f"https://localhost:{server.server_port}/", timeout=10, context=tls_context())
    finally:
        server.shutdown()
        server.server_close()


def test_a_server_is_told_where_the_certificates_are_only_when_python_finds_none(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from ccc_mcp.infra import net

    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.setattr(net.sys, "platform", "darwin")
    (tmp_path / ".keepme").write_text("", encoding="utf-8")             # all Homebrew's empty folder has
    found = SimpleNamespace(cafile=None, capath=str(tmp_path))
    monkeypatch.setattr(net.ssl, "get_default_verify_paths", lambda: found)
    assert net.certificate_env()["SSL_CERT_FILE"].endswith(".pem")

    (tmp_path / "root.0").write_text("x", encoding="utf-8")
    assert net.certificate_env() == {}

    monkeypatch.setenv("SSL_CERT_FILE", "/company/root.pem")
    assert net.certificate_env() == {"SSL_CERT_FILE": "/company/root.pem"}
