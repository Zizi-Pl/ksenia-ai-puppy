# Ksenia – serwer

Jeden plik `Ksenia.exe`. Strona Kseni dla tabletu, głosy z chmury (Azure, ElevenLabs), historia wypowiedzi i ustawienia rodzica. Nic poza exe nie trzeba instalować.

## Zbudowanie exe (raz)

1. Na komputerze z Windows potrzebny jest Python (python.org, przy instalacji zaznacz „Add to PATH”).
2. Uruchom `zbuduj.bat`.
3. Powstanie folder `Ksenia` z plikiem `Ksenia.exe`. Ten folder możesz przenieść gdziekolwiek.

## Uruchomienie

1. Uruchom `Ksenia.exe`. W oknie pojawi się adres, np. `http://192.168.1.20:8765`.
2. Za pierwszym razem Windows zapyta o zaporę – zezwól na **sieci prywatne**.
3. Na tablecie (w tej samej sieci Wi-Fi) otwórz ten adres w Chrome.
   Wskazówka: w menu Chrome „Dodaj do ekranu głównego” – Ksenia będzie miała własną ikonkę.

Bez kluczy Ksenia mówi głosem tabletu, a z kluczami – głosami z chmury.

## Klucz Azure (polskie głosy Zofia, Agnieszka, Marek)

1. Załóż konto na portal.azure.com.
2. Utwórz zasób **Speech** (Usługi mowy), wybierz region (np. West Europe) i bezpłatny plan, jeśli jest dostępny.
3. W zasobie otwórz **Klucze i punkt końcowy**, skopiuj **Klucz 1** i nazwę regionu (np. `westeurope`).
4. Wpisz je na stronie `http://ADRES:8765/ustawienia` i zapisz.

## Klucz ElevenLabs (głosy postaci, bardziej „bajkowe”)

1. Załóż konto na elevenlabs.io.
2. W ustawieniach profilu utwórz **API key** i wklej go na stronie ustawień.
3. Głosy z Twojej biblioteki ElevenLabs pojawią się na liście w Kseni (mówią po polsku dzięki modelowi wielojęzycznemu).

## Co gdzie jest

Obok exe tworzy się folder `dane`:

- `ustawienia.json` – klucze, PIN rodzica, port, domyślny głos,
- `ksenia.db` – historia wypowiedzi (podgląd na stronie ustawień),
- `cache_glosu` – zapisane nagrania; te same zdania nie są pobierane drugi raz, co oszczędza limit usługi.

Jeśli obok exe położysz folder `www` z własnym `ksenia.html`, serwer użyje go zamiast wbudowanego – można poprawiać stronę bez przebudowy exe.

## PIN rodzica

Na stronie ustawień możesz ustawić PIN. Bez niego nie da się zmienić kluczy ani zobaczyć historii.

## Dalej

Mikrofon i aparat w przeglądarce tabletu wymagają połączenia HTTPS – dojdzie to razem z rozmową z Claude.
