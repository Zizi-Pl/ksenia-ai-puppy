"""
Ksenia's home certificate authority (CA) and the server's HTTPS certificate.

On first run an own certificate authority is created (valid for 10 years), and it signs
a server certificate for the computer's IP addresses, its name and localhost.
The authority has Name Constraints: it can vouch ONLY for addresses
of the home network and this computer's names, so even if somebody stole its key,
they could not use it to forge any real site (a bank, Google etc.).

The server certificate renews itself when the IP address changes or its expiry approaches.
Names the authority does not cover (e.g. after the computer is renamed) are left out –
otherwise the tablet would reject the whole certificate, even when connecting by IP address.
"""

import datetime
import ipaddress
import os
import socket
import subprocess
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from constants import Format
from utils import LOOPBACK_IP, atomic_write, outbound_address

HOME_NETWORKS = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "100.64.0.0/10"]
CA_VALIDITY_DAYS = 3650
SERVER_VALIDITY_DAYS = 397  # the limit Chrome accepts without exceptions
RENEW_BEFORE_DAYS = 30
BACKDATE = datetime.timedelta(days=1)  # in case the tablet's clock runs a little late
ORGANIZATION = "Ksenia"
CA_KEY_FILE, CA_CERT_FILE = "ca.key", "ca.crt"
SERVER_KEY_FILE, SERVER_CERT_FILE = "serwer.key", "serwer.crt"


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def ip_addresses():
    """IPv4 addresses of this computer on the network (without technical ones)."""
    ips = {LOOPBACK_IP}
    try:
        ips.add(outbound_address())
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return _home_only(ips)


def _home_networks():
    return [ipaddress.ip_network(n) for n in HOME_NETWORKS]


def _home_only(ips):
    """Sorted addresses from home networks, which the authority allows (without e.g. 169.254.x.x)."""
    networks = _home_networks()
    return sorted(
        ip for ip in ips if any(ipaddress.ip_address(ip) in network for network in networks)
    )


def computer_name():
    """The computer name in lower case. On macOS we take LocalHostName (the .local network name),
    because gethostname() may return a name given by the router, different in every network."""
    if sys.platform == "darwin":
        try:
            name = subprocess.run(
                ["scutil", "--get", "LocalHostName"],
                capture_output=True,
                text=True,
                timeout=5,
                check=True,
            ).stdout.strip()
            if name:
                return name.lower()
        except (OSError, subprocess.SubprocessError):
            pass
    return socket.gethostname().lower()


def host_names():
    h = computer_name()
    return sorted({h, h + ".local", "localhost"})


def _write(path, data):
    with atomic_write(path) as f:
        f.write(data)


def _key_pem(key):
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )


def _cert_pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def _new_certificate(subject, issuer, public_key, valid_until):
    """The common beginning of the CA certificate and the server certificate."""
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now() - BACKDATE)
        .not_valid_after(valid_until)
    )


def _key_usage(key_cert_sign=False, crl_sign=False):
    """KeyUsage extension: always digital signature, the CA additionally signs certificates and CRLs."""
    return x509.KeyUsage(
        digital_signature=True,
        key_cert_sign=key_cert_sign,
        crl_sign=crl_sign,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        encipher_only=False,
        decipher_only=False,
    )


def create_ca(directory, title_name, hosts):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name(
        [
            x509.NameAttribute(
                NameOID.COMMON_NAME, "Ksenia – domowy urząd certyfikacji (%s)" % title_name
            ),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, ORGANIZATION),
        ]
    )
    constraints = x509.NameConstraints(
        permitted_subtrees=[x509.IPAddress(network) for network in _home_networks()]
        + [x509.DNSName(h) for h in hosts],
        excluded_subtrees=None,
    )
    cert = (
        _new_certificate(
            name, name, key.public_key(), _now() + datetime.timedelta(days=CA_VALIDITY_DAYS)
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_key_usage(key_cert_sign=True, crl_sign=True), critical=True)
        .add_extension(constraints, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write(os.path.join(directory, CA_KEY_FILE), _key_pem(key))
    _write(os.path.join(directory, CA_CERT_FILE), _cert_pem(cert))
    return key, cert


def create_server_certificate(directory, ca_key, ca_cert, ips, hosts):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ksenia – serwer")])
    san = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips] + [
        x509.DNSName(h) for h in hosts
    ]
    valid_until = min(
        _now() + datetime.timedelta(days=SERVER_VALIDITY_DAYS), ca_cert.not_valid_after_utc
    )
    cert = (
        _new_certificate(subject, ca_cert.subject, key.public_key(), valid_until)
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_key_usage(), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    _write(os.path.join(directory, SERVER_KEY_FILE), _key_pem(key))
    # chain: server certificate + CA (the tablet gets both)
    _write(os.path.join(directory, SERVER_CERT_FILE), _cert_pem(cert) + _cert_pem(ca_cert))
    return cert


def _load_cert(path):
    with open(path, "rb") as f:
        return x509.load_pem_x509_certificate(f.read())


def _expiring(cert):
    """Whether the certificate has to be renewed already."""
    return cert.not_valid_after_utc - _now() < datetime.timedelta(days=RENEW_BEFORE_DAYS)


def _covered_by_ca(ca_cert, host):
    """Whether the CA's name constraints allow vouching for this name (itself or as a subdomain)."""
    nc = ca_cert.extensions.get_extension_for_class(x509.NameConstraints).value
    return any(
        host == d or host.endswith("." + d)
        for d in (n.value for n in nc.permitted_subtrees if isinstance(n, x509.DNSName))
    )


def prepare(directory, ips=None, hosts=None):
    """Ensures there is a CA and a current server certificate. Returns a dictionary with paths and information."""
    os.makedirs(directory, exist_ok=True)
    ips = _home_only(ips or ip_addresses())
    hosts = sorted(hosts or host_names())
    p_ca_key, p_ca_crt = os.path.join(directory, CA_KEY_FILE), os.path.join(directory, CA_CERT_FILE)
    p_key, p_crt = (
        os.path.join(directory, SERVER_KEY_FILE),
        os.path.join(directory, SERVER_CERT_FILE),
    )

    new_ca = True
    if os.path.exists(p_ca_key) and os.path.exists(p_ca_crt):
        with open(p_ca_key, "rb") as f:
            ca_key = serialization.load_pem_private_key(f.read(), password=None)
        ca_cert = _load_cert(p_ca_crt)
        new_ca = _expiring(ca_cert)
    if new_ca:
        ca_key, ca_cert = create_ca(directory, socket.gethostname(), hosts)
    hosts = [h for h in hosts if _covered_by_ca(ca_cert, h)]

    renew = new_ca or not (os.path.exists(p_key) and os.path.exists(p_crt))
    if not renew:
        cert = _load_cert(p_crt)
        try:
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            old_ips = {str(a) for a in san.get_values_for_type(x509.IPAddress)}
            old_dns = set(san.get_values_for_type(x509.DNSName))
        except x509.ExtensionNotFound:
            old_ips, old_dns = set(), set()
        renew = (
            not set(ips) <= old_ips
            or not set(hosts) <= old_dns
            or not all(_covered_by_ca(ca_cert, h) for h in old_dns)
            or _expiring(cert)
            or cert.issuer != ca_cert.subject
        )
    if renew:
        all_ips = sorted(set(ips))
        cert = create_server_certificate(directory, ca_key, ca_cert, all_ips, hosts)

    return {
        "cert": p_crt,
        "key": p_key,
        "ca": p_ca_crt,
        "ca_der": ca_cert.public_bytes(serialization.Encoding.DER),
        "fingerprint": ca_cert.fingerprint(hashes.SHA256()).hex(":").upper(),
        "ca_valid_until": ca_cert.not_valid_after_utc.strftime(Format.DATE),
        "ips": ips,
        "hosts": hosts,
        "new_ca": new_ca,
        "renewed": renew,
    }
