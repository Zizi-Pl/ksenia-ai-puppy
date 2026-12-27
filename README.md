# 🐾 Ksenia – wirtualny piesek-asystent AI dla dziecka

<p align="center"><img src="www/icon-512.png" alt="Ksenia" width="180"></p>

**Ksenia** to animowany, kręcony piesek (maltipoo), z którym dziecko w wieku około 9 lat rozmawia na tablecie. Odpowiada głosem, pokazuje emocje, gra z dzieckiem w gry matematyczne i słowne, a przy okazji uczy, **czym jest sztuczna inteligencja i jak z niej mądrze korzystać**: AI może się mylić, warto sprawdzać informacje, nie podaje się jej danych o sobie, a o trudnych sprawach rozmawia się z rodzicem.

Mózgiem Kseni jest model językowy **Claude** (Anthropic). Całość działa w domu: komputer z Windows jest serwerem, a tablet z Androidem tylko wyświetla stronę w Chrome. **Klucze do usług AI są wyłącznie na komputerze rodzica**, tablet nigdy ich nie dostaje.

## Co potrafi

| | |
|---|---|
| 💬 **Rozmowa** | Krótkie, proste odpowiedzi czytane na głos, pytania zwrotne zamiast gotowych rozwiązań, uczciwe „nie wiem”. Nie pyta o dane osobowe, w trudnych tematach odsyła do rodzica. |
| 🎤 **Mówienie** | Duży przycisk „Przytrzymaj i mów” (rozpoznawanie mowy w Chrome albo Azure). „Żywa rozmowa”: po pytaniu Ksenia sama nasłuchuje odpowiedzi i nadstawia uszy. |
| 📷 **Zdjęcia** | „Co to jest?” – aparat tabletu, zdjęcie zmniejszone na tablecie i opisane przez Claude. Ksenia najpierw pyta: „A jak myślisz?”. |
| 🎲 **Gry** | Zagadki, quiz o AI, prawda czy fałsz, wspólne wymyślanie historii, matematyka, tabliczka mnożenia, angielskie słówka, rymy hip-hop, ciekawostki. |
| 🐶 **Emocje i animacje** | Podskakuje z radości, przechyla głowę, gdy myśli, opuszcza uszy, gdy smutno; zbiera kosteczki 🦴 za dobre odpowiedzi; na przerwę „idzie na spacer” i znika w oddali, a potem wraca. |
| ⏰ **Limity rodzica** | Godziny dostępności, dzienny limit wiadomości, maksymalny czas zabawy bez przerwy i długość przerwy, ręczne wstrzymanie albo dodatkowe minuty. |
| 👨‍👩‍👧 **Panel rodzica** | Za PIN-em: rozmowy z podziałem na dni ze zdjęciami, eksport do pliku HTML, zużycie (znaki TTS, tokeny Claude, szacowany koszt), wszystkie klucze i ustawienia. |
| 🖥️ **Ikonka w zasobniku** | Serwer działa bez okna konsoli: ikonka obok zegara z panelem rodzica, kodem QR dla tabletu, przerwą dla dziecka i autostartem. |

## Jak to działa

```
 ┌───────────── Tablet (Android, Chrome) ─────────────┐        ┌──────── Komputer z Windows ─────────┐
 │  ksenia.html: piesek w SVG + animacje              │ https  │  Ksenia.exe (Python, jeden plik)    │
 │  mikrofon, aparat, dymek, gry, kosteczki   ───────────────▶ │  • serwer HTTP/HTTPS                │──▶ Claude API (rozmowa, zdjęcia)
 │  odtwarza nagranie i rusza pyszczkiem      ◀─────────────── │  • limity, sesje, historia (SQLite)  │──▶ Azure / ElevenLabs (głos)
 └────────────────────────────────────────────────────┘        │  • panel rodzica, ikonka w zasobniku │
                                                                └─────────────────────────────────────┘
```

1. Dziecko mówi albo pisze; tablet wysyła tekst (i ewentualnie zmniejszone zdjęcie) do serwera.
2. Serwer sprawdza limity, dokleja kilka ostatnich wiadomości rozmowy i wysyła je do Claude z promptem systemowym Kseni i instrukcjami rodzica.
3. Claude zwraca odpowiedź w ustalonym formacie JSON: tekst, emocję, czy należy się kosteczka i czy Ksenia czeka na odpowiedź.
4. Tablet pokazuje emocję, prosi serwer o nagranie głosu (Azure/ElevenLabs, z pamięcią podręczną) i odtwarza je, a pyszczek rusza się w rytm głośności. Gdy Ksenia zadała pytanie, mikrofon sam słucha odpowiedzi.

**HTTPS w domu.** Chrome pozwala używać mikrofonu i aparatu tylko przez bezpieczne połączenie. Ksenia przy pierwszym uruchomieniu tworzy własny, domowy urząd certyfikacji z **ograniczeniem nazw** (może poświadczać tylko adresy z sieci domowej i nazwę tego komputera), a rodzic raz instaluje go na tablecie.

**Prywatność.** Rozmowy, zdjęcia, klucze i PIN są tylko w folderze `dane` obok exe (nie ma go w repozytorium). Do Claude trafia wyłącznie treść rozmowy; zainteresowania dziecka rodzic wpisuje sam w panelu.

## Technologia

- **Serwer:** Python 3.13 (biblioteka standardowa + `anthropic`, `pydantic`, `cryptography`, `pystray`, `Pillow`, `qrcode`), spakowany PyInstallerem do jednego `Ksenia.exe`.
- **Strona:** czysty HTML, CSS i JavaScript bez frameworków; piesek rysowany w SVG, futerko generowane w JS; Web Speech API, Web Audio, PWA (manifest + service worker).
- **AI:** Claude Messages API ze strukturalną odpowiedzią (JSON Schema); domyślnie model Haiku, do zmiany w panelu.
- **Pamięć podręczna (prompt caching):** prompt systemowy i cała dotychczasowa rozmowa są czytane z cache Claude (ok. 10× taniej). Kontekst nie jest oknem przesuwanym o jedną wiadomość, tylko rośnie od N do 3×N wiadomości i wtedy jednym skokiem wraca do N ostatnich – dzięki temu początek rozmowy jest stały i cache trafia. Panel pokazuje, jaka część wejścia przyszła z cache.
- **Testy:** ponad 60 testów `unittest` z podstawionymi usługami Claude i TTS – bez kluczy i bez internetu.

## Pliki w repozytorium

| Plik | Co zawiera |
|---|---|
| `start.py` | punkt startowy serwera (z niego buduje się też `Ksenia.exe`) |
| `ksenia/` | pakiet serwera: `settings`, `database`, `voice` (TTS/STT), `limits`, `claude`, `conversation`, `auth`, `reports`, `pages`, `routes` (tabela tras z poziomem dostępu), `handler`, `app` |
| `certificates.py` | domowy urząd certyfikacji i certyfikat HTTPS |
| `tray.py` | ikonka w zasobniku Windows i jej menu |
| `www/ksenia.html`, `ksenia.css`, `ksenia.js` | ekran dziecka z pieskiem (strona, style, skrypt) |
| `www/ustawienia.html`, `ustawienia.css`, `ustawienia.js` | panel rodzica (strona, style, skrypt) |
| `www/instaluj-certyfikat.html` | instrukcja instalacji certyfikatu na Androidzie |
| `constants.py` | wspólne stałe serwera (role, tryby, emocje, powody przerwy, formaty) |
| `package.json`, `biome.json` | tylko linter JavaScriptu (Biome); strona w `www/` nie ma kroku budowania |
| `utils.py` | drobne funkcje pomocnicze serwera i certyfikatów |
| `tests/` | testy automatyczne i tryb pokazowy (`demo.py`, udawany Claude) |
| `build.bat`, `build.py`, `pyproject.toml`, `uv.lock`, `.python-version` | budowanie `Ksenia.exe` (`build.bat` – dwuklik na Windows) i zależności (uv) |

---

# Instrukcja

Jeden plik `Ksenia.exe`. Strona Kseni dla tabletu, rozmowa z Claude (AI), gry, głosy z chmury (Azure, ElevenLabs), historia rozmów i ustawienia rodzica. Nic poza exe nie trzeba instalować.

## Zbudowanie exe (raz)

1. Na komputerze z Windows kliknij dwukrotnie `build.bat` (w folderze z projektem).
2. Jeśli nie ma programu [uv](https://docs.astral.sh/uv/getting-started/installation/), skrypt o tym powie i zaproponuje jego instalację (naciśnij `T`). Można też zainstalować go samemu w oknie PowerShell: `winget install --id=astral-sh.uv -e`. Po instalacji **zamknij okno i kliknij `build.bat` jeszcze raz** – nowy program jest widoczny dopiero w nowym oknie.
3. Skrypt uruchomi `uv run build.py`: doinstaluje Pythona i biblioteki (`pyproject.toml`, `uv.lock`), uruchomi testy i zbuduje exe. **Za pierwszym razem pobiera kilkaset MB, więc potrwa to kilka minut.** Okno zostaje otwarte na końcu, żeby można było przeczytać ewentualny błąd.
4. Powstanie folder `Ksenia` z plikiem `Ksenia.exe`. Ten folder możesz przenieść gdziekolwiek.

Jeśli w folderze z projektem jest stary folder `.venv` (z czasów sprzed uv), usuń go raz ręcznie – uv utworzy nowy.

Wersja Pythona jest przypięta w pliku `.python-version` (3.13); uv pobierze ją sam, nie trzeba instalować Pythona.

## Uruchomienie

1. Uruchom `Ksenia.exe`. W oknie pojawią się adresy, np. `https://192.168.1.20:8443` (Ksenia) i `http://192.168.1.20:8765/instaluj-certyfikat` (certyfikat dla tabletu).
2. Za pierwszym razem Windows zapyta o zaporę – zezwól na **sieci prywatne**.
3. Za pierwszym razem zainstaluj na tablecie certyfikat (niżej). Potem otwieraj w Chrome adres `https://…:8443`.
4. Na stronie `https://ADRES:8443/ustawienia` wpisz klucze i ustaw PIN rodzica.

Komputer powinien mieć stały adres IP w sieci domowej (np. ustawiony ręcznie albo zarezerwowany w routerze). Gdy adres się zmieni, Ksenia sama odnowi certyfikat serwera – tabletu nie trzeba ruszać, wystarczy otworzyć nowy adres.

## Uruchomienie na macOS (ze źródeł)

Na Macu Ksenię uruchamia się w oknie Terminala – gotowej aplikacji ani ikonki na pasku menu nie ma.

1. Potrzebny jest [uv](https://docs.astral.sh/uv/getting-started/installation/) (`brew install uv`). Pythona i biblioteki uv doinstaluje sam przy pierwszym uruchomieniu.
2. Uruchomienie (w folderze z Ksenią):

   ```sh
   caffeinate -i uv run start.py
   ```

   `caffeinate -i` nie pozwala Macowi zasnąć z bezczynności, dopóki Ksenia działa (zamknięcie klapy laptopa nadal go usypia). Ksenię zamyka się klawiszami Ctrl+C.

3. Dalej tak jak na Windows: certyfikat na tablecie i ustawienia rodzica (adresy są wypisane w Terminalu). Jeśli macOS zapyta o połączenia przychodzące, zezwól.

Dane są w folderze `dane` obok `start.py`. Po zmianie nazwy komputera tablet łączy się dalej po adresie IP; żeby działała też nowa nazwa `.local`, trzeba usunąć `dane/certyfikaty` i zainstalować certyfikat na tablecie od nowa.

## Ikonka w zasobniku (obok zegara)

Ksenia.exe działa bez okna konsoli – widać ją jako niebieską ikonkę z pieskiem w zasobniku obok zegara (jeśli jej nie widać, kliknij strzałkę ^ przy zegarze). Zamyka się ją tylko z menu tej ikonki. Dwuklik otwiera panel rodzica. Menu (prawy przycisk):

- **Panel rodzica (bez PIN-u)** – na tym komputerze panel otwiera się od razu; tam w Ustawieniach zmienisz też PIN.
- **Otwórz Ksenię** i **Połącz tablet (kod QR)** – strona z kodami QR: najpierw certyfikat, potem Ksenia.
- **Stan:** czy Ksenia jest dostępna, czy tablet jest połączony, ile wiadomości dziś.
- **Przerwa dla dziecka:** 15 min, 30 min, 1 godzina, do jutra albo „Wznów teraz”. W czasie przerwy ikonka ma pomarańczowy znak pauzy, a Ksenia na tablecie mówi, że idzie na spacerek, i odchodzi w dal; po przerwie wraca do ekranu.
- **Folder danych**, **Dziennik** (zamiast okna konsoli – plik `dane/ksenia.log`).
- **Uruchamiaj razem z Windows** – włącza i wyłącza autostart (wpis w rejestrze bieżącego użytkownika).
- **Zakończ Ksenię.**

Do szukania błędów można uruchomić `Ksenia.exe --konsola` – wtedy komunikaty pokazują się w oknie.

## Certyfikat na tablecie (HTTPS) – raz, około 2 minut

Chrome pozwala używać mikrofonu i aparatu tylko przez bezpieczne połączenie (https). Ksenia przy pierwszym uruchomieniu tworzy własny, domowy urząd certyfikacji (`dane/certyfikaty`) i nim podpisuje certyfikat serwera.

1. Tablet musi mieć blokadę ekranu (PIN, wzór lub hasło).
2. Na tablecie otwórz w Chrome `http://ADRES:8765/instaluj-certyfikat` i dotknij **Pobierz certyfikat Kseni**.
3. **Samsung:** Ustawienia → Bezpieczeństwo i prywatność → Więcej ustawień zabezpieczeń → Zainstaluj z pamięci urządzenia → Certyfikat CA → Zainstaluj mimo to → wybierz `ksenia-ca.crt` z Pobranych.
   **Inne tablety:** Ustawienia → wyszukaj „certyfikat” → Certyfikat CA → Zainstaluj mimo to → wybierz `ksenia-ca.crt`.
4. Zamknij Chrome całkowicie, otwórz `https://ADRES:8443` i w menu Chrome wybierz **Dodaj do ekranu głównego**.

Android pokaże wtedy komunikat „sieć może być monitorowana” – to normalne przy własnym certyfikacie.

**Czy to bezpieczne?** Urząd Kseni ma wbudowane ograniczenie nazw (Name Constraints): może poświadczać tylko adresy z sieci domowej (192.168.x.x, 10.x.x.x, 172.16–31.x.x) i nazwę tego komputera. Nawet gdyby ktoś wykradł jego klucz, nie podrobi nim prawdziwych stron, np. banku. Klucz urzędu (`dane/certyfikaty/ca.key`) nigdy nie opuszcza komputera – nie wysyłaj go nikomu. Usunięcie folderu `dane/certyfikaty` tworzy nowy urząd i wtedy certyfikat na tablecie trzeba zainstalować ponownie.

### Tablet z Family Link (bez certyfikatu)

Na koncie dziecka nadzorowanym przez Family Link Android nie pozwala instalować certyfikatów. Wtedy:

1. W panelu rodzica (na komputerze): **Ustawienia** → zaznacz **Tablet bez certyfikatu (np. z Family Link)** → **Zapisz**. Ekran dziecka będzie działał także przez zwykłe `http://ADRES:8765`. Panel rodzica, PIN i ⚙️ na tablecie nadal działają tylko przez https.
2. Na tablecie w Chrome otwórz `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, w polu **Insecure origins treated as secure** wpisz `http://ADRES:8765`, wybierz **Enabled** i dotknij **Relaunch**.
3. Otwieraj Ksenię pod `http://ADRES:8765` – Chrome traktuje ten adres jak bezpieczny, więc mikrofon i aparat działają bez ostrzeżeń.

Jeśli Family Link blokuje także `chrome://flags`, zostaje przejście przez ostrzeżenie Chrome („Zaawansowane → Przejdź do strony”) pod adresem https, które Chrome co jakiś czas pokazuje ponownie.

**Dlaczego nie Tailscale?** Tailscale też da HTTPS (z prawdziwym certyfikatem, bez instalowania niczego w ustawieniach), ale wymaga konta, aplikacji VPN na tablecie (którą dziecko może wyłączyć i która zużywa baterię) i działania internetu. Własny urząd działa w całości w domu. Tailscale warto rozważyć dopiero, gdyby Ksenia miała działać poza domem.

Bez klucza Anthropic Ksenia tylko powtarza wpisane zdania. Bez kluczy do głosów mówi głosem tabletu.

## Co potrafi Ksenia

- **Rozmowa:** dziecko pisze pytanie, Ksenia odpowiada krótko i od razu czyta odpowiedź na głos. Uczy, czym jest AI i jak mądrze z niej korzystać, zadaje pytania zwrotne, przyznaje się, gdy czegoś nie wie, nie pyta o dane osobowe, a w trudnych tematach odsyła do rodzica.
- **Mówienie:** duży przycisk „Przytrzymaj i mów”. Ksenia nadstawia uszy, kiedy słucha. Mowę rozpoznaje Chrome na tablecie (darmowe, nagranie przetwarza Google); w ustawieniach można wybrać rozpoznawanie przez Azure na serwerze, a gdy Chrome zawiedzie, Ksenia sama przełączy się na Azure. Mikrofon działa tylko przez HTTPS (patrz niżej).
- **Żywa rozmowa:** gdy Ksenia zada pytanie, po swojej odpowiedzi sama słucha kilka sekund, więc dziecko odpowiada bez klikania. „Pa, Ksenio” kończy rozmowę. Można to wyłączyć w ustawieniach.
- **Zdjęcia:** przycisk „Zrób zdjęcie” otwiera aparat tabletu. Zdjęcie jest zmniejszane na tablecie (do 1024 px) i wysyłane do Claude razem z pytaniem (domyślnie „Co to jest?”; można najpierw wpisać własne). Ksenia najpierw pyta „A jak myślisz, co to jest?”. Zdjęcia zapisują się w `dane/zdjecia/RRRR-MM-DD` i rodzic widzi je przy rozmowie.
- **Emocje:** przy każdej odpowiedzi piesek pokazuje nastrój – podskakuje z radości, przechyla głowę, gdy myśli, nadstawia uszy ze zdziwienia, opuszcza je, gdy jest smutno.
- **Gry:** zagadki, quiz o AI, prawda czy fałsz, wspólne wymyślanie historii, matematyka i tabliczka mnożenia.
- **Kosteczki:** za dobre odpowiedzi w grach Ksenia daje kosteczkę 🦴 – w rogu ekranu widać, ile jest do wydania. Dziennie można zdobyć najwyżej 15 kosteczek (rodzic zmienia to w ustawieniach). Potem Ksenia chwali dalej, ale kosteczek już nie daje.
- **Pamięć postępów:** Ksenia zapisuje na komputerze pytania z gier i to, czy odpowiedź była dobra. Przed rozmową dostaje z tego krótkie podsumowanie, więc nie zadaje w kółko tego samego: pytań z ostatnich 3 dni nie powtarza, a te z błędami wracają później. Do AI trafia tylko to podsumowanie (razem z rozmową, jak dotąd).
- **Szafa Kseni i nagrody:** za kosteczki dziecko kupuje pieskowi dodatki (kolorowe obroże, bandanę, czapkę z daszkiem, okulary, zawieszkę z pajączkiem), które Ksenia od razu nosi, albo zamawia nagrody dopisane przez rodzica. Może też dać Kseni kosteczkę za sztuczkę: obrocik, ładne proszenie na tylnych łapkach, podanie łapy albo taniec hip-hop (każdy pokaz kosztuje 1 kosteczkę). Szafa jest zamknięta w czasie przerwy, a żadna nagroda nie daje dodatkowych minut.
- **Ksenia zagaduje:** gdy dziecko było niedawno przy tablecie, a od 2 minut nic się nie dzieje, Ksenia sama proponuje zagadkę, ciekawostkę albo grę (najwyżej 3 razy na godzinę; można wyłączyć w panelu).
- **Ekran dziecka:** duży mikrofon, aparat, pole pytania i kafelki gier; dymek pokazuje odpowiedź Kseni. Wybór głosu, suwaki, pełny ekran i wejście do panelu rodzica są schowane pod dyskretną ikonką ⚙️ w lewym górnym rogu, za PIN-em.
- **Aplikacja na ekranie głównym (PWA):** w Chrome menu ⋮ → „Dodaj do ekranu głównego” (albo przycisk w ustawieniach tabletu). Ksenia otwiera się wtedy na pełnym ekranie, z własną ikonką.
- **Limity rodzica:** godziny dostępności (domyślnie 7:00–20:00), limit wiadomości na dzień (domyślnie 40), czas zabawy bez przerwy (domyślnie 30 minut) i długość przerwy (domyślnie 30 minut). Gdy limit się wyczerpie, Ksenia mówi, kiedy można wrócić, i zasypia.

## Klucz Anthropic (rozmowa z Claude)

1. Załóż konto na console.anthropic.com.
2. W **Billing** doładuj konto (wystarczy najmniejsza kwota, np. 5 USD) i najlepiej ustaw miesięczny limit wydatków.
3. W **API Keys** utwórz klucz i wklej go na stronie ustawień rodzica.
4. Wybierz model. Domyślny jest **Haiku 5.5** – szybki i najtańszy; Sonnet 5.5 i Opus 5.5 są mądrzejsze, ale wyraźnie droższe.

Klucz jest zapisany tylko w `dane/ustawienia.json` na komputerze. Tablet nigdy go nie dostaje.

## Inny model AI: LM Studio albo OpenAI

W panelu rodzica (Ustawienia → **Kto odpowiada dziecku**) zamiast Claude można wybrać:

- **Model lokalny w LM Studio** – działa na komputerze, bez internetu i bez kosztów. W LM Studio załaduj model (np. Gemma, Qwen) i włącz serwer (Developer → Start Server), a w panelu podaj adres (domyślnie `http://localhost:1234/v1`) i nazwę modelu (puste = załadowany). Jeśli LM Studio działa na innym komputerze niż Ksenia, włącz w nim „Serve on Local Network” i podaj adres tamtego komputera.
- **OpenAI** – klucz z platform.openai.com → API keys i nazwa modelu (np. `gpt-4o-mini`). Koszt rozmów widać na koncie OpenAI; panel Kseni liczy tylko tokeny.

Każdy model dostaje te same instrukcje co Claude (rola Kseni, zasady bezpieczeństwa, gry, instrukcje rodzica). Mniejsze modele lokalne słabiej mówią po polsku i słabiej trzymają się zasad – na początku warto przeglądać rozmowy w panelu. Zdjęcia działają tylko z modelami, które rozumieją obrazy.

## Klucz Azure (polskie głosy Zofia, Agnieszka, Marek)

1. Załóż konto na portal.azure.com.
2. Utwórz zasób **Speech** (Usługi mowy), wybierz region (np. West Europe) i bezpłatny plan **F0**.
3. W zasobie otwórz **Klucze i punkt końcowy**, skopiuj **Klucz 1** i nazwę regionu (np. `westeurope`).
4. Wpisz je na stronie ustawień i zapisz.

## Klucz ElevenLabs (głosy postaci, bardziej „bajkowe”)

1. Załóż konto na elevenlabs.io.
2. W ustawieniach profilu utwórz **API key** i wklej go na stronie ustawień.
3. Głosy z Twojej biblioteki ElevenLabs pojawią się na liście w Kseni (mówią po polsku dzięki modelowi wielojęzycznemu).

## Ile to kosztuje

Szacunek dla 40 wiadomości dziennie przez cały miesiąc (ok. 1200 wiadomości), ceny z listopada 2026:

| Usługa | Ile zużyje | Koszt miesięcznie |
|---|---|---|
| Claude Haiku 5.5 (0,10 / 0,50 USD za milion tokenów) | ok. 3 mln tokenów wejścia, 0,4 mln wyjścia | ok. 0,50 USD |
| Claude Sonnet 5.5 (2 / 10 USD) | to samo | ok. 10 USD |
| Claude Opus 5.5 (4 / 20 USD) | to samo | ok. 20 USD |
| Azure TTS, plan F0 | ok. 180 tys. znaków (limit darmowy: 0,5 mln) | 0 zł |
| Azure rozpoznawanie mowy, plan F0 (tylko gdy włączone) | ok. 1–2 godziny nagrań (limit darmowy: 5 godzin) | 0 zł |
| Rozpoznawanie mowy w Chrome | – | 0 zł |

Powtarzające się zdania są brane z pamięci nagrań (`cache_glosu`), więc nie zużywają limitu Azure. Zużycie w bieżącym miesiącu serwer liczy w bazie (tabela `zuzycie`).

## Co gdzie jest

Obok exe tworzy się folder `dane`:

- `ustawienia.json` – klucze, PIN rodzica, model, limity, porty, głos z wysokością i szybkością (wspólne dla wszystkich urządzeń),
- `ksenia.log` – dziennik działania serwera,
- `ksenia.db` – rozmowy (z podziałem na sesje), wypowiedzi, dziennik postępów dziecka, liczniki zużycia,
- `zdjecia` – zdjęcia pokazane Kseni, w podfolderach z datą,
- `certyfikaty` – domowy urząd certyfikacji i certyfikat HTTPS serwera,
- `cache_glosu` – zapisane nagrania; te same zdania nie są pobierane drugi raz, co oszczędza limit usługi.

Jeśli obok exe położysz folder `www` z własnym `ksenia.html` (albo `ksenia.js`, `ksenia.css`), serwer użyje go zamiast wbudowanego pliku o tej samej nazwie – można poprawiać stronę bez przebudowy exe.

## Panel rodzica (`/ustawienia`)

Przy pierwszym wejściu panel prosi o ustawienie PIN-u (4–8 cyfr). Potem bez PIN-u nie da się zobaczyć rozmów ani zmienić ustawień. Po 5 błędnych próbach panel blokuje się na minutę (z każdą kolejną serią dłużej). PIN nie jest przesyłany w adresach stron – po zalogowaniu panel dostaje jednorazowy token ważny 12 godzin.

- **Rozmowy:** lista dni z liczbą wiadomości i zdjęć, a w każdym dniu rozmowy w dymkach (dziecko, Ksenia, gry) ze zdjęciami – dotknij zdjęcia, żeby je powiększyć.
- **Eksport:** jeden plik HTML z rozmowami z wybranego okresu, ze zdjęciami w środku. Otwiera się w każdej przeglądarce.
- **Zużycie i limity:** czy Ksenia jest teraz dostępna (z przyciskiem „Zakończ przerwę teraz”), wiadomości dziś, kosteczki, znaki Azure w tym miesiącu na tle darmowych 500 tys., minuty rozpoznawania mowy, tokeny Claude i szacowany koszt, poprzednie miesiące.
- **Kosteczki:** ile kosteczek jest do wydania i ile zebrano dziś, nagrody do wyboru (dodajesz nazwę i cenę), zamówione nagrody z przyciskami „Wydana” i „Anuluj i oddaj kosteczki” oraz ostatnie zakupy.
- **Postępy:** wyniki w poszczególnych grach, pytania do powtórki i ostatnie pytania z oceną odpowiedzi. Przycisk „Wyczyść postępy” kasuje tylko ten dziennik (rozmowy i kosteczki zostają). Odpowiedzi ocenia AI, więc czasem może się pomylić.
- **Ustawienia:** wszystkie klucze (Anthropic, Azure, ElevenLabs), model, dodatkowe instrukcje dla Kseni, limity, mówienie, domyślny głos, PIN i porty. Klucze są pokazywane jako kropki i nigdy nie trafiają na tablet.

Zapomniany PIN: zamknij Ksenia.exe, w pliku `dane/ustawienia.json` wyczyść pole `"pin_rodzica": ""` i uruchom ponownie – panel poprosi o nowy PIN.

## Testy i tryb pokazowy (dla programisty)

Wszystko uruchamia się przez uv (na Windows, macOS i Linuksie tak samo) jednym poleceniem `uv run dev.py <zadanie>`:

- `uv run dev.py test` – testy serwera. Claude i usługi głosu są w nich podstawione, więc nie trzeba kluczy ani internetu. Można dodać filtr lub nazwę testu, np. `uv run dev.py test -k chat`.
- `uv run dev.py demo` – serwer z udawanym Claude na `http://localhost:8799`, do oglądania animacji i gier bez kosztów.
- `uv run dev.py run --konsola` – prawdziwy serwer (dane w folderze `dane`).
- `uv run dev.py check` – Ruff (lint, format), mypy i linter JavaScriptu Biome, jak w hookach git (Biome wymaga [Node.js](https://nodejs.org); bez niego ten krok jest pomijany z ostrzeżeniem, a przy pierwszym uruchomieniu sam instaluje się przez `npm`); `uv run dev.py fix` naprawia to, co Ruff i Biome umieją naprawić, i formatuje kod Pythona. `uv run dev.py lint-js` uruchamia sam linter JavaScriptu.
- `uv run dev.py hooks` – instaluje hooki git (opisane niżej).
- `uv run dev.py build` – testy i budowanie `Ksenia.exe` (to samo co `build.bat`). Samo `uv run dev.py` wypisuje listę zadań.

Dawne polecenia (`uv run python -m unittest discover -s tests`, `uv run python tests/demo.py`, `uv run build.py`) nadal działają.

## Sprawdzanie kodu (hooki git)

Repozytorium ma hooki [pre-commit](https://pre-commit.com), które uruchamiają się same: przy `git commit` Ruff (lint i formatowanie) oraz Biome (gdy zmieniono pliki `www/*.js`), przy `git push` mypy (typy) i testy. Dzięki temu błędy nie trafiają na GitHuba.

**Instalacja (raz na każdym komputerze, także na Windows – w PowerShellu lub cmd, w folderze repozytorium):**

```
uv sync
uv run pre-commit install --hook-type pre-commit --hook-type pre-push
```

Hooki instalują się też same przy każdym uruchomieniu `build.bat` (lub `uv run build.py`); jeśli folder nie jest kopią repozytorium git albo instalacja się nie uda, wyświetla się komunikat, a budowanie trwa dalej.

Ręczne uruchomienie wszystkiego: `uv run pre-commit run --all-files --hook-stage pre-commit` oraz `uv run pre-commit run --all-files --hook-stage pre-push`. Pojedyncze narzędzia: `uv run ruff check .`, `uv run ruff format .`, `uv run mypy` (sprawdza też ciała funkcji bez adnotacji i traktuje kod jak na Windows).

Uwaga: hooki działają tylko na komputerach, na których je zainstalowano, i można je ominąć przez `git commit --no-verify` / `git push --no-verify`. To siatka bezpieczeństwa, a nie twarde wymuszenie.

## Gdy coś nie działa

- **Tablet nie otwiera strony:** komputer i tablet muszą być w tej samej sieci Wi-Fi; sprawdź, czy zapora Windows pozwala Ksenia.exe w sieciach prywatnych.
- **Chrome ostrzega o niebezpiecznym połączeniu:** certyfikat nie jest zainstalowany albo otwierasz adres inny niż ten z okna Ksenia.exe – zobacz „Certyfikat na tablecie”.
- **Mikrofon nie słucha:** strona musi być otwarta przez `https://`; przy pierwszym użyciu zezwól Chrome na mikrofon. Jeśli rozpoznawanie Google nie działa, wpisz klucz Azure – Ksenia przełączy się sama.
- **Ksenia odpowiada „coś mi nie wyszło”:** sprawdź klucz Anthropic i środki na koncie (console.anthropic.com), a także internet na komputerze.
