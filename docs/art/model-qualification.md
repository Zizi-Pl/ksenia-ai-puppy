# Test generatora obrazków (ok. 10 minut)

Zanim zrobimy wszystkie części pieska, sprawdzamy, czy wybrany generator obrazków się do tego nadaje.
Ten opis nie zakłada z góry, co dany generator potrafi: rozstrzyga test.

Robisz cztery obrazki i wysyłasz je Claude'owi. Claude ocenia każdy (zaliczony albo nie) i mówi,
do których części pieska użyć tego generatora.

## Obrazek A: cały piesek z opisu

Wklej polecenie „Piesek wzorcowy” z `docs/art/prompt-pack.md`. Zapisz wynik jako `test-a.png`.

Zaliczony, gdy: widać całego pieska (kremowe kręcone futro, obroża z zawieszką), od przodu, z pustym
miejscem dookoła, na **jednolitym zielonym tle** (bez podłogi, bez cienia, bez kratek).

## Obrazek B: ten sam piesek, inna mina

Załącz `test-a.png` i wklej:

```
Edit the attached picture of the puppy. Keep everything exactly the same (style, colours, size, position, background), but make the puppy look surprised: eyes wide open and eyebrows raised.
```

Zapisz jako `test-b.png`. Zaliczony, gdy: zmieniły się tylko oczy i brwi, a reszta (futro, uszy, łapy,
obroża, położenie pieska na obrazku) wygląda tak samo jak w `test-a.png`.

## Obrazek C: jedna część na jednolitym tle

Załącz `test-a.png` i wklej polecenie dla ucha po lewej stronie (`earL`) z paczki poleceń.
Zapisz jako `test-c.png`.

Zaliczony, gdy: jest samo ucho, w tym samym miejscu i rozmiarze co na `test-a.png`, na jednolitym tle
w podanym kolorze. Jeśli generator sam zrobi przezroczyste tło, też dobrze; jeśli narysuje szare i białe
kratki (szachownicę), test jest **niezaliczony**.

## Obrazek D: dorysowanie zasłoniętego miejsca

Załącz `test-a.png` i wklej polecenie dla tułowia (`body`) z paczki poleceń. Zapisz jako `test-d.png`.

Zaliczony, gdy: tułów jest bez głowy i bez przednich łap, a miejsca, które wcześniej były zasłonięte
(szyja pod głową, brzuch za łapami), są dorysowane futrem bez dziur i bez plam.

## Jak wysłać wyniki

Wrzuć cztery pliki do wątku z Claude'em (albo do jednego folderu na komputerze i napisz, gdzie są).
Napisz też, jakiego generatora użyłeś. Claude sprawdzi je programem (`uv run dev.py art-check`) i
obejrzy, a potem napisze, co poszło dobrze, co nie i co robimy dalej.

## Co, jeśli coś nie wyjdzie

- **Znak wodny (mała gwiazdka w rogu):** program sam usuwa małe kropki z dala od rysunku, ale jeśli
  znak wodny dotyka rysunku albo jest duży w porównaniu z częścią, wytnij go przed wysłaniem.
- **Nie ma przezroczystości:** to normalne, dlatego prosimy o zielone tło. Program wycina je sam.
- **Części nie pasują do siebie (B albo C niezaliczone):** generujemy pieska wzorcowego w dużej
  rozdzielczości, a części wycina z niego Claude. Wtedy potrzebne jest tylko dorysowanie zasłoniętych
  miejsc (obrazek D).
- **Nic nie działa:** zostaje obecny, rysowany piesek. Nic się nie psuje.
