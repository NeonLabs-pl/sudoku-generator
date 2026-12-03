# Generator sudoku

Skrypt w Pythonie, który generuje sudoku o wybranych wymiarach i poziomie trudności,
a wynik zapisuje do pliku PDF (A4, 4 plansze na stronę, odpowiedzi na końcu).

Wystarczy Python 3, bez dodatkowych bibliotek. PDF jest tworzony przez sam skrypt.

## Gwarancje

Każda łamigłówka jest sprawdzana przed zapisaniem:

1. rozwiązanie jest poprawne: każdy wiersz, kolumna i blok zawiera każdy symbol dokładnie raz,
2. cyfry startowe zgadzają się z rozwiązaniem,
3. łamigłówka ma **dokładnie jedno rozwiązanie**.

Jeśli którykolwiek warunek nie jest spełniony, skrypt kończy się błędem zamiast zapisać zadanie.

## Użycie

```bash
python3 sudoku.py                        # 1 sudoku 9x9, poziom średni -> sudoku.pdf
python3 sudoku.py -n 12 -o zeszyt.pdf    # 12 łamigłówek: 3 strony zadań + 3 strony odpowiedzi
python3 sudoku.py --size 6 -d latwy      # 6x6 (bloki 2x3 dobierane automatycznie)
python3 sudoku.py --box 3x4 -d trudny    # 12x12 z blokami 3 wiersze x 4 kolumny
python3 sudoku.py --size 16 -n 4         # 16x16, symbole 1-9 i A-G
python3 sudoku.py -n 4 --no-solution     # sam arkusz z zadaniami
python3 sudoku.py --print --no-pdf       # plansze tylko w terminalu
python3 sudoku.py --json > zadania.json  # wynik jako JSON
```

Pełna lista opcji: `python3 sudoku.py -h`.

## Wymiary

Plansza ma N x N pól, gdzie N = R x C, a bloki mają R wierszy i C kolumn, np. 4x4, 6x6, 8x8,
9x9, 10x10, 12x12, 16x16 i 25x25. Rozmiar podaje się przez `--size N` (bloki dobierane
automatycznie) albo `--box RxC`. Rozmiary, których nie da się podzielić na bloki o wymiarach co
najmniej 2x2 (np. 5 lub 7), nie są obsługiwane.

## Poziomy trudności

Poziom zależy od technik, których człowiek potrzebuje do rozwiązania, a nie tylko od liczby
cyfr startowych. Skrypt rozwiązuje każdą łamigłówkę tak jak człowiek i ocenia ją według
najtrudniejszej użytej techniki.

| `-d`      | Co jest potrzebne do rozwiązania |
|-----------|----------------------------------|
| `latwy`   | tylko „single”: w polu pasuje jedna cyfra albo cyfra ma jedno możliwe miejsce w wierszu, kolumnie lub bloku |
| `sredni`  | dodatkowo: kandydaci zablokowani (pointing / claiming), nagie i ukryte pary i trójki |
| `trudny`  | dodatkowo: X-wing, Swordfish, XY-wing |
| `ekspert` | powyższe techniki nie wystarczają |

W PDF poziom jest oznaczony kropkami przy tytule: ●○○○ (łatwy) do ●●●● (ekspert).

Uwagi:

- Na planszy 4x4 każda łamigłówka z jednym rozwiązaniem jest łatwa, więc skrypt zawsze generuje
  tam poziom łatwy.
- Przy dużych planszach, jeśli w limicie czasu (`--time-limit`, domyślnie 60 s na łamigłówkę)
  nie uda się trafić w żądany poziom, skrypt to zgłasza i podaje poziom, który faktycznie wyszedł.

## Przykłady

W katalogu [`examples/`](examples/) są przykładowe pliki PDF:

- `przyklad-9x9-trudny.pdf`: `python3 sudoku.py -n 8 -d trudny --seed 4`
- `przyklad-6x6-sredni.pdf`: `python3 sudoku.py --size 6 -n 4 -d sredni --seed 4`

## Licencja

[MIT](LICENSE)
