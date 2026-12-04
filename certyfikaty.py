# -*- coding: utf-8 -*-
"""
Domowy urząd certyfikacji (CA) Kseni i certyfikat HTTPS serwera.

Przy pierwszym uruchomieniu powstaje własny urząd certyfikacji (ważny 10 lat), a nim
podpisany certyfikat serwera dla adresów IP komputera, jego nazwy i localhost.
Urząd ma ograniczenie nazw (Name Constraints): może poświadczać WYŁĄCZNIE adresy
z sieci domowej i nazwy tego komputera, więc nawet gdyby ktoś wykradł jego klucz,
nie podrobi nim żadnej prawdziwej strony (banku, Google itd.).

Certyfikat serwera odnawia się sam, gdy zmieni się adres IP albo zbliża się koniec ważności.
"""
import datetime
import ipaddress
import os
import socket

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

SIECI_DOMOWE = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "100.64.0.0/10"]
WAZNOSC_CA_DNI = 3650
WAZNOSC_SERWERA_DNI = 397          # limit, który Chrome akceptuje bez wyjątków
ODNOW_PRZED_DNI = 30


def _teraz():
    return datetime.datetime.now(datetime.timezone.utc)


def adresy_ip():
    """Adresy IPv4 tego komputera w sieci (bez adresów technicznych)."""
    ips = {"127.0.0.1"}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    # tylko adresy z sieci domowych, na które pozwala urząd (bez np. 169.254.x.x)
    sieci = [ipaddress.ip_network(n) for n in SIECI_DOMOWE]
    return sorted(ip for ip in ips if any(ipaddress.ip_address(ip) in s for s in sieci))


def nazwy_hosta():
    h = socket.gethostname().lower()
    return sorted({h, h + ".local", "localhost"})


def _zapisz(sciezka, dane):
    tmp = sciezka + ".tmp"
    with open(tmp, "wb") as f:
        f.write(dane)
    os.replace(tmp, sciezka)


def _klucz_pem(klucz):
    return klucz.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


def utworz_ca(katalog, nazwa_komputera, hosty=None):
    klucz = ec.generate_private_key(ec.SECP256R1())
    nazwa = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "Ksenia – domowy urząd certyfikacji (%s)" % nazwa_komputera),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Ksenia"),
    ])
    hosty = sorted(set(hosty or nazwy_hosta()))
    ograniczenia = x509.NameConstraints(
        permitted_subtrees=[x509.IPAddress(ipaddress.ip_network(n)) for n in SIECI_DOMOWE] +
                           [x509.DNSName(h) for h in hosty],
        excluded_subtrees=None)
    teraz = _teraz()
    cert = (x509.CertificateBuilder()
            .subject_name(nazwa).issuer_name(nazwa)
            .public_key(klucz.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(teraz - datetime.timedelta(days=1))
            .not_valid_after(teraz + datetime.timedelta(days=WAZNOSC_CA_DNI))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                         content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False,
                                         encipher_only=False, decipher_only=False), critical=True)
            .add_extension(ograniczenia, critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(klucz.public_key()), critical=False)
            .sign(klucz, hashes.SHA256()))
    _zapisz(os.path.join(katalog, "ca.key"), _klucz_pem(klucz))
    _zapisz(os.path.join(katalog, "ca.crt"), cert.public_bytes(serialization.Encoding.PEM))
    return klucz, cert


def utworz_certyfikat_serwera(katalog, ca_klucz, ca_cert, ips, hosty):
    klucz = ec.generate_private_key(ec.SECP256R1())
    teraz = _teraz()
    san = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips] + [x509.DNSName(h) for h in hosty]
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ksenia – serwer")]))
            .issuer_name(ca_cert.subject)
            .public_key(klucz.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(teraz - datetime.timedelta(days=1))
            .not_valid_after(min(teraz + datetime.timedelta(days=WAZNOSC_SERWERA_DNI),
                                 ca_cert.not_valid_after_utc))
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, key_cert_sign=False,
                                         crl_sign=False, content_commitment=False, data_encipherment=False,
                                         key_agreement=False, encipher_only=False, decipher_only=False),
                           critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(klucz.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_klucz.public_key()),
                           critical=False)
            .sign(ca_klucz, hashes.SHA256()))
    _zapisz(os.path.join(katalog, "serwer.key"), _klucz_pem(klucz))
    # łańcuch: certyfikat serwera + urząd (tablet dostaje oba)
    _zapisz(os.path.join(katalog, "serwer.crt"), cert.public_bytes(serialization.Encoding.PEM) +
            ca_cert.public_bytes(serialization.Encoding.PEM))
    return cert


def _wczytaj_cert(sciezka):
    with open(sciezka, "rb") as f:
        return x509.load_pem_x509_certificate(f.read())


def _ograniczenia(ca_cert):
    try:
        return ca_cert.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees or []
    except x509.ExtensionNotFound:
        return None                    # urząd bez ograniczeń – wszystko dozwolone


def _nazwa_dozwolona(ca_cert, nazwa):
    dozwolone = _ograniczenia(ca_cert)
    if dozwolone is None:
        return True
    nazwy = [d.value.lower() for d in dozwolone if isinstance(d, x509.DNSName)]
    nazwa = nazwa.lower()
    return any(nazwa == d or nazwa.endswith("." + d) for d in nazwy)


def _ip_dozwolony(ca_cert, ip):
    dozwolone = _ograniczenia(ca_cert)
    if dozwolone is None:
        return True
    a = ipaddress.ip_address(ip)
    return any(a in d.value for d in dozwolone if isinstance(d, x509.IPAddress))


def przygotuj(katalog, ips=None, hosty=None):
    """Zapewnia urząd i aktualny certyfikat serwera. Zwraca słownik ze ścieżkami i informacjami."""
    os.makedirs(katalog, exist_ok=True)
    sieci = [ipaddress.ip_network(n) for n in SIECI_DOMOWE]
    ips = sorted(ip for ip in (ips or adresy_ip()) if any(ipaddress.ip_address(ip) in s for s in sieci))
    hosty = sorted(hosty or nazwy_hosta())
    p_ca_key, p_ca_crt = os.path.join(katalog, "ca.key"), os.path.join(katalog, "ca.crt")
    p_key, p_crt = os.path.join(katalog, "serwer.key"), os.path.join(katalog, "serwer.crt")

    nowy_ca = False
    if os.path.exists(p_ca_key) and os.path.exists(p_ca_crt):
        with open(p_ca_key, "rb") as f:
            ca_klucz = serialization.load_pem_private_key(f.read(), password=None)
        ca_cert = _wczytaj_cert(p_ca_crt)
        if ca_cert.not_valid_after_utc - _teraz() < datetime.timedelta(days=ODNOW_PRZED_DNI):
            ca_klucz, ca_cert = utworz_ca(katalog, socket.gethostname(), hosty)
            nowy_ca = True
    else:
        ca_klucz, ca_cert = utworz_ca(katalog, socket.gethostname(), hosty)
        nowy_ca = True

    # Folder „dane” mógł zostać skopiowany z innego komputera: urząd pozwala tylko na nazwy tamtego
    # komputera. Nazwy spoza listy urzędu unieważniłyby cały certyfikat („permitted subtree violation”),
    # więc zostawiamy tylko dozwolone – tablet i tak łączy się po adresie IP.
    hosty = [h for h in hosty if _nazwa_dozwolona(ca_cert, h)]
    ips = [ip for ip in ips if _ip_dozwolony(ca_cert, ip)]

    odnow = nowy_ca or not (os.path.exists(p_key) and os.path.exists(p_crt))
    if not odnow:
        cert = _wczytaj_cert(p_crt)
        try:
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            stare_ip = {str(a) for a in san.get_values_for_type(x509.IPAddress)}
            stare_dns = set(san.get_values_for_type(x509.DNSName))
        except x509.ExtensionNotFound:
            stare_ip, stare_dns = set(), set()
        odnow = (not set(ips) <= stare_ip or set(hosty) != stare_dns
                 or not all(_ip_dozwolony(ca_cert, ip) for ip in stare_ip)
                 or cert.not_valid_after_utc - _teraz() < datetime.timedelta(days=ODNOW_PRZED_DNI)
                 or cert.issuer != ca_cert.subject)
    if odnow:
        wszystkie_ip = sorted(set(ips))
        cert = utworz_certyfikat_serwera(katalog, ca_klucz, ca_cert, wszystkie_ip, hosty)

    return {
        "cert": p_crt, "klucz": p_key, "ca": p_ca_crt,
        "ca_der": ca_cert.public_bytes(serialization.Encoding.DER),
        "odcisk": ca_cert.fingerprint(hashes.SHA256()).hex(":").upper(),
        "ca_wazny_do": ca_cert.not_valid_after_utc.strftime("%Y-%m-%d"),
        "ips": ips, "hosty": hosty, "nowy_ca": nowy_ca, "odnowiony": odnow,
    }
