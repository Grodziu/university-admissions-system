"""Discover team servers and pair with their private HTTPS CA."""
from base64 import b32encode
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hmac
from http.client import HTTPSConnection, HTTPException
import ipaddress
import json
import logging
import os
from pathlib import Path
import secrets
import socket
import ssl
from tempfile import NamedTemporaryFile
from threading import Event, Thread
from time import monotonic
from urllib.parse import urlsplit
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
from admissions.version import INSTITUTION_ID
from portable import DATA


TEAM_PORT = 58443
DISCOVERY_PORT = int(os.environ.get('PK_DISCOVERY_PORT', 58444))
DISCOVERY_PREFIX = f'rekrutacja-lan/1 {INSTITUTION_ID} '.encode('ascii')
DISCOVERY_LENGTH = len(DISCOVERY_PREFIX) + 16 + 6


def addresses():
    names = {'localhost', '127.0.0.1', socket.gethostname()}
    try:
        names.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return sorted(names)


def prepare_tls(hosts=None):
    hosts = sorted(set(hosts or addresses()))
    folder = DATA / 'tls'
    folder.mkdir(parents=True, exist_ok=True)
    ca_key_path, ca_path = folder / 'ca-key.pem', folder / 'ca.pem'
    now = datetime.now(timezone.utc)
    if ca_path.exists():
        ca = x509.load_pem_x509_certificate(ca_path.read_bytes())
        key = serialization.load_pem_private_key(ca_key_path.read_bytes(), None)
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        ca = None
    if ca is None or not any(isinstance(e.value, x509.SubjectKeyIdentifier) for e in ca.extensions):
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Rekrutacja PK — prywatny serwer projektu')])
        ca = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
              .not_valid_after(now + timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
              .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), False)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), True)
              .sign(key, hashes.SHA256()))
        ca_key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sans = []
    for host in hosts:
        try:
            sans.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            sans.append(x509.DNSName(host))
    leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, socket.gethostname())]))
            .issuer_name(ca.subject).public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()), False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), False)
            .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, False, False), True)
            .add_extension(x509.SubjectAlternativeName(sans), False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(key, hashes.SHA256()))
    (folder / 'server.pem').write_bytes(leaf.public_bytes(serialization.Encoding.PEM) + ca_path.read_bytes())
    (folder / 'server-key.pem').write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return folder


def connection_profile(host, port):
    pem = (DATA / 'tls/ca.pem').read_text('ascii')
    cert = x509.load_pem_x509_certificate(pem.encode('ascii'))
    return {'format': 'rekrutacja-pk-connection-v1', 'url': f'https://{host}:{int(port)}',
            'server_name': socket.gethostname(), 'ca_pem': pem,
            'fingerprint': cert.fingerprint(hashes.SHA256()).hex()}


def import_profile(path):
    value, cert = read_profile(path)
    return save_profile(value, cert)


def read_profile(path):
    path = Path(path)
    if path.stat().st_size > 65536:
        raise ValueError('Plik połączenia jest zbyt duży.')
    value = json.loads(path.read_text('utf-8-sig'))
    if not isinstance(value, dict) or not all(isinstance(value.get(k), str) for k in ('url', 'ca_pem', 'fingerprint')):
        raise ValueError('Plik połączenia ma niekompletne dane.')
    url = urlsplit(value['url'])
    if (value.get('format') != 'rekrutacja-pk-connection-v1' or url.scheme != 'https' or not url.hostname
            or url.username or url.password or url.path not in ['', '/'] or url.query or url.fragment):
        raise ValueError('Niepoprawny plik połączenia HTTPS.')
    # Validate port and trust exactly the public certificate supplied by the host.
    port = url.port if url.port is not None else 443
    if not 1 <= port <= 65535:
        raise ValueError('Niepoprawny port serwera.')
    cert = x509.load_pem_x509_certificate(value['ca_pem'].encode('ascii'))
    constraints = next((ext.value for ext in cert.extensions if isinstance(ext.value, x509.BasicConstraints)), None)
    if constraints is None or not constraints.ca:
        raise ValueError('Plik nie zawiera certyfikatu urzędu serwera.')
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    if value.get('fingerprint') != fingerprint:
        raise ValueError('Odcisk certyfikatu nie zgadza się z plikiem połączenia.')
    value = {'format': value['format'], 'url': value['url'].rstrip('/'), 'ca_pem': value['ca_pem'],
             'fingerprint': fingerprint, 'institution': value.get('institution')}
    return value, cert


def save_profile(value, cert):
    folder = DATA / 'client'
    folder.mkdir(parents=True, exist_ok=True)
    trust = folder / (value['fingerprint'] + '.pem')
    for path, content in ((trust, cert.public_bytes(serialization.Encoding.PEM)),
                          (folder / 'connection.json', json.dumps(value, indent=2).encode('utf-8'))):
        with NamedTemporaryFile(dir=folder, suffix='.tmp', delete=False) as stream:
            pending = Path(stream.name)
            stream.write(content)
        try:
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    return value['url'] + '/api', str(trust), value


@contextmanager
def advertise_team_server(bind, api_port):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        try:
            listener.bind((bind, DISCOVERY_PORT))
        except OSError as error:
            logging.warning('Wykrywanie serwera jest niedostępne. Dostęp przez adres HTTPS działa dalej: %s', error)
            yield
            return
        listener.settimeout(.25)
        stop = Event()
        advertised_port = f'{api_port:05d}'.encode('ascii')

        def respond():
            while not stop.is_set():
                try:
                    packet, peer = listener.recvfrom(65535)
                    # The reply is at most as long as the query and contains only a public port.
                    if (len(packet) == DISCOVERY_LENGTH and packet.startswith(DISCOVERY_PREFIX)
                            and packet.endswith(b' 00000')):
                        listener.sendto(packet[:-5] + advertised_port, peer)
                except TimeoutError:
                    pass
                except OSError:
                    if not stop.is_set():
                        logging.warning('Przerwano wykrywanie serwera. Dostęp przez adres HTTPS pozostaje dostępny.')
                    return

        thread = Thread(target=respond, name='lan-discovery', daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


def discover_team_servers(target='255.255.255.255', timeout=1.2):
    probe = DISCOVERY_PREFIX + secrets.token_hex(8).encode('ascii') + b' '
    found = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        client.sendto(probe + b'00000', (target, DISCOVERY_PORT))
        deadline = monotonic() + timeout
        while (remaining := deadline - monotonic()) > 0:
            client.settimeout(remaining)
            try:
                reply, peer = client.recvfrom(65535)
            except TimeoutError:
                break
            if (peer[1] == DISCOVERY_PORT and len(reply) == DISCOVERY_LENGTH
                    and reply.startswith(probe) and reply[-5:].isdigit()):
                port = int(reply[-5:])
                if 1 <= port <= 65535:
                    found.add((peer[0], port))
    return sorted(found)


def _certificate_code(cert):
    return b32encode(cert.fingerprint(hashes.SHA256())[:10]).decode('ascii')


def team_pairing_code():
    code = _certificate_code(x509.load_pem_x509_certificate((DATA / 'tls/ca.pem').read_bytes()))
    return '-'.join(code[i:i + 4] for i in range(0, len(code), 4))


def parse_team_address(value):
    value = value.strip()
    try:
        parsed = urlsplit(value if value.startswith('https://') else 'https://' + value)
        if parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
            raise ValueError
        host = ipaddress.IPv4Address(parsed.hostname)
        port = TEAM_PORT if parsed.port is None else parsed.port
        if host.is_unspecified or host.is_multicast or int(host) == 0xffffffff or not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError('Wpisz adres IPv4 serwera, np. 192.168.1.20 lub 192.168.1.20:58443.') from None
    return str(host), port


def _public_ca(host, port):
    if not hasattr(ssl.SSLSocket, 'get_unverified_chain'):
        raise ValueError('Parowanie kodem wymaga Pythona 3.13. Możesz użyć pakietu Windows lub importu pliku.')
    # This handshake retrieves certificates only. Application requests use the verified context below.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=3) as raw:
        with context.wrap_socket(raw, server_hostname=host) as connection:
            chain = connection.get_unverified_chain()
    if len(chain) < 2:
        raise ValueError('Serwer nie udostępnia certyfikatu do parowania. Uruchom aktualny serwer dla zespołu.')
    return x509.load_der_x509_certificate(chain[-1])


def _verify_team_server(host, port, cert):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=cert.public_bytes(serialization.Encoding.PEM).decode('ascii'))
    connection = HTTPSConnection(host, port, context=context, timeout=3)
    try:
        connection.request('GET', '/api/health')
        with connection.getresponse() as response:
            result = json.loads(response.read(4096)) if response.status == 200 else {}
    finally:
        connection.close()
    if not isinstance(result, dict) or result.get('institution') != INSTITUTION_ID:
        raise ValueError('Ten serwer nie należy do tej uczelni lub wymaga aktualizacji.')
    if not result.get('ready'):
        raise ValueError('Serwer nadal przygotowuje dane. Spróbuj ponownie za chwilę.')


def connect_team_server(host, port, pairing_code=''):
    code = ''.join(pairing_code.upper().replace('-', '').split())
    try:
        if code:
            if len(code) != 16 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567' for c in code):
                raise ValueError('Wpisz 16 znaków kodu widocznego w panelu serwera.')
            cert = _public_ca(host, port)
            if not hmac.compare_digest(code, _certificate_code(cert)):
                raise ValueError('Kod nie pasuje do tego serwera. Sprawdź adres i kod na laptopie serwera.')
        else:
            try:
                saved, cert = read_profile(DATA / 'client/connection.json')
                if saved['institution'] != INSTITUTION_ID:
                    raise ValueError
            except (OSError, ValueError):
                raise ValueError('Przy pierwszym połączeniu wpisz kod z panelu serwera.') from None
        _verify_team_server(host, port, cert)
    except ssl.SSLError:
        raise ValueError('Nie udało się potwierdzić certyfikatu. Sprawdź adres, kod i datę obu komputerów.') from None
    except (OSError, HTTPException):
        raise ValueError('Brak odpowiedzi. Sprawdź adres, wspólną sieć i czy serwer dla zespołu działa.') from None
    value = {'format': 'rekrutacja-pk-connection-v1', 'url': f'https://{host}:{port}',
             'ca_pem': cert.public_bytes(serialization.Encoding.PEM).decode('ascii'),
             'fingerprint': cert.fingerprint(hashes.SHA256()).hex(), 'institution': INSTITUTION_ID}
    return save_profile(value, cert)


def reconnect_team_server():
    try:
        value, _ = read_profile(DATA / 'client/connection.json')
        if value['institution'] == INSTITUTION_ID:
            return connect_team_server(*parse_team_address(value['url']))
    except (OSError, ValueError):
        pass
    return None


def serve_https(port, bind='0.0.0.0', *, port_file=None):
    from portable import environment, report_bound_port
    from cheroot import wsgi
    from cheroot.ssl.builtin import BuiltinSSLAdapter
    hosts = addresses()
    folder = prepare_tls(hosts)
    os.environ['PK_SERVER_HOSTS'] = ','.join(hosts)
    environment()
    import django
    django.setup()
    from django.core.wsgi import get_wsgi_application
    from admissions.mailing import email_dispatcher
    server = wsgi.Server((bind, port), get_wsgi_application(), numthreads=12, request_queue_size=64, timeout=30)
    adapter = BuiltinSSLAdapter(str(folder/'server.pem'), str(folder/'server-key.pem'))
    adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
    server.ssl_adapter = adapter
    server.max_request_body_size = 12 * 1024 * 1024
    with email_dispatcher():
        try:
            try:
                server.prepare()
            except OSError:
                # Cheroot closes a failed listener and clears its socket. For the
                # GUI launcher, retry on a port assigned directly by the OS.
                if port_file is None or not port or server.socket is not None:
                    raise
                server.bind_addr = (bind, 0)
                server.prepare()
            with advertise_team_server(bind, server.bind_addr[1]):
                report_bound_port(port_file, server.bind_addr[1])
                server.serve()
        finally:
            server.stop()
