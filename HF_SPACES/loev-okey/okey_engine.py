#!/usr/bin/env python3
"""
Pure Python 3 Turkish Duz Okey Rules Engine & Smart AI Bot (0 external dependencies).
- 106 tiles: 4 colors x 1..13 x 2 + 2 Fake Okey.
- Exact winning hand validator (Perler: runs+sets including 12-13-1 wrap, and 7 Cift) with Joker backtracking.
- Auto-sort helpers (Per Diz / Cift Diz) & smart bot draw/discard logic.
"""
from collections import Counter
import random

COLORS = ("red", "black", "blue", "yellow")


def make_deck() -> list[dict]:
    deck = []
    tid = 1
    for _ in range(2):
        for c in COLORS:
            for n in range(1, 14):
                deck.append({"id": tid, "color": c, "num": n, "fake": False})
                tid += 1
    for _ in range(2):
        deck.append({"id": tid, "color": "fake", "num": 0, "fake": True})
        tid += 1
    return deck


def compute_okey(gosterge: dict) -> tuple[str, int]:
    return gosterge["color"], (gosterge["num"] % 13) + 1


def is_joker(tile: dict, okey_color: str, okey_num: int) -> bool:
    return (not tile["fake"]) and tile["color"] == okey_color and tile["num"] == okey_num


def effective_key(tile: dict, okey_color: str, okey_num: int) -> tuple[str, int]:
    """Fake okey acts as the normal tile of (okey_color, okey_num)."""
    if tile["fake"]:
        return (okey_color, okey_num)
    return (tile["color"], tile["num"])


def is_winning_7_pairs(tiles: list[dict], okey_color: str, okey_num: int) -> bool:
    if len(tiles) != 14:
        return False
    jokers = 0
    cnt = Counter()
    for t in tiles:
        if is_joker(t, okey_color, okey_num):
            jokers += 1
        else:
            cnt[effective_key(t, okey_color, okey_num)] += 1
    singles = sum(v % 2 for v in cnt.values())
    return singles <= jokers and (jokers - singles) % 2 == 0


def _solve_runs_sets(counts: Counter, jokers: int, memo: dict) -> bool:
    rem = sum(counts.values())
    if rem == 0:
        return jokers == 0 or jokers >= 3
    key = (tuple(sorted((k, v) for k, v in counts.items() if v > 0)), jokers)
    if key in memo:
        return memo[key]

    # Pick first non-zero tile (color, num)
    first = min(k for k, v in counts.items() if v > 0)
    c0, n0 = first

    # 1. Try SAME-NUMBER SETS of size 3 or 4 (distinct colors)
    other_colors = [c for c in COLORS if c != c0]
    # Generate subsets of other colors of size 2 or 3
    for need_total in (3, 4):
        need_others = need_total - 1
        # Choose which other colors we take from real tiles vs jokers
        avail = [c for c in other_colors if counts[(c, n0)] > 0]
        # Try using k real tiles from avail + (need_others - k) jokers
        from itertools import combinations
        for r_cnt in range(min(len(avail), need_others), -1, -1):
            j_need = need_others - r_cnt
            if j_need > jokers:
                continue
            for comb in combinations(avail, r_cnt):
                counts[first] -= 1
                for oc in comb:
                    counts[(oc, n0)] -= 1
                if _solve_runs_sets(counts, jokers - j_need, memo):
                    memo[key] = True
                    counts[first] += 1
                    for oc in comb:
                        counts[(oc, n0)] += 1
                    return True
                counts[first] += 1
                for oc in comb:
                    counts[(oc, n0)] += 1

    # 2. Try SAME-COLOR RUNS containing n0 (length 3..13, including 12-13-1 wrap!)
    for length in range(3, 14):
        starts = list(range(max(1, n0 - length + 1), min(n0, 14 - length + 1) + 1))
        if n0 == 1 and (15 - length) >= 2:
            starts.append(15 - length)  # e.g. length=3 -> 12,13,1!
        for start in starts:
            seq_nums = [(x if x <= 13 else 1) for x in range(start, start + length)]
            if len(set(seq_nums)) != length:
                continue
            if n0 not in seq_nums:
                continue
            j_need = 0
            used = []
            for num in seq_nums:
                k = (c0, num)
                if counts[k] > 0:
                    counts[k] -= 1
                    used.append(k)
                else:
                    j_need += 1
            if j_need <= jokers:
                if _solve_runs_sets(counts, jokers - j_need, memo):
                    for k in used:
                        counts[k] += 1
                    memo[key] = True
                    return True
            for k in used:
                counts[k] += 1

    memo[key] = False
    return False


def is_winning_hand_14(tiles: list[dict], okey_color: str, okey_num: int) -> tuple[bool, str]:
    if len(tiles) != 14:
        return False, ""
    if is_winning_7_pairs(tiles, okey_color, okey_num):
        return True, "7 Çift!"
    jokers = 0
    counts = Counter()
    for t in tiles:
        if is_joker(t, okey_color, okey_num):
            jokers += 1
        else:
            counts[effective_key(t, okey_color, okey_num)] += 1
    if _solve_runs_sets(counts, jokers, {}):
        return True, "Perler Tam!"
    return False, ""


def auto_sort_runs(tiles: list[dict], okey_color: str, okey_num: int) -> list[dict]:
    """Groups tiles cleanly by color & ascending number, placing Okey jokers at the end."""
    jokers = [t for t in tiles if is_joker(t, okey_color, okey_num)]
    normal = [t for t in tiles if not is_joker(t, okey_color, okey_num)]
    c_ord = {c: i for i, c in enumerate(COLORS)}
    normal.sort(key=lambda t: (c_ord.get(effective_key(t, okey_color, okey_num)[0], 9), effective_key(t, okey_color, okey_num)[1]))
    return normal + jokers


def auto_sort_pairs(tiles: list[dict], okey_color: str, okey_num: int) -> list[dict]:
    """Groups identical pairs first, then remaining singles, then Okey jokers."""
    jokers = [t for t in tiles if is_joker(t, okey_color, okey_num)]
    normal = [t for t in tiles if not is_joker(t, okey_color, okey_num)]
    cnt = Counter(effective_key(t, okey_color, okey_num) for t in normal)
    pairs = [t for t in normal if cnt[effective_key(t, okey_color, okey_num)] >= 2]
    singles = [t for t in normal if cnt[effective_key(t, okey_color, okey_num)] == 1]
    pairs.sort(key=lambda t: effective_key(t, okey_color, okey_num))
    singles.sort(key=lambda t: effective_key(t, okey_color, okey_num))
    return pairs + singles + jokers


def _tile_synergy(tile: dict, hand: list[dict], okey_color: str, okey_num: int) -> int:
    if is_joker(tile, okey_color, okey_num):
        return 1000
    c, n = effective_key(tile, okey_color, okey_num)
    score = 0
    same_color = set()
    same_num = set()
    for other in hand:
        if other["id"] == tile["id"] or is_joker(other, okey_color, okey_num):
            continue
        oc, on = effective_key(other, okey_color, okey_num)
        if oc == c:
            same_color.add(on)
        if on == n and oc != c:
            same_num.add(oc)
        if oc == c and on == n:
            score += 4  # pair value
    if (n - 1) in same_color or (n == 1 and 13 in same_color):
        score += 18
    if (n + 1) in same_color or (n == 13 and 1 in same_color):
        score += 18
    if (n - 2) in same_color or (n + 2) in same_color:
        score += 6
    score += len(same_num) * 16
    return score


def bot_choose_draw(hand14: list[dict], left_discard: dict | None, okey_color: str, okey_num: int) -> str:
    if left_discard is None:
        return "deck"
    if is_joker(left_discard, okey_color, okey_num):
        return "left"
    # Take left discard if it creates an immediate win or high synergy!
    test15 = hand14 + [left_discard]
    for i in range(len(test15)):
        rem = test15[:i] + test15[i + 1 :]
        ok, _ = is_winning_hand_14(rem, okey_color, okey_num)
        if ok:
            return "left"
    if _tile_synergy(left_discard, hand14, okey_color, okey_num) >= 28:
        return "left"
    return "deck"


def bot_choose_discard(hand15: list[dict], okey_color: str, okey_num: int) -> tuple[int, bool]:
    """Returns (tile_id_to_discard, should_finish)."""
    # 1. Check if discarding any tile wins immediately (prefer discarding Okey joker for 2x!)
    win_candidates = []
    for i, t in enumerate(hand15):
        rem = hand15[:i] + hand15[i + 1 :]
        ok, _ = is_winning_hand_14(rem, okey_color, okey_num)
        if ok:
            win_candidates.append((1 if is_joker(t, okey_color, okey_num) else 0, t["id"]))
    if win_candidates:
        win_candidates.sort(reverse=True)
        return win_candidates[0][1], True

    # 2. Discard lowest-synergy tile (never discard Okey joker unless forced)
    scored = [(_tile_synergy(t, hand15, okey_color, okey_num), random.random(), t["id"]) for t in hand15]
    scored.sort()
    return scored[0][2], False


if __name__ == "__main__":
    d = make_deck()
    assert len(d) == 106, f"Expected 106 tiles, got {len(d)}"
    assert compute_okey({"color": "red", "num": 13, "fake": False}) == ("red", 1)
    assert compute_okey({"color": "blue", "num": 7, "fake": False}) == ("blue", 8)

    # Valid runs + sets + 12-13-1 wrap + joker
    h_win = [
        {"id": 1, "color": "red", "num": 12, "fake": False},
        {"id": 2, "color": "red", "num": 13, "fake": False},
        {"id": 3, "color": "red", "num": 1, "fake": False},
        {"id": 4, "color": "blue", "num": 5, "fake": False},
        {"id": 5, "color": "black", "num": 5, "fake": False},
        {"id": 6, "color": "yellow", "num": 5, "fake": False},
        {"id": 7, "color": "yellow", "num": 6, "fake": False},
        {"id": 8, "color": "yellow", "num": 7, "fake": False},
        {"id": 9, "color": "yellow", "num": 8, "fake": False},
        {"id": 10, "color": "yellow", "num": 9, "fake": False},
        {"id": 11, "color": "black", "num": 10, "fake": False},
        {"id": 12, "color": "black", "num": 11, "fake": False},
        {"id": 13, "color": "blue", "num": 8, "fake": False},  # OKEY JOKER!
        {"id": 14, "color": "black", "num": 12, "fake": False},
    ]
    ok, kind = is_winning_hand_14(h_win, "blue", 8)
    assert ok, "Expected valid runs+sets win!"

    # Valid 7 pairs
    h_pairs = [{"id": i, "color": "red", "num": (i // 2) + 1, "fake": False} for i in range(14)]
    ok2, kind2 = is_winning_hand_14(h_pairs, "blue", 8)
    assert ok2 and "Çift" in kind2, "Expected 7 pairs win!"

    # Invalid hand
    h_bad = [{"id": i, "color": COLORS[i % 4], "num": (i % 13) + 1, "fake": False} for i in range(14)]
    ok3, _ = is_winning_hand_14(h_bad, "blue", 8)
    assert not ok3, "Expected invalid hand rejection!"
    print("OKEY_ENGINE_SELF_TEST_OK (106 tiles, runs+sets, 12-13-1 wrap, joker, 7-cift verified!)")
