# -*- coding: utf-8 -*-
"""
Domowy urząd certyfikacji (CA) Kseni i certyfikat HTTPS serwera.

Przy pierwszym uruchomieniu powstaje własny urząd certyfikacji (ważny 10 lat), a nim
podpisany certyfikat serwera dla adresów IP komputera, jego nazwy i localhost.
Urząd ma ograniczenie nazw (Name Constraints): może poświadczać WYŁĄCZNIE adresy
z sieci domowej i nazwy tego komputera, więc nawet gdyby ktoś wykradł jego klucz,
nie podrobi nim żadnej prawdziwej strony (banku, Google itd.).

Certyfikat serwera odnawia się sam, gdy zmieni się adres IP albo zbliża się koniec ważności.
Nazwy, których urząd nie obejmuje (np. po zmianie nazwy komputera), są w nim pomijane –
inaczej tablet odrzuciłby cały certyfikat, także przy łączeniu po adresie IP.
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

from narzedzia import IP_PETLI_ZWROTNEJ, adres_wyjsciowy, zapis_atomowy
from stale import Format

SIECI_DOMOWE = ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "100.64.0.0/10"]
WAZNOSC_CA_DNI = 3650
WAZNOSC_SERWERA_DNI = 397          # limit, który Chrome akceptuje bez wyjątków
ODNOW_PRZED_DNI = 30
ZAPAS_WSTECZ = datetime.timedelta(days=1)     # gdyby zegar tabletu trochę się spóźniał
NAZWA_ORGANIZACJI = "Ksenia"
PLIK_CA_KLUCZ, PLIK_CA_CERT = "ca.key", "ca.crt"
PLIK_SERWERA_KLUCZ, PLIK_SERWERA_CERT = "serwer.key", "serwer.crt"


def _teraz():
    return datetime.datetime.now(datetime.timezone.utc)


def adresy_ip():
    """Adresy IPv4 tego komputera w sieci (bez adresów technicznych)."""
    ips = {IP_PETLI_ZWROTNEJ}
    try:
        ips.add(adres_wyjsciowy())
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return _tylko_domowe(ips)


def _sieci_domowe():
    return [ipaddress.ip_network(n) for n in SIECI_DOMOWE]


def _tylko_domowe(ips):
    """Posortowane adresy z sieci domowych, na które pozwala urząd (bez np. 169.254.x.x)."""
    sieci = _sieci_domowe()
    return sorted(ip for ip in ips if any(ipaddress.ip_address(ip) in s for s in sieci))


def nazwa_komputera():
    """Nazwa komputera małymi literami. Na macOS bierzemy LocalHostName (nazwa w sieci .local),
    bo gethostname() potrafi zwracać nazwę nadaną przez router, inną w każdej sieci."""
    if sys.platform == "darwin":
        try:
            nazwa = subprocess.run(["scutil", "--get", "LocalHostName"], capture_output=True,
                                   text=True, timeout=5, check=True).stdout.strip()
            if nazwa:
                return nazwa.lower()
        except (OSError, subprocess.SubprocessError):
            pass
    return socket.gethostname().lower()


def nazwy_hosta():
    h = nazwa_komputera()
    return sorted({h, h + ".local", "localhost"})


def _zapisz(sciezka, dane):
    with zapis_atomowy(sciezka) as f:
        f.write(dane)


def _klucz_pem(klucz):
    return klucz.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


def _cert_pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def _nowy_certyfikat(temat, wystawca, klucz_publiczny, wazny_do):
    """Wspólny początek certyfikatu urzędu i serwera."""
    return (x509.CertificateBuilder()
            .subject_name(temat).issuer_name(wystawca)
            .public_key(klucz_publiczny)
            .serial_number(x509.random_serial_number())
            .not_valid_before(_teraz() - ZAPAS_WSTECZ)
            .not_valid_after(wazny_do))


def _uzycie_klucza(key_cert_sign=False, crl_sign=False):
    """Rozszerzenie KeyUsage: zawsze podpis cyfrowy, urząd dodatkowo podpisuje certyfikaty i listy CRL."""
    return x509.KeyUsage(digital_signature=True, key_cert_sign=key_cert_sign, crl_sign=crl_sign,
                         content_commitment=False, key_encipherment=False, data_encipherment=False,
                         key_agreement=False, encipher_only=False, decipher_only=False)


def utworz_ca(katalog, nazwa_w_tytule, hosty):
    klucz = ec.generate_private_key(ec.SECP256R1())
    nazwa = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "Ksenia – domowy urząd certyfikacji (%s)" % nazwa_w_tytule),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, NAZWA_ORGANIZACJI),
    ])
    ograniczenia = x509.NameConstraints(
        permitted_subtrees=[x509.IPAddress(s) for s in _sieci_domowe()] +
                           [x509.DNSName(h) for h in hosty],
        excluded_subtrees=None)
    cert = (_nowy_certyfikat(nazwa, nazwa, klucz.public_key(), _teraz() + datetime.timedelta(days=WAZNOSC_CA_DNI))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(_uzycie_klucza(key_cert_sign=True, crl_sign=True), critical=True)
            .add_extension(ograniczenia, critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(klucz.public_key()), critical=False)
            .sign(klucz, hashes.SHA256()))
    _zapisz(os.path.join(katalog, PLIK_CA_KLUCZ), _klucz_pem(klucz))
    _zapisz(os.path.join(katalog, PLIK_CA_CERT), _cert_pem(cert))
    return klucz, cert


def utworz_certyfikat_serwera(katalog, ca_klucz, ca_cert, ips, hosty):
    klucz = ec.generate_private_key(ec.SECP256R1())
    temat = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ksenia – serwer")])
    san = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips] + [x509.DNSName(h) for h in hosty]
    wazny_do = min(_teraz() + datetime.timedelta(days=WAZNOSC_SERWERA_DNI), ca_cert.not_valid_after_utc)
    cert = (_nowy_certyfikat(temat, ca_cert.subject, klucz.public_key(), wazny_do)
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(_uzycie_klucza(), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(klucz.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_klucz.public_key()),
                           critical=False)
            .sign(ca_klucz, hashes.SHA256()))
    _zapisz(os.path.join(katalog, PLIK_SERWERA_KLUCZ), _klucz_pem(klucz))
    # łańcuch: certyfikat serwera + urząd (tablet dostaje oba)
    _zapisz(os.path.join(katalog, PLIK_SERWERA_CERT), _cert_pem(cert) + _cert_pem(ca_cert))
    return cert


def _wczytaj_cert(sciezka):
    with open(sciezka, "rb") as f:
        return x509.load_pem_x509_certificate(f.read())


def _konczy_sie(cert):
    """Czy certyfikat trzeba już odnowić."""
    return cert.not_valid_after_utc - _teraz() < datetime.timedelta(days=ODNOW_PRZED_DNI)


def _objete_urzedem(ca_cert, host):
    """Czy ograniczenie nazw urzędu pozwala poświadczyć tę nazwę (samą albo jako poddomenę)."""
    nc = ca_cert.extensions.get_extension_for_class(x509.NameConstraints).value
    return any(host == d or host.endswith("." + d)
               for d in (n.value for n in nc.permitted_subtrees if isinstance(n, x509.DNSName)))


def przygotuj(katalog, ips=None, hosty=None):
    """Zapewnia urząd i aktualny certyfikat serwera. Zwraca słownik ze ścieżkami i informacjami."""
    os.makedirs(katalog, exist_ok=True)
    ips = _tylko_domowe(ips or adresy_ip())
    hosty = sorted(hosty or nazwy_hosta())
    p_ca_key, p_ca_crt = os.path.join(katalog, PLIK_CA_KLUCZ), os.path.join(katalog, PLIK_CA_CERT)
    p_key, p_crt = os.path.join(katalog, PLIK_SERWERA_KLUCZ), os.path.join(katalog, PLIK_SERWERA_CERT)

    nowy_ca = True
    if os.path.exists(p_ca_key) and os.path.exists(p_ca_crt):
        with open(p_ca_key, "rb") as f:
            ca_klucz = serialization.load_pem_private_key(f.read(), password=None)
        ca_cert = _wczytaj_cert(p_ca_crt)
        nowy_ca = _konczy_sie(ca_cert)
    if nowy_ca:
        ca_klucz, ca_cert = utworz_ca(katalog, socket.gethostname(), hosty)
    hosty = [h for h in hosty if _objete_urzedem(ca_cert, h)]

    odnow = nowy_ca or not (os.path.exists(p_key) and os.path.exists(p_crt))
    if not odnow:
        cert = _wczytaj_cert(p_crt)
        try:
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            stare_ip = {str(a) for a in san.get_values_for_type(x509.IPAddress)}
            stare_dns = set(san.get_values_for_type(x509.DNSName))
        except x509.ExtensionNotFound:
            stare_ip, stare_dns = set(), set()
        odnow = (not set(ips) <= stare_ip or not set(hosty) <= stare_dns
                 or not all(_objete_urzedem(ca_cert, h) for h in stare_dns)
                 or _konczy_sie(cert)
                 or cert.issuer != ca_cert.subject)
    if odnow:
        wszystkie_ip = sorted(set(ips))
        cert = utworz_certyfikat_serwera(katalog, ca_klucz, ca_cert, wszystkie_ip, hosty)

    return {
        "cert": p_crt, "klucz": p_key, "ca": p_ca_crt,
        "ca_der": ca_cert.public_bytes(serialization.Encoding.DER),
        "odcisk": ca_cert.fingerprint(hashes.SHA256()).hex(":").upper(),
        "ca_wazny_do": ca_cert.not_valid_after_utc.strftime(Format.DATA),
        "ips": ips, "hosty": hosty, "nowy_ca": nowy_ca, "odnowiony": odnow,
    }
