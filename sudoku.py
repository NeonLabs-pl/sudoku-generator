#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generator sudoku o wybranych wymiarach.

Plansza ma N x N pól, gdzie N = R * C, a bloki mają R wierszy i C kolumn.
Przykłady: 4x4 (bloki 2x2), 6x6 (2x3), 8x8 (2x4), 9x9 (3x3), 12x12 (3x4), 16x16 (4x4).

Gwarancje – każda łamigłówka jest sprawdzana przed wypisaniem:
  1. rozwiązanie jest poprawne: każdy wiersz, kolumna i blok zawiera każdy symbol dokładnie raz,
  2. cyfry startowe (podpowiedzi) zgadzają się z rozwiązaniem,
  3. łamigłówka ma DOKŁADNIE JEDNO rozwiązanie.
Jeśli którykolwiek warunek nie jest spełniony, skrypt kończy się błędem zamiast wypisać zadanie.

Przykłady użycia:
  python3 sudoku.py                       # klasyczne 9x9, poziom średni
  python3 sudoku.py --size 6              # 6x6 (bloki 2x3)
  python3 sudoku.py --box 3x4             # 12x12 z blokami 3 wiersze x 4 kolumny
  python3 sudoku.py --size 16 -d latwy    # 16x16, poziom łatwy
  python3 sudoku.py -d ekspert -n 8       # poziomy: latwy, sredni, trudny, ekspert
  python3 sudoku.py -d trudny --count 5 --seed 42
  python3 sudoku.py -n 12 -o zeszyt.pdf     # 12 łamigłówek -> 3 strony zadań + 3 strony odpowiedzi
  python3 sudoku.py --print               # dodatkowo pokaż plansze w terminalu
  python3 sudoku.py --json > zadania.json

Domyślnie wynik trafia do pliku sudoku.pdf (A4, 4 plansze na stronę, odpowiedzi na końcu).
"""

import argparse
import itertools
import json
import os
import random
import sys
import time

SYMBOLS = "123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"  # do N = 35
MAX_N = len(SYMBOLS)

# Poziomy trudności – wyznaczane technikami, których człowiek potrzebuje do rozwiązania:
#   latwy   – wystarczą "single": jedyna możliwa cyfra w polu / jedyne miejsce dla cyfry w jednostce,
#   sredni  – potrzebne też: kandydaci zablokowani (pointing / claiming), nagie i ukryte pary/trójki,
#   trudny  – potrzebne też: X-wing, Swordfish, XY-wing,
#   ekspert – powyższe techniki nie wystarczają (łańcuchy, zaawansowane wzorce lub próby).
LEVELS = ["latwy", "sredni", "trudny", "ekspert"]
LEVEL_NAMES = ["łatwy", "średni", "trudny", "ekspert"]
# Minimalny odsetek odkrytych pól – łatwe łamigłówki dostają więcej podpowiedzi.
MIN_CLUE_FRACTION = [0.45, 0.0, 0.0, 0.0]

sys.setrecursionlimit(10000)

try:
    (0).bit_count()

    def popcount(x):
        return x.bit_count()
except AttributeError:  # Python < 3.10
    def popcount(x):
        return bin(x).count("1")


class Geometry:
    """Geometria planszy: N = R*C, bloki R x C."""

    def __init__(self, box_rows, box_cols):
        self.br, self.bc = box_rows, box_cols
        n = self.n = box_rows * box_cols
        self.size = n * n
        self.full = (1 << n) - 1
        self.row_of = [i // n for i in range(self.size)]
        self.col_of = [i % n for i in range(self.size)]
        # Bloków w poziomie jest n // bc == br.
        self.box_of = [(i // n // box_rows) * box_rows + (i % n) // box_cols
                       for i in range(self.size)]
        self.rows = [[r * n + c for c in range(n)] for r in range(n)]
        self.cols = [[r * n + c for r in range(n)] for c in range(n)]
        self.boxes = [[] for _ in range(n)]
        for i in range(self.size):
            self.boxes[self.box_of[i]].append(i)
        self.units = self.rows + self.cols + self.boxes
        self.peers = [set(self.rows[self.row_of[i]]) | set(self.cols[self.col_of[i]])
                      | set(self.boxes[self.box_of[i]]) for i in range(self.size)]
        for i in range(self.size):
            self.peers[i].discard(i)


class _Abort(Exception):
    pass


def search(geo, grid, limit=2, rng=None, node_limit=None):
    """
    Przeszukiwanie z nawrotami (MRV + "ukryte single").
    Zwraca (liczba_rozwiązań obcięta do `limit`, pierwsze znalezione rozwiązanie lub None).
    Dla sprzecznych danych wejściowych zwraca (0, None).
    """
    n, full = geo.n, geo.full
    row_of, col_of, box_of = geo.row_of, geo.col_of, geo.box_of
    rows, cols, boxes = [0] * n, [0] * n, [0] * n
    g = list(grid)
    if len(g) != geo.size:
        return 0, None
    for i, v in enumerate(g):
        if v:
            if not 1 <= v <= n:
                return 0, None
            bit = 1 << (v - 1)
            r, c, b = row_of[i], col_of[i], box_of[i]
            if (rows[r] | cols[c] | boxes[b]) & bit:
                return 0, None
            rows[r] |= bit
            cols[c] |= bit
            boxes[b] |= bit

    empties = set(i for i, v in enumerate(g) if v == 0)
    unit_sets = ((rows, geo.rows), (cols, geo.cols), (boxes, geo.boxes))
    state = {"count": 0, "first": None, "nodes": 0}

    def find_hidden_single(cand):
        """Szuka cyfry, która w jakiejś jednostce ma 0 miejsc (sprzeczność) lub 1 miejsce."""
        for masks, units in unit_sets:
            for u in range(n):
                missing = full & ~masks[u]
                if not missing:
                    continue
                once = twice = 0
                for i in units[u]:
                    m = cand.get(i, 0)
                    twice |= once & m
                    once |= m
                if missing & ~once:
                    return "dead"
                single = missing & ~twice
                if single:
                    bit = single & -single
                    for i in units[u]:
                        if cand.get(i, 0) & bit:
                            return (i, bit)
        return None

    def rec():
        state["nodes"] += 1
        if node_limit is not None and state["nodes"] > node_limit:
            raise _Abort()
        if not empties:
            state["count"] += 1
            if state["first"] is None:
                state["first"] = g[:]
            return state["count"] >= limit

        cand = {}
        best_i, best_m, best_k = -1, 0, n + 1
        for i in empties:
            m = full & ~(rows[row_of[i]] | cols[col_of[i]] | boxes[box_of[i]])
            if not m:
                return False
            cand[i] = m
            k = popcount(m)
            if k < best_k:
                best_i, best_m, best_k = i, m, k
                if k == 1:
                    break

        options = None
        if best_k > 1:
            hs = find_hidden_single(cand)
            if hs == "dead":
                return False
            if hs is not None:
                options = [hs]
        if options is None:
            options = []
            m = best_m
            while m:
                bit = m & -m
                m ^= bit
                options.append((best_i, bit))
            if rng is not None:
                rng.shuffle(options)

        for i, bit in options:
            r, c, b = row_of[i], col_of[i], box_of[i]
            rows[r] |= bit
            cols[c] |= bit
            boxes[b] |= bit
            g[i] = bit.bit_length()
            empties.discard(i)
            stop = rec()
            empties.add(i)
            g[i] = 0
            rows[r] ^= bit
            cols[c] ^= bit
            boxes[b] ^= bit
            if stop:
                return True
        return False

    rec()
    return state["count"], state["first"]


def pattern_grid(geo, rng):
    """Pełna poprawna plansza ze wzoru + losowe przekształcenia zachowujące poprawność."""
    n, br, bc = geo.n, geo.br, geo.bc

    def shuffled(k):
        lst = list(range(k))
        rng.shuffle(lst)
        return lst

    rows = [band * br + r for band in shuffled(bc) for r in shuffled(br)]
    cols = [stack * bc + c for stack in shuffled(br) for c in shuffled(bc)]
    digits = shuffled(n)
    return [digits[(bc * (r % br) + r // br + c) % n] + 1 for r in rows for c in cols]


def generate_solution(geo, rng):
    """Losowa pełna plansza. Najpierw losowe przeszukiwanie, przy dużych N awaryjnie wzór."""
    for _ in range(3):
        try:
            cnt, sol = search(geo, [0] * geo.size, limit=1, rng=rng, node_limit=20 * geo.size)
            if cnt == 1:
                return sol
        except _Abort:
            pass
    return pattern_grid(geo, rng)


def logic_solve(geo, puzzle, max_level, out_grid=None):
    """
    Rozwiązuje łamigłówkę tak, jak człowiek – wyłącznie technikami do poziomu `max_level`
    (0 = latwy, 1 = sredni, 2 = trudny). Zawsze używa najprostszej techniki, która coś daje.
    Zwraca poziom najtrudniejszej użytej techniki albo None, jeśli logika nie wystarcza.
    Jeśli podano listę `out_grid`, po rozwiązaniu trafia do niej gotowa plansza.
    """
    n, full, size = geo.n, geo.full, geo.size
    row_of, col_of, box_of, peers = geo.row_of, geo.col_of, geo.box_of, geo.peers
    cand = [full] * size
    val = [0] * size

    def place(i, bit):
        if val[i]:
            return cand[i] == bit
        if not cand[i] & bit:
            return False
        val[i] = bit.bit_length()
        cand[i] = bit
        for q in peers[i]:
            if cand[q] & bit:
                if val[q]:
                    return False
                cand[q] &= ~bit
                if not cand[q]:
                    return False
        return True

    def elim(i, mask):
        if not val[i] and cand[i] & mask:
            cand[i] &= ~mask
            return True
        return False

    def bits(mask):
        while mask:
            b = mask & -mask
            mask ^= b
            yield b

    def singles():
        """Nagie i ukryte single aż do skutku. False = sprzeczność."""
        progress = True
        while progress:
            progress = False
            for i in range(size):
                if not val[i]:
                    c = cand[i]
                    if c & (c - 1) == 0:
                        if not c or not place(i, c):
                            return False
                        progress = True
            for unit in geo.units:
                once = twice = placed = 0
                for i in unit:
                    if val[i]:
                        placed |= cand[i]
                    else:
                        twice |= once & cand[i]
                        once |= cand[i]
                if (once | placed) != full:
                    return False
                for b in bits(once & ~twice & ~placed):
                    for i in unit:
                        if not val[i] and cand[i] & b:
                            if not place(i, b):
                                return False
                            progress = True
                            break
        return True

    def locked_candidates():
        changed = False
        for b, box in enumerate(geo.boxes):  # pointing
            for d in bits(full):
                cells = [i for i in box if not val[i] and cand[i] & d]
                if len(cells) < 2:
                    continue
                rs = {row_of[i] for i in cells}
                if len(rs) == 1:
                    for i in geo.rows[rs.pop()]:
                        if box_of[i] != b:
                            changed |= elim(i, d)
                cs = {col_of[i] for i in cells}
                if len(cs) == 1:
                    for i in geo.cols[cs.pop()]:
                        if box_of[i] != b:
                            changed |= elim(i, d)
        for lines, line_of in ((geo.rows, row_of), (geo.cols, col_of)):  # claiming
            for li, line in enumerate(lines):
                for d in bits(full):
                    cells = [i for i in line if not val[i] and cand[i] & d]
                    if len(cells) < 2:
                        continue
                    bs = {box_of[i] for i in cells}
                    if len(bs) == 1:
                        for i in geo.boxes[bs.pop()]:
                            if line_of[i] != li:
                                changed |= elim(i, d)
        return changed

    def subsets():
        changed = False
        for unit in geo.units:
            empties = [i for i in unit if not val[i]]
            for k in (2, 3):
                if len(empties) <= k:
                    continue
                # nagie podzbiory: k pól z łącznie k kandydatami
                small = [i for i in empties if popcount(cand[i]) <= k]
                for combo in itertools.combinations(small, k):
                    u = 0
                    for i in combo:
                        u |= cand[i]
                    if popcount(u) == k:
                        for i in empties:
                            if i not in combo:
                                changed |= elim(i, u)
                # ukryte podzbiory: k cyfr mieszczących się łącznie w k polach
                pos = {}
                for d in bits(full):
                    m = 0
                    for j, i in enumerate(empties):
                        if cand[i] & d:
                            m |= 1 << j
                    if 2 <= popcount(m) <= k:
                        pos[d] = m
                for combo in itertools.combinations(pos, k):
                    u = 0
                    dset = 0
                    for d in combo:
                        u |= pos[d]
                        dset |= d
                    if popcount(u) == k:
                        for j, i in enumerate(empties):
                            if u >> j & 1:
                                changed |= elim(i, full & ~dset)
                if changed:
                    return True
        return changed

    def fish():
        changed = False
        for d in bits(full):
            for lines, crosses, cross_of, line_of in ((geo.rows, geo.cols, col_of, row_of),
                                                      (geo.cols, geo.rows, row_of, col_of)):
                line_pos = []
                for li, line in enumerate(lines):
                    m = 0
                    for i in line:
                        if not val[i] and cand[i] & d:
                            m |= 1 << cross_of[i]
                    if 2 <= popcount(m) <= 3:
                        line_pos.append((li, m))
                for k in (2, 3):  # X-wing, Swordfish
                    for combo in itertools.combinations(line_pos, k):
                        u = 0
                        for _, m in combo:
                            u |= m
                        if popcount(u) == k:
                            used = {li for li, _ in combo}
                            for x in range(n):
                                if u >> x & 1:
                                    for i in crosses[x]:
                                        if line_of[i] not in used:
                                            changed |= elim(i, d)
                    if changed:
                        return True
        return changed

    def xy_wing():
        changed = False
        bival = {i for i in range(size) if not val[i] and popcount(cand[i]) == 2}
        for pv in bival:
            cp = cand[pv]
            wings = [x for x in peers[pv] if x in bival and popcount(cand[x] & cp) == 1]
            for x, y in itertools.combinations(wings, 2):
                cx, cy = cand[x], cand[y]
                if cx & cp == cy & cp:
                    continue
                c = cx & ~cp
                if c != cy & ~cp:
                    continue
                for i in peers[x] & peers[y]:
                    if i != pv:
                        changed |= elim(i, c)
                if changed:
                    return True
        return changed

    techniques = [(1, locked_candidates), (1, subsets), (2, fish), (2, xy_wing)]

    for i, v in enumerate(puzzle):
        if v and not place(i, 1 << (v - 1)):
            return None
    used = 0
    while True:
        if not singles():
            return None
        if all(val):
            if out_grid is not None:
                out_grid[:] = val
            return used
        for level, technique in techniques:
            if level <= max_level and technique():
                used = max(used, level)
                break
        else:
            return None


def grade(geo, puzzle):
    """Poziom trudności 0..3 (indeks w LEVELS). Zakłada, że łamigłówka ma jedno rozwiązanie."""
    level = logic_solve(geo, puzzle, 2)
    return 3 if level is None else level


def carve(geo, solution, rng, level, min_clues, symmetric, deadline):
    """
    Usuwa cyfry z pełnej planszy. Usunięcie zostaje tylko wtedy, gdy łamigłówka nadal ma
    jedno rozwiązanie i (dla poziomów < ekspert) da się ją rozwiązać technikami tego poziomu.
    """
    puzzle = solution[:]
    clues = geo.size
    cells = list(range(geo.size))
    rng.shuffle(cells)
    for i in cells:
        if clues <= min_clues or time.time() > deadline:
            break
        group = {i, geo.size - 1 - i} if symmetric else {i}
        if any(puzzle[k] == 0 for k in group):
            continue
        saved = {k: puzzle[k] for k in group}
        for k in group:
            puzzle[k] = 0
        if level < 3:
            # rozwiązanie wyłącznie logiką (poprawne wnioski) => rozwiązanie jest jedyne
            ok = logic_solve(geo, puzzle, level) is not None
        else:
            ok = search(geo, puzzle, limit=2)[0] == 1
        if ok:
            clues -= len(group)
        else:
            for k, v in saved.items():
                puzzle[k] = v
    return puzzle


def make_puzzle(geo, rng, level, min_clues, symmetric, deadline):
    """
    Generuje łamigłówkę o zadanym poziomie. Próbuje kolejnych plansz, aż poziom się zgodzi
    albo minie limit czasu – wtedy zwraca najbliższą znalezioną (prawdziwy poziom jest raportowany).
    """
    best = None
    while True:
        solution = generate_solution(geo, rng)
        puzzle = carve(geo, solution, rng, level, min_clues, symmetric, deadline)
        g = grade(geo, puzzle)
        if best is None or abs(g - level) < abs(best[2] - level):
            best = (puzzle, solution, g)
        if g == level or time.time() > deadline:
            return best


def verify(geo, puzzle, solution):
    """Niezależne sprawdzenie gotowej łamigłówki. Zwraca listę błędów (pusta = OK)."""
    errors = []
    n = geo.n
    expected = set(range(1, n + 1))
    if len(solution) != geo.size or len(puzzle) != geo.size:
        return ["zły rozmiar planszy"]
    for name, units in (("wiersz", geo.rows), ("kolumna", geo.cols), ("blok", geo.boxes)):
        for idx, unit in enumerate(units):
            if {solution[i] for i in unit} != expected:
                errors.append("rozwiązanie: %s %d nie zawiera każdego symbolu dokładnie raz"
                              % (name, idx + 1))
    for i, v in enumerate(puzzle):
        if v and v != solution[i]:
            errors.append("podpowiedź w polu (%d,%d) nie zgadza się z rozwiązaniem"
                          % (i // n + 1, i % n + 1))
    cnt, found = search(geo, puzzle, limit=2)
    if cnt == 0:
        errors.append("łamigłówka nie ma rozwiązania")
    elif cnt > 1:
        errors.append("łamigłówka ma więcej niż jedno rozwiązanie")
    elif found != solution:
        errors.append("jedyne rozwiązanie łamigłówki różni się od zapisanego")
    return errors


def format_grid(geo, grid):
    n, br, bc = geo.n, geo.br, geo.bc
    sep = "+" + "+".join("-" * (2 * bc + 1) for _ in range(br)) + "+"
    lines = []
    for r in range(n):
        if r % br == 0:
            lines.append(sep)
        parts = []
        for s in range(br):
            cells = grid[r * n + s * bc: r * n + (s + 1) * bc]
            parts.append(" " + " ".join(SYMBOLS[v - 1] if v else "." for v in cells) + " ")
        lines.append("|" + "|".join(parts) + "|")
    lines.append(sep)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# PDF – minimalny generator bez zewnętrznych bibliotek (czcionki Helvetica wbudowane w każdy
# czytnik PDF). Teksty w PDF są dobrane tak, by nie wymagały polskich znaków spoza CP1252.
# ---------------------------------------------------------------------------

# Szerokości glifów (w 1/1000 em) – potrzebne do wyśrodkowania symboli w polach.
_W_DIGIT = 556
_W_REG = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                  [667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833,
                   722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611]))
_W_BOLD = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                   [722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833,
                    722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611]))

A4 = (595.28, 841.89)


def _pdf_str(text):
    raw = text.encode("cp1252", errors="replace")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


class PdfDocument:
    """Bardzo prosty zapis PDF: strony z liniami i tekstem."""

    FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold"}

    def __init__(self, pagesize=A4):
        self.w, self.h = pagesize
        self.pages = []
        self.ops = None

    def new_page(self):
        self.ops = []
        self.pages.append(self.ops)

    def line(self, x1, y1, x2, y2, width):
        self.ops.append(b"%.2f w %.2f %.2f m %.2f %.2f l S" % (width, x1, y1, x2, y2))

    def rect(self, x, y, w, h, width):
        self.ops.append(b"%.2f w %.2f %.2f %.2f %.2f re S" % (width, x, y, w, h))

    def circle(self, x, y, r, fill, width=0.6, gray=0.2):
        k = 0.5523 * r  # przybliżenie okręgu krzywymi Béziera
        path = (b"%.2f %.2f m %.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f %.2f %.2f %.2f %.2f c "
                b"%.2f %.2f %.2f %.2f %.2f %.2f c %.2f %.2f %.2f %.2f %.2f %.2f c"
                % (x + r, y, x + r, y + k, x + k, y + r, x, y + r,
                   x - k, y + r, x - r, y + k, x - r, y,
                   x - r, y - k, x - k, y - r, x, y - r,
                   x + k, y - r, x + r, y - k, x + r, y))
        self.ops.append(b"%.3f g %.3f G %.2f w %s %s 0 g 0 G"
                        % (gray, gray, width, path, b"B" if fill else b"S"))

    def text(self, x, y, s, size, bold=False, gray=0.0):
        self.ops.append(b"BT %.3f g /%s %.2f Tf %.2f %.2f Td %s Tj ET"
                        % (gray, b"F2" if bold else b"F1", size, x, y, _pdf_str(s)))

    def save(self, path):
        objs = []  # treści obiektów; numer obiektu = indeks + 1

        def add(body):
            objs.append(body)
            return len(objs)

        catalog = add(None)
        pages_id = add(None)
        font_ids = {k: add(b"<< /Type /Font /Subtype /Type1 /BaseFont /%s "
                           b"/Encoding /WinAnsiEncoding >>" % v.encode())
                    for k, v in self.FONTS.items()}
        fonts = b" ".join(b"/%s %d 0 R" % (k.encode(), i) for k, i in font_ids.items())
        kids = []
        for ops in self.pages:
            stream = b"\n".join(ops)
            content = add(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] "
                            b"/Resources << /Font << %s >> >> /Contents %d 0 R >>"
                            % (pages_id, self.w, self.h, fonts, content)))
        objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
        objs[pages_id - 1] = (b"<< /Type /Pages /Kids [%s] /Count %d >>"
                              % (b" ".join(b"%d 0 R" % k for k in kids), len(kids)))

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += (b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, catalog, xref))
        with open(path, "wb") as f:
            f.write(out)


def draw_grid(pdf, geo, grid, x, y, side, bold):
    """Rysuje planszę o lewym dolnym rogu (x, y) i boku `side`."""
    n, br, bc = geo.n, geo.br, geo.bc
    cell = side / n
    thin, thick = max(0.3, min(0.6, cell / 40)), max(1.0, min(1.8, cell / 14))
    for k in range(1, n):
        if k % bc:  # cienkie linie pionowe
            pdf.line(x + k * cell, y, x + k * cell, y + side, thin)
        if k % br:  # cienkie linie poziome
            pdf.line(x, y + side - k * cell, x + side, y + side - k * cell, thin)
    for k in range(bc, n, bc):
        pdf.line(x + k * cell, y, x + k * cell, y + side, thick)
    for k in range(br, n, br):
        pdf.line(x, y + side - k * cell, x + side, y + side - k * cell, thick)
    pdf.rect(x, y, side, side, thick * 1.3)

    size = cell * 0.58
    widths = _W_BOLD if bold else _W_REG
    for i, v in enumerate(grid):
        if not v:
            continue
        sym = SYMBOLS[v - 1]
        w = widths.get(sym, _W_DIGIT) * size / 1000
        r, c = divmod(i, n)
        cx = x + (c + 0.5) * cell
        cy = y + side - (r + 0.5) * cell
        pdf.text(cx - w / 2, cy - 0.359 * size, sym, size, bold=bold)


def write_pdf(path, geo, results, with_solutions):
    """4 plansze na stronę (2x2); rozwiązania na osobnych stronach na końcu."""
    pdf = PdfDocument()
    W, H = pdf.w, pdf.h
    margin, gap, header, footer, titlebar = 40.0, 30.0, 18.0, 20.0, 26.0
    col_w = (W - 2 * margin - gap) / 2
    avail_h = H - 2 * margin - footer - titlebar
    side = min(col_w, (avail_h - gap) / 2 - header)
    block = header + side
    vgap = (avail_h - 2 * block) / 3  # równe odstępy nad, między i pod rzędami plansz
    slots = [(margin + col * (col_w + gap) + (col_w - side) / 2,
              H - margin - titlebar - vgap - row * (block + vgap))
             for row in range(2) for col in range(2)]

    def approx_width(text, size):
        return 0.52 * size * len(text)

    sections = [("Sudoku", "puzzle", True)]
    if with_solutions:
        sections.append(("Odpowiedzi", "solution", False))
    page_jobs = [(title, key, bold, start)
                 for title, key, bold in sections
                 for start in range(0, len(results), 4)]

    for page_no, (title, key, bold, start) in enumerate(page_jobs, 1):
        pdf.new_page()
        pdf.text(margin, H - margin - 16, title, 18, bold=True)
        for (sx, top), idx in zip(slots, range(start, min(start + 4, len(results)))):
            res = results[idx]
            pdf.text(sx, top - 13, "Sudoku %d" % (idx + 1), 12, bold=True)
            # poziom: kropki ●○○○ (łatwy) … ●●●● (ekspert)
            dx = sx + 1.15 * approx_width("Sudoku %d" % (idx + 1), 12) + 14
            for lv in range(len(LEVELS)):
                pdf.circle(dx + lv * 10, top - 8.8, 3.2, fill=lv <= res["level"])
            info = "podpowiedzi: %d" % res["clues"]
            pdf.text(sx + side - approx_width(info, 8.5), top - 12, info, 8.5, gray=0.35)
            draw_grid(pdf, geo, res[key], sx, top - header - side, side, bold)
        foot = "Strona %d / %d" % (page_no, len(page_jobs))
        pdf.text(W - margin - approx_width(foot, 8.5), margin - 10, foot, 8.5, gray=0.35)
    pdf.save(path)
    return len(page_jobs)


def normalize_level(text):
    """Akceptuje też polskie znaki i angielskie nazwy: łatwy/easy, średni/medium, ..."""
    t = text.strip().lower()
    for a, b in zip("łśąęóżźćń", "lsaeozzcn"):
        t = t.replace(a, b)
    aliases = {"easy": "latwy", "medium": "sredni", "hard": "trudny", "expert": "ekspert",
               "max": "ekspert", "1": "latwy", "2": "sredni", "3": "trudny", "4": "ekspert"}
    return aliases.get(t, t)


def parse_dims(args):
    if args.box:
        try:
            r, c = (int(x) for x in args.box.lower().split("x"))
        except ValueError:
            sys.exit("Błąd: --box podaj w formacie RxC, np. 2x3")
    else:
        n = args.size
        pairs = [(r, n // r) for r in range(2, int(n ** 0.5) + 1) if n % r == 0]
        if not pairs:
            sys.exit("Błąd: rozmiaru %d nie da się podzielić na prostokątne bloki "
                     "(potrzebne N = R*C, R,C >= 2, np. 4, 6, 8, 9, 10, 12, 16)." % n)
        r, c = pairs[-1]  # najbardziej "kwadratowe" bloki
    if r < 2 or c < 2:
        sys.exit("Błąd: wymiary bloku muszą wynosić co najmniej 2x2.")
    if r * c > MAX_N:
        sys.exit("Błąd: maksymalny rozmiar planszy to %d (ograniczenie symboli)." % MAX_N)
    return r, c


def main():
    p = argparse.ArgumentParser(description="Generator poprawnych sudoku o wybranych wymiarach "
                                            "(zawsze dokładnie jedno rozwiązanie).")
    g = p.add_mutually_exclusive_group()
    g.add_argument("-s", "--size", type=int, default=9,
                   help="bok planszy N (domyślnie 9); bloki dobierane automatycznie")
    g.add_argument("-b", "--box", help="wymiary bloku RxC, np. 2x3 (plansza 6x6)")
    p.add_argument("-d", "--difficulty", type=normalize_level, choices=LEVELS, default="sredni",
                   help="poziom trudności według potrzebnych technik (domyślnie: sredni)")
    p.add_argument("--clues", type=int,
                   help="nie schodź poniżej tylu podpowiedzi (domyślnie zależy od poziomu)")
    p.add_argument("-n", "--count", type=int, default=1, help="ile łamigłówek wygenerować")
    p.add_argument("--seed", type=int, help="ziarno losowania (powtarzalne wyniki)")
    p.add_argument("--no-symmetry", action="store_true",
                   help="usuwaj cyfry bez symetrii obrotowej (zwykle mniej podpowiedzi)")
    p.add_argument("--time-limit", type=float, default=60.0,
                   help="limit czasu (s) na jedną łamigłówkę (domyślnie 60)")
    p.add_argument("--no-solution", action="store_true", help="pomiń rozwiązania")
    p.add_argument("-o", "--output", default="sudoku.pdf",
                   help="plik PDF z łamigłówkami (domyślnie sudoku.pdf)")
    p.add_argument("--no-pdf", action="store_true", help="nie zapisuj PDF")
    p.add_argument("--print", action="store_true", help="wypisz też plansze w terminalu")
    p.add_argument("--json", action="store_true", help="wynik w formacie JSON na standardowe wyjście")
    args = p.parse_args()

    br, bc = parse_dims(args)
    geo = Geometry(br, bc)
    rng = random.Random(args.seed)
    level = LEVELS.index(args.difficulty)
    log = sys.stderr if args.json else sys.stdout
    if geo.n == 4 and level > 0:
        print("Uwaga: na planszy 4x4 każda łamigłówka z jednym rozwiązaniem jest łatwa – "
              "generuję poziom \"łatwy\".", file=log)
        level = 0
    min_clues = (args.clues if args.clues is not None
                 else round(MIN_CLUE_FRACTION[level] * geo.size))

    results = []
    for k in range(args.count):
        puzzle, solution, got = make_puzzle(geo, rng, level, min_clues, not args.no_symmetry,
                                            time.time() + args.time_limit)
        errors = verify(geo, puzzle, solution)
        if grade(geo, puzzle) != got:
            errors.append("niespójna ocena poziomu trudności")
        if errors:  # nie powinno się zdarzyć – ale nigdy nie wypisujemy wadliwej łamigłówki
            sys.exit("BŁĄD WERYFIKACJI łamigłówki %d:\n  " % (k + 1) + "\n  ".join(errors))
        clues = sum(1 for v in puzzle if v)
        results.append({"puzzle": puzzle, "solution": solution, "clues": clues, "level": got})

        note = ""
        if got != level:
            note = ("  (UWAGA: w limicie czasu nie udało się uzyskać poziomu \"%s\" – "
                    "zwiększ --time-limit)" % LEVEL_NAMES[level])
        print("Sudoku %d/%d  –  %dx%d, bloki %dx%d, poziom: %s, podpowiedzi: %d/%d  "
              "[zweryfikowane: poprawne, jedno rozwiązanie]%s"
              % (k + 1, args.count, geo.n, geo.n, br, bc, LEVEL_NAMES[got], clues, geo.size,
                 note), file=log)
        if args.print and not args.json:
            print(format_grid(geo, puzzle))
            if not args.no_solution:
                print("Rozwiązanie:")
                print(format_grid(geo, solution))
            print()

    if not args.no_pdf:
        pages = write_pdf(args.output, geo, results, not args.no_solution)
        word = ("strona" if pages == 1 else
                "strony" if pages % 10 in (2, 3, 4) and pages % 100 not in (12, 13, 14) else "stron")
        print("Zapisano PDF: %s  (%d %s, 4 plansze na stronę)"
              % (os.path.abspath(args.output), pages, word), file=sys.stderr if args.json else sys.stdout)

    if args.json:
        n = geo.n
        out = {"size": n, "box_rows": br, "box_cols": bc, "puzzles": [
            {"clues": r["clues"], "level": LEVELS[r["level"]],
             "puzzle": [r["puzzle"][i * n:(i + 1) * n] for i in range(n)],
             **({} if args.no_solution else
                {"solution": [r["solution"][i * n:(i + 1) * n] for i in range(n)]})}
            for r in results]}
        print(json.dumps(out))


if __name__ == "__main__":
    main()
