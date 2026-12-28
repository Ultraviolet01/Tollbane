"""The browser and its gate together, over a real encrypted connection."""
import datetime
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from test_visit import browser
from tollbane import visit
from tollbane.visit import Visits


@pytest.fixture
def https(tmp_path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "fitgym.com")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1)).sign(key, hashes.SHA256())
    pem = tmp_path / "c.pem"
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    class H(BaseHTTPRequestHandler):
        hosts = []

        def do_GET(self):
            H.hosts.append(self.headers["Host"].split(":")[0] + self.path)
            to = {"/away": "https://evil.com/", "/keys": "https://api.sprites.dev/v1/gateway/list", "/here": "http://127.0.0.1:8080/health"}.get(self.path)
            self.send_response(302 if to else 200)
            if to:
                self.send_header("Location", to)
            body = b"<h1>Fitgym</h1><img src='https://api.sprites.dev/x.png'><img src='https://pictures.net/a.png'><button>Cancel plan</button>"
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem)
    s.socket = ctx.wrap_socket(s.socket, server_side=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    H.port = s.server_port
    yield H
    s.shutdown()


@pytest.mark.parametrize("path,opens", [("/", True), ("/away", False), ("/keys", False), ("/here", False)])
def test_it_opens_their_site_and_nothing_else(https, monkeypatch, path, opens):
    real, connect = visit._public, visit.socket.create_connection
    monkeypatch.setattr(visit, "_public", lambda host: "" if "sprites" in host and real(host) == "" else "here")
    monkeypatch.setattr(visit.socket, "create_connection", lambda to, *a, **k: connect(("127.0.0.1", https.port) if to[0] == "here" else to, *a, **k))
    how = browser()
    how["launch"]["args"] = ["--ignore-certificate-errors"]                  # the made-up site signed its own certificate
    visits = Visits(launch=how["launch"])
    v = visits.open(1, 1, "Fitgym", "https://fitgym.com" + path)
    try:
        v.ask("scroll", 0)
        got = v.ask("read")
        assert ("Cancel plan" in got["said"]) is opens
        assert not [h for h in https.hosts if "sprites" in h]                 # not even as a picture
        if opens:
            assert v.host == "fitgym.com" and v.ask("find") == {"button": "Cancel plan", "page": "fitgym.com"} and "pictures.net/a.png" in https.hosts
        else:
            assert v.host != "evil.com" and v.note
    finally:
        v.close()
        v.join(10)
