#!/usr/bin/env python3
"""
Ultra-Lightweight Turkish Online Okey Server (Pure Python 3 Stdlib, 0 pip dependencies, ~18 MB RAM!).
- Browser device_id + secret token board recognition (zero IP reliance, unique nicknames, 6-char recovery PIN).
- Phase-1 instant real-player matchmaking + Live Active Tables Radar.
- ENABLE_BACKFILL_BOTS = False toggle (flip to True in Phase 2 after 5-6 days!).
- Manual 'Botlarla Doldur' button for instant solo testing.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import json
import os
import random
import secrets
import threading
import time

from okey_engine import (
    auto_sort_pairs,
    auto_sort_runs,
    bot_choose_discard,
    bot_choose_draw,
    compute_okey,
    is_joker,
    is_winning_hand_14,
    make_deck,
)

ROOT = Path(__file__).resolve().parent
UI_FILE = ROOT / "ui" / "index.html"
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT)))
PLAYERS_FILE = DATA_DIR / "players.json"
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8780"))

# Phase-1: False (100% real players first 5-6 days; flip to True in Phase-2!)
ENABLE_BACKFILL_BOTS = False
BOT_NAMES = ["Kuzey", "Poyraz", "Demir", "Rüzgar", "Kartal", "Aras", "Miraç", "Efe07", "Pars", "Yaman"]

LOCK = threading.RLock()
PLAYERS: dict[str, dict] = {}  # device_id -> {nickname, token, recovery, wins, points}
ROOMS: dict[str, dict] = {}


def load_players():
    global PLAYERS
    if PLAYERS_FILE.exists():
        try:
            PLAYERS = json.loads(PLAYERS_FILE.read_text(encoding="utf-8"))
        except Exception:
            PLAYERS = {}


def save_players():
    tmp = PLAYERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(PLAYERS, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PLAYERS_FILE)


def auth_player(device_id: str, token: str) -> dict | None:
    p = PLAYERS.get(device_id)
    if p and p.get("token") == token:
        return p
    return None


def start_new_round(room: dict):
    deck = make_deck()
    random.shuffle(deck)
    # Pick non-fake tile as gosterge
    g_idx = next(i for i, t in enumerate(deck) if not t["fake"])
    gosterge = deck.pop(g_idx)
    okey_color, okey_num = compute_okey(gosterge)

    starter = room.get("round_num", 0) % 4
    hands = [[] for _ in range(4)]
    for s in range(4):
        cnt = 15 if s == starter else 14
        hands[s] = [deck.pop() for _ in range(cnt)]

    room["status"] = "playing"
    room["round_num"] = room.get("round_num", 0) + 1
    room["deck"] = deck
    room["gosterge"] = gosterge
    room["okey_color"] = okey_color
    room["okey_num"] = okey_num
    room["hands"] = hands
    room["discards"] = [[] for _ in range(4)]
    room["turn"] = starter
    room["phase"] = "discard"  # starter has 15 tiles -> must discard first!
    room["winner"] = None
    room["win_reason"] = ""
    room["last_action"] = f"Yeni el başladı! Gösterge: {gosterge['color']} {gosterge['num']}"
    room["updated_at"] = time.time()


def create_room(host_did: str, host_nick: str) -> dict:
    rid = f"M{random.randint(100, 999)}"
    while rid in ROOMS:
        rid = f"M{random.randint(100, 999)}"
    room = {
        "id": rid,
        "seats": [
            {"device_id": host_did, "nickname": host_nick, "is_bot": False, "score": 0},
            None,
            None,
            None,
        ],
        "status": "waiting",
        "round_num": 0,
        "deck": [],
        "gosterge": None,
        "okey_color": "",
        "okey_num": 0,
        "hands": [[], [], [], []],
        "discards": [[], [], [], []],
        "turn": 0,
        "phase": "draw",
        "winner": None,
        "win_reason": "",
        "last_action": f"{host_nick} masayı açtı, oyuncular bekleniyor...",
        "created_at": time.time(),
        "updated_at": time.time(),
        "human_seen": {host_did: time.time()},
        "chat": [],
        "chat_seq": 0,
        "chat_last": {},
    }
    ROOMS[rid] = room
    return room


def leave_room(room: dict, did: str):
    seat = seat_of(room, did)
    room.get("human_seen", {}).pop(did, None)
    if seat >= 0:
        nick = room["seats"][seat]["nickname"]
        if room["status"] == "waiting":
            room["seats"][seat] = None
            room["last_action"] = f"{nick} masadan ayrıldı."
        else:
            # If other humans remain, replace departing player with a bot so game continues;
            # if no humans remain, the whole room is deleted immediately below.
            room["seats"][seat]["is_bot"] = True
            room["seats"][seat]["device_id"] = f"bot_{room['id']}_{seat}"
            room["last_action"] = f"{nick} ayrıldı (bot devraldı)."
        room["updated_at"] = time.time()
    has_human = any(s is not None and not s["is_bot"] for s in room["seats"])
    if not has_human:
        ROOMS.pop(room["id"], None)


def prune_dead_rooms(now: float):
    # Remove humans who stopped polling for >20s (tab closed/offline) and delete 0-human rooms
    for room in list(ROOMS.values()):
        seen = room.setdefault("human_seen", {})
        for s in list(room["seats"]):
            if s and not s["is_bot"]:
                last = seen.get(s["device_id"], room["created_at"])
                if now - last > 20.0:
                    leave_room(room, s["device_id"])
                    if room["id"] not in ROOMS:
                        break
        if room["id"] in ROOMS and not any(s is not None and not s["is_bot"] for s in room["seats"]):
            ROOMS.pop(room["id"], None)


def seat_of(room: dict, device_id: str) -> int:
    for i, s in enumerate(room["seats"]):
        if s and s["device_id"] == device_id:
            return i
    return -1


def fill_room_with_bots(room: dict):
    used = {s["nickname"] for s in room["seats"] if s}
    pool = [n for n in BOT_NAMES if n not in used]
    random.shuffle(pool)
    for i in range(4):
        if room["seats"][i] is None:
            bname = pool.pop() if pool else f"Oyuncu{random.randint(10, 99)}"
            room["seats"][i] = {
                "device_id": f"bot_{room['id']}_{i}",
                "nickname": bname,
                "is_bot": True,
                "score": 0,
            }
    if room["status"] == "waiting":
        start_new_round(room)


def do_draw(room: dict, seat: int, source: str) -> tuple[bool, str]:
    if room["status"] != "playing" or room["turn"] != seat or room["phase"] != "draw":
        return False, "Şu an taş çekme sırası sende değil."
    left_seat = (seat + 3) % 4
    if source == "left" and room["discards"][left_seat]:
        tile = room["discards"][left_seat].pop()
        src_txt = "soldan"
    else:
        if not room["deck"]:
            room["status"] = "finished"
            room["winner"] = "Berabere (Deste Bitti)"
            room["win_reason"] = "Ortadaki taşlar bitti!"
            return True, "Deste bitti"
        tile = room["deck"].pop()
        src_txt = "desteden"
    room["hands"][seat].append(tile)
    room["phase"] = "discard"
    room["last_action"] = f"{room['seats'][seat]['nickname']} {src_txt} taş çekti."
    room["updated_at"] = time.time()
    return True, "ok"


def do_discard(room: dict, seat: int, tile_id: int, finish: bool) -> tuple[bool, str]:
    if room["status"] != "playing" or room["turn"] != seat or room["phase"] != "discard":
        return False, "Şu an taş atma sırası sende değil."
    hand = room["hands"][seat]
    idx = next((i for i, t in enumerate(hand) if t["id"] == tile_id), -1)
    if idx < 0:
        return False, "Seçilen taş elinde yok."

    if finish:
        rem14 = hand[:idx] + hand[idx + 1 :]
        ok, kind = is_winning_hand_14(rem14, room["okey_color"], room["okey_num"])
        if not ok:
            return False, "Elindeki 14 taş henüz geçerli Per veya 7 Çift değil!"
        discarded = hand.pop(idx)
        mult = 2 if is_joker(discarded, room["okey_color"], room["okey_num"]) else 1
        pts = (4 if "Çift" in kind else 2) * mult
        room["seats"][seat]["score"] += pts
        did = room["seats"][seat]["device_id"]
        if did in PLAYERS:
            PLAYERS[did]["wins"] = PLAYERS[did].get("wins", 0) + 1
            PLAYERS[did]["points"] = PLAYERS[did].get("points", 0) + pts
            save_players()
        room["status"] = "finished"
        room["winner"] = room["seats"][seat]["nickname"]
        room["win_reason"] = f"{kind}{' (OKEY ATTI x2!)' if mult == 2 else ''} (+{pts} puan)"
        room["last_action"] = f"🏆 {room['winner']} OKEYİ BİTİRDİ! {room['win_reason']}"
        room["updated_at"] = time.time()
        return True, "win"

    discarded = hand.pop(idx)
    room["discards"][seat].append(discarded)
    room["turn"] = (seat + 1) % 4
    room["phase"] = "draw"
    room["last_action"] = f"{room['seats'][seat]['nickname']} taş attı."
    room["updated_at"] = time.time()
    return True, "ok"


def bot_background_loop():
    while True:
        time.sleep(1.1)
        with LOCK:
            now = time.time()
            prune_dead_rooms(now)
            for room in list(ROOMS.values()):
                if room["status"] == "waiting" and ENABLE_BACKFILL_BOTS:
                    if now - room["created_at"] >= 25.0:
                        fill_room_with_bots(room)
                elif room["status"] == "playing":
                    seat = room["turn"]
                    p = room["seats"][seat]
                    if p and p["is_bot"] and (now - room["updated_at"]) >= 1.1:
                        if room["phase"] == "draw":
                            left_s = (seat + 3) % 4
                            left_t = room["discards"][left_s][-1] if room["discards"][left_s] else None
                            src = bot_choose_draw(room["hands"][seat], left_t, room["okey_color"], room["okey_num"])
                            do_draw(room, seat, src)
                        else:
                            tid, fin = bot_choose_discard(room["hands"][seat], room["okey_color"], room["okey_num"])
                            do_discard(room, seat, tid, fin)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, ctype: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict):
        self._send(code, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(n) if n > 0 else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            if UI_FILE.exists():
                self._send(200, "text/html; charset=utf-8", UI_FILE.read_bytes())
            else:
                self._send(404, "text/plain", b"ui/index.html missing")
            return

        if parsed.path == "/api/lobby":
            with LOCK:
                prune_dead_rooms(time.time())
                rooms_out = []
                for r in ROOMS.values():
                    filled = sum(1 for s in r["seats"] if s is not None)
                    has_bot = any(s is not None and s["is_bot"] for s in r["seats"])
                    rooms_out.append({
                        "id": r["id"],
                        "status": r["status"],
                        "players": [s["nickname"] for s in r["seats"] if s],
                        "count": filled,
                        "needs": 4 - filled,
                        "has_bot": has_bot,
                    })
                top_board = sorted(
                    [{"nickname": p["nickname"], "wins": p.get("wins", 0), "points": p.get("points", 0)} for p in PLAYERS.values()],
                    key=lambda x: (-x["points"], -x["wins"]),
                )[:10]
            self._json(200, {"rooms": rooms_out, "leaderboard": top_board})
            return

        if parsed.path == "/api/room/state":
            qs = parse_qs(parsed.query)
            rid = qs.get("room_id", [""])[0]
            did = qs.get("device_id", [""])[0]
            with LOCK:
                room = ROOMS.get(rid)
                if not room:
                    self._json(404, {"error": "Masa bulunamadı"})
                    return
                my_seat = seat_of(room, did)
                if my_seat >= 0 and not room["seats"][my_seat]["is_bot"]:
                    room.setdefault("human_seen", {})[did] = time.time()
                seats_pub = []
                for i in range(4):
                    s = room["seats"][i]
                    last_d = room["discards"][i][-1] if room["discards"][i] else None
                    seats_pub.append({
                        "seat": i,
                        "nickname": s["nickname"] if s else "Boş Koltuk",
                        "is_bot": s["is_bot"] if s else False,
                        "occupied": s is not None,
                        "score": s["score"] if s else 0,
                        "tile_count": len(room["hands"][i]),
                        "last_discard": last_d,
                    })
                out = {
                    "id": room["id"],
                    "status": room["status"],
                    "my_seat": my_seat,
                    "my_hand": room["hands"][my_seat] if my_seat >= 0 else [],
                    "seats": seats_pub,
                    "gosterge": room["gosterge"],
                    "okey_color": room["okey_color"],
                    "okey_num": room["okey_num"],
                    "deck_count": len(room["deck"]),
                    "turn": room["turn"],
                    "phase": room["phase"],
                    "winner": room["winner"],
                    "win_reason": room["win_reason"],
                    "last_action": room["last_action"],
                    "chat": room.get("chat", [])[-35:],
                }
            self._json(200, out)
            return

        self._send(404, "text/plain", b"Not Found")

    def do_POST(self):
        parsed = urlparse(self.path)
        body = self._read_json()

        if parsed.path == "/api/register":
            nick = str(body.get("nickname", "")).strip()[:18]
            did = str(body.get("device_id", "")).strip()
            tok = str(body.get("token", "")).strip()
            with LOCK:
                if did and tok and auth_player(did, tok):
                    p = PLAYERS[did]
                    self._json(200, {"device_id": did, "token": tok, "nickname": p["nickname"], "recovery": p["recovery"]})
                    return
                if len(nick) < 2:
                    self._json(400, {"error": "Takma ad en az 2 karakter olmalı."})
                    return
                # If another stale entry holds this nickname while NOT in any active room, allow same-device/offline reclaim
                active_dids = {
                    s["device_id"]
                    for rm in ROOMS.values()
                    for s in rm["seats"]
                    if s is not None and not s["is_bot"]
                }
                for existing_did, existing_p in list(PLAYERS.items()):
                    if existing_p["nickname"].lower() == nick.lower():
                        if existing_did in active_dids:
                            self._json(409, {"error": "Bu takma ad şu an bir masada oynuyor!"})
                            return
                        # Reclaim offline nickname cleanly (prevents lockouts after Render restarts)
                        del PLAYERS[existing_did]
                # Preserve client's device_id/token after Render cold restarts so localStorage never desyncs!
                new_did = did if (len(did) >= 12 and did not in PLAYERS) else secrets.token_hex(12)
                new_tok = tok if len(tok) >= 16 else secrets.token_hex(16)
                rec = secrets.token_hex(3).upper()
                PLAYERS[new_did] = {"nickname": nick, "token": new_tok, "recovery": rec, "wins": 0, "points": 0}
                save_players()
            self._json(200, {"device_id": new_did, "token": new_tok, "nickname": nick, "recovery": rec})
            return

        did = str(body.get("device_id", ""))
        tok = str(body.get("token", ""))
        with LOCK:
            player = auth_player(did, tok)
            if not player:
                self._json(401, {"error": "Önce tahta takma adını kaydet!"})
                return

            if parsed.path == "/api/quickplay":
                prune_dead_rooms(time.time())
                # Check if already in a room
                for r in ROOMS.values():
                    if seat_of(r, did) >= 0:
                        r.setdefault("human_seen", {})[did] = time.time()
                        self._json(200, {"room_id": r["id"]})
                        return
                # Phase-1: Join first waiting human room with an empty seat immediately!
                for r in ROOMS.values():
                    if r["status"] == "waiting":
                        for i in range(4):
                            if r["seats"][i] is None:
                                r["seats"][i] = {"device_id": did, "nickname": player["nickname"], "is_bot": False, "score": 0}
                                r.setdefault("human_seen", {})[did] = time.time()
                                r["updated_at"] = time.time()
                                r["last_action"] = f"{player['nickname']} masaya oturdu!"
                                if all(s is not None for s in r["seats"]):
                                    start_new_round(r)
                                self._json(200, {"room_id": r["id"]})
                                return
                # Phase-2: Take over a bot seat in any active human room (waiting, playing, or round_over)!
                for r in ROOMS.values():
                    has_human = any(s is not None and not s["is_bot"] for s in r["seats"])
                    if not has_human:
                        continue
                    for i in range(4):
                        s = r["seats"][i]
                        if s is not None and s["is_bot"]:
                            old_bot = s["nickname"]
                            r["seats"][i] = {"device_id": did, "nickname": player["nickname"], "is_bot": False, "score": 0}
                            r.setdefault("human_seen", {})[did] = time.time()
                            r["updated_at"] = time.time()
                            r["last_action"] = f"{player['nickname']} ({old_bot} yerine) masaya oturdu!"
                            self._json(200, {"room_id": r["id"]})
                            return
                r = create_room(did, player["nickname"])
                self._json(200, {"room_id": r["id"]})
                return

            if parsed.path == "/api/room/leave":
                rid = str(body.get("room_id", ""))
                room = ROOMS.get(rid)
                if room:
                    leave_room(room, did)
                self._json(200, {"ok": True})
                return

            rid = str(body.get("room_id", ""))
            room = ROOMS.get(rid)
            if not room:
                self._json(404, {"error": "Masa bulunamadı"})
                return
            my_seat = seat_of(room, did)
            if my_seat < 0:
                # Allow joining specific room: empty seat first, or take over a bot seat!
                if parsed.path == "/api/room/join":
                    if room["status"] == "waiting":
                        for i in range(4):
                            if room["seats"][i] is None:
                                room["seats"][i] = {"device_id": did, "nickname": player["nickname"], "is_bot": False, "score": 0}
                                room.setdefault("human_seen", {})[did] = time.time()
                                room["updated_at"] = time.time()
                                room["last_action"] = f"{player['nickname']} masaya oturdu!"
                                if all(s is not None for s in room["seats"]):
                                    start_new_round(room)
                                self._json(200, {"ok": True, "room_id": room["id"]})
                                return
                    for i in range(4):
                        s = room["seats"][i]
                        if s is not None and s["is_bot"]:
                            old_bot = s["nickname"]
                            room["seats"][i] = {"device_id": did, "nickname": player["nickname"], "is_bot": False, "score": 0}
                            room.setdefault("human_seen", {})[did] = time.time()
                            room["updated_at"] = time.time()
                            room["last_action"] = f"{player['nickname']} ({old_bot} yerine) masaya oturdu!"
                            self._json(200, {"ok": True, "room_id": room["id"]})
                            return
                self._json(403, {"error": "Bu masada oturmuyorsun"})
                return

            if parsed.path == "/api/room/fill_bots":
                fill_room_with_bots(room)
                self._json(200, {"ok": True})
                return
            if parsed.path == "/api/room/new_round":
                if all(s is not None for s in room["seats"]):
                    start_new_round(room)
                    self._json(200, {"ok": True})
                else:
                    self._json(400, {"error": "Önce 4 koltuk dolmalı (veya Botlarla Doldur)."})
                return
            if parsed.path == "/api/room/draw":
                ok, msg = do_draw(room, my_seat, str(body.get("source", "deck")))
                self._json(200 if ok else 400, {"ok": ok, "error": "" if ok else msg})
                return
            if parsed.path == "/api/room/discard":
                ok, msg = do_discard(room, my_seat, int(body.get("tile_id", -1)), bool(body.get("finish", False)))
                self._json(200 if ok else 400, {"ok": ok, "error": "" if ok else msg})
                return
            if parsed.path == "/api/room/sort":
                mode = str(body.get("mode", "runs"))
                if mode == "pairs":
                    room["hands"][my_seat] = auto_sort_pairs(room["hands"][my_seat], room["okey_color"], room["okey_num"])
                else:
                    room["hands"][my_seat] = auto_sort_runs(room["hands"][my_seat], room["okey_color"], room["okey_num"])
                self._json(200, {"ok": True})
                return
            if parsed.path == "/api/room/chat":
                now = time.time()
                last_t = room.setdefault("chat_last", {}).get(did, 0.0)
                if now - last_t < 0.7:
                    self._json(429, {"ok": False, "error": "Çok hızlı yazıyorsun, 1 sn bekle."})
                    return
                txt = " ".join(str(body.get("text", "")).strip().split())[:140]
                if not txt:
                    self._json(400, {"ok": False, "error": "Boş mesaj gönderilemez."})
                    return
                room["chat_last"][did] = now
                room["chat_seq"] = room.get("chat_seq", 0) + 1
                msg = {
                    "id": room["chat_seq"],
                    "sender": room["seats"][my_seat]["nickname"],
                    "seat": my_seat,
                    "text": txt,
                    "ts": int(now),
                }
                chat_list = room.setdefault("chat", [])
                chat_list.append(msg)
                if len(chat_list) > 60:
                    del chat_list[:-60]
                self._json(200, {"ok": True, "msg": msg})
                return

        self._send(404, "text/plain", b"Not Found")


if __name__ == "__main__":
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    load_players()
    threading.Thread(target=bot_background_loop, daemon=True).start()
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"[LOEV-OKEY] Pure Python Okey Server ready at http://{HOST}:{PORT} (BackfillBots={ENABLE_BACKFILL_BOTS})", flush=True)
    srv.serve_forever()
