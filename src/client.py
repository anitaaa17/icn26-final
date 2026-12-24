"""S06: TLS lobby, READY, verified shots and final reveal."""
from __future__ import annotations

import argparse
from collections import deque
import queue
import random
import csv
import pathlib
import sys
import threading
import time

import commitment
import config
import netproto
import rules
import ui_terminal as ui

PROTOCOL_VERSION = 1


class QuitRequested(Exception):
    """玩家在輸入提示打了 quit。"""


class Forfeited(Exception):
    """收到對手的 FORFEIT。"""

    def __init__(self, reason, detail):
        super().__init__(reason, detail)
        self.reason = reason
        self.detail = detail


class OpponentLeft(ConnectionError):
    """server 通知對手斷線。"""


class MoveTimeout(Exception):
    """等對手等太久。"""


def make_input(client):
    """包住 input()：處理 quit，以及打字期間對局已經結束的情況。"""

    def game_input(prompt: str = "") -> str:
        client.typing = True
        try:
            text = input(prompt)
        finally:
            client.typing = False
        if client.ended is not None:
            raise client.ended
        if text.strip().lower() == "quit":
            raise QuitRequested
        return text

    return game_input


class LobbyClient:
    def __init__(self, sock, verbose: bool = False):
        self.sock = sock
        self.verbose = verbose
        self.inbox = queue.Queue()
        self.pending = deque()
        self.typing = False  # 主程式是否正停在輸入提示
        self.ended = None    # 對方認輸、宣告或斷線時記下原因
        self.timeout = None  # 等下一則遊戲訊息最多幾秒；None 代表不限（等配對時）
        self.stop = threading.Event()
        self.send_lock = threading.Lock()
        self.metrics_lock = threading.Condition()
        self.metrics = []
        self._pending_ping = {}
        self._pending_fire = {}
        self._last_ping_token = 0
        self.reader = threading.Thread(target=self._receive, daemon=True)
        self.heartbeat = threading.Thread(target=self._heartbeat, daemon=True)

    def send(self, msg: dict) -> None:
        with self.send_lock:
            if self.verbose:
                print(f"[SEND] {msg}", flush=True)
            # 在實際送出前計時，接收執行緒讀完對應訊息時停止。
            body = msg.get("body", {})
            with self.metrics_lock:
                now = time.perf_counter_ns()
                if msg["type"] == "PING":
                    self._pending_ping[msg["t"]] = now
                elif msg["type"] == "RELAY" and body.get("type") == "FIRE":
                    self._pending_fire[(body["seq"] + 1, body["cell"])] = now
            netproto.send_msg(self.sock, msg)

    def ping(self) -> int:
        with self.metrics_lock:
            token = max(time.time_ns() // 1_000_000, self._last_ping_token + 1)
            self._last_ping_token = token
        self.send({"type": "PING", "t": token})
        return token

    def wait_ping(self, token: int) -> None:
        with self.metrics_lock:
            ok = self.metrics_lock.wait_for(
                lambda: token not in self._pending_ping, timeout=config.MOVE_TIMEOUT)
            if not ok:
                raise TimeoutError("等待 PONG 逾時")

    def _record_received(self, msg, received_ns):
        body = msg.get("body")
        with self.metrics_lock:
            if msg["type"] == "PONG":
                key = msg.get("t")
                if type(key) is not int:
                    return
                start = self._pending_ping.pop(key, None)
                if start is not None:
                    self.metrics.append(("PING_RTT", key, "", (received_ns-start)/1e6))
                    self.metrics_lock.notify_all()
            elif msg["type"] == "RELAY" and isinstance(body, dict) and body.get("type") == "REPLY":
                key = (body.get("seq"), body.get("cell"))
                if any(type(value) is not int for value in key):
                    return
                start = self._pending_fire.pop(key, None)
                if start is not None:
                    self.metrics.append(("FIRE_REPLY", key[0], key[1], (received_ns-start)/1e6))

    def metric_rows(self):
        with self.metrics_lock:
            return list(self.metrics)

    def _receive(self) -> None:
        try:
            while not self.stop.is_set():
                msg = netproto.recv_msg(self.sock)
                self._record_received(msg, time.perf_counter_ns())
                if self.verbose:
                    print(f"[RECV] {msg}", flush=True)
                if msg["type"] == "PING":
                    self.send({"type": "PONG", "t": msg.get("t")})
                elif msg["type"] != "PONG":
                    self._note_end(msg)
                    self.inbox.put(msg)
        except (OSError, netproto.ProtocolError) as exc:
            if not self.stop.is_set():
                self.inbox.put({"type": "__CLOSED__", "message": str(exc)})
                self.stop.set()

    def _note_end(self, msg: dict) -> None:
        body = msg.get("body")
        if msg["type"] == "OPPONENT_LEFT":
            end = OpponentLeft(str(msg))
        elif msg["type"] == "RELAY" and isinstance(body, dict) and body.get("type") == "FORFEIT":
            end = Forfeited(body.get("reason"), body.get("detail"))
        else:
            return
        if self.ended is None:
            self.ended = end
            if self.typing:
                print("\n※ 對局已經結束，按 Enter 看結果", flush=True)

    def _heartbeat(self) -> None:
        while not self.stop.wait(config.PING_INTERVAL):
            try:
                self.ping()
            except OSError as exc:
                self.inbox.put({"type": "__CLOSED__", "message": str(exc)})
                self.stop.set()
                return

    def receive(self) -> dict:
        if self.pending:
            return self.pending.popleft()
        return self._receive_inbox()

    def _receive_inbox(self) -> dict:
        # Polling lets Ctrl+C work even when no other client has joined.
        deadline = None if self.timeout is None else time.monotonic() + self.timeout
        while True:
            try:
                msg = self.inbox.get(timeout=0.5)
                break
            except queue.Empty:
                if self.stop.is_set():
                    raise ConnectionError("連線已結束")
                if deadline is not None and time.monotonic() >= deadline:
                    raise MoveTimeout(f"超過 {self.timeout} 秒沒有回應")
        if msg["type"] == "OPPONENT_LEFT":
            raise OpponentLeft(str(msg))
        if msg["type"] in ("ERROR", "__CLOSED__"):
            raise ConnectionError(str(msg))
        return msg

    def join_lobby(self, name: str) -> dict:
        self.send({"type": "HELLO", "name": name, "version": PROTOCOL_VERSION})
        self.reader.start()
        welcome = self.receive()
        if welcome["type"] != "WELCOME":
            raise netproto.ProtocolError("預期 WELCOME")
        print(f"玩家編號：{welcome['player_id']}，等待配對…", flush=True)
        self.heartbeat.start()
        # A fast peer can send READY before this client receives MATCHED.
        while True:
            matched = self._receive_inbox()
            if matched["type"] == "RELAY":
                self.pending.append(matched)
                continue
            if matched["type"] != "MATCHED":
                raise netproto.ProtocolError("預期 MATCHED")
            return matched

    def close(self) -> None:
        self.stop.set()
        netproto.close_socket(self.sock)
        for thread in (self.reader, self.heartbeat):
            if thread.ident is not None:
                thread.join(timeout=1)



def choose_board(*, input_fn=input, output_fn=print) -> list[int]:
    """Use the S05 prompt, then check the resulting board with S03."""
    while True:
        placements = ui.ask_placement(sorted(config.FLEET, reverse=True),
                                      size=config.BOARD_SIZE,
                                      input_fn=input_fn, output_fn=output_fn)
        try:
            if placements is None:
                board = rules.random_board()
            else:
                board = rules.empty_board()
                for ship, cell, horizontal in placements:
                    board = rules.place_ship(board, ship, cell, horizontal)
            rules.validate_fleet(board)
            output_fn(ui.render_placement(board, [], config.BOARD_SIZE))
            return board
        except rules.PlacementError as exc:
            output_fn(f"盤面不合法：{exc}，請重新擺船")


class MatchSession:
    """Client-owned game state; the server only relays game messages."""

    def __init__(self, client: LobbyClient, match: dict, cheat: bool = False):
        self.client = client
        self.cheat = cheat  # S-6：demo 用，謊報被打中的格子
        self.match_id = match.get("match_id")
        self.seat = match.get("seat")
        self.opponent = match.get("opponent")
        if (not isinstance(self.match_id, str) or not self.match_id
                or type(self.seat) is not int or self.seat not in (0, 1)
                or not isinstance(self.opponent, str)):
            raise netproto.ProtocolError("MATCHED 格式不合法")
        self.state = "PLACING"
        self.game = rules.Game(first=0)
        self.board = None
        self.nonces = None
        self.opponent_board = None
        self.next_seq = None
        self.opp_sea: dict[int, str] = {}
        self.last_shot = "尚未開火"
        self.final_verified = False

    def exchange_ready(self, board: list[int]) -> None:
        if self.state != "PLACING":
            raise netproto.ProtocolError("狀態錯誤：只能在擺船階段 READY")
        rules.validate_fleet(board)
        self.board = list(board)
        commits, self.nonces = commitment.make_commits(
            self.match_id, self.seat, self.board, size=config.BOARD_SIZE)
        self.client.send({"type": "RELAY", "body": {
            "type": "READY", "seq": self.seat,
            "rules": config.RULES_VERSION, "commits": commits}})
        self.state = "WAIT_READY"
        print("已送出承諾，等待對手 READY…", flush=True)
        self.client.timeout = config.PLACEMENT_TIMEOUT
        msg = self.client.receive()
        body = msg.get("body")
        if msg["type"] == "RELAY" and isinstance(body, dict) and body.get("type") == "FORFEIT":
            raise Forfeited(body.get("reason"), body.get("detail"))
        if msg["type"] != "RELAY" or not isinstance(body, dict) or body.get("type") != "READY":
            raise netproto.ProtocolError("預期對手 READY")
        seq = body.get("seq")
        if type(seq) is not int or seq != 1 - self.seat:
            raise netproto.ProtocolError("READY 序號錯誤")
        if body.get("rules") != config.RULES_VERSION:
            raise netproto.ProtocolError("雙方規則版本不一致")
        self.opponent_board = commitment.OpponentBoard(
            self.match_id, 1 - self.seat, body.get("commits"),
            size=config.BOARD_SIZE, fleet=config.FLEET)
        self.next_seq = 2
        self.state = "MY_TURN" if self.seat == 0 else "THEIR_TURN"
        print(f"雙方 READY 驗證通過，下一則 seq={self.next_seq}，狀態={self.state}", flush=True)


    def send_game(self, kind: str, **fields) -> None:
        self.client.send({"type": "RELAY", "body": {
            "type": kind, "seq": self.next_seq, **fields}})
        self.next_seq += 1

    def forfeit(self, reason: str, detail: str) -> None:
        # 還在擺船時沒有共用序號，沿用自己的 seat（和 READY 一樣）
        seq = self.seat if self.next_seq is None else self.next_seq
        self.client.send({"type": "RELAY", "body": {
            "type": "FORFEIT", "seq": seq, "reason": reason, "detail": detail}})
        self.state = "GAME_OVER"

    def receive_game(self, expected: str) -> dict:
        self.client.timeout = config.MOVE_TIMEOUT
        msg = self.client.receive()
        body = msg.get("body")
        if msg.get("type") != "RELAY" or not isinstance(body, dict):
            raise netproto.ProtocolError(f"預期 RELAY/{expected}")
        if body.get("type") == "FORFEIT":
            raise Forfeited(body.get("reason"), body.get("detail"))
        if body.get("type") != expected:
            raise netproto.ProtocolError(f"預期 {expected}，收到 {body.get('type')!r}")
        seq = body.get("seq")
        if type(seq) is not int or seq != self.next_seq:
            raise netproto.ProtocolError(f"序號錯誤：預期 {self.next_seq}，收到 {seq!r}")
        self.next_seq += 1
        return body

    def render(self) -> str:
        enemy = 1 - self.seat
        total = sum(config.FLEET.values())
        def sunk_on(seat):
            values = self.game.revealed[seat].values()
            return sum(list(values).count(ship) == length
                       for ship, length in config.FLEET.items())
        turn = ("已結束" if self.game.over else
                "你" if self.game.turn == self.seat else self.opponent)
        status = (f"輪到：{turn}｜上一槍：{self.last_shot}｜"
                  f"我方擊沉 {sunk_on(enemy)} 艘，對手剩 {total - self.game.hits_on(enemy)} 格｜"
                  f"對方擊沉 {sunk_on(self.seat)} 艘，我方剩 {total - self.game.hits_on(self.seat)} 格")
        return ui.render_battle(status, self.board, self.game.revealed[self.seat],
                                self.opp_sea, config.BOARD_SIZE, config.FLEET)

    def record_shot(self, shooter: int, cell: int, value: int) -> None:
        result = self.game.apply_shot(shooter, cell, value)
        actor = "你" if shooter == self.seat else self.opponent
        outcome = f"命中 {value} 號船" if result.hit else "未命中"
        if result.sunk is not None:
            outcome = f"擊沉 {result.sunk} 號船"
        self.last_shot = f"{actor} {rules.to_coord(cell)}：{outcome}"
        if shooter == self.seat:
            self.opp_sea[cell] = "hit" if result.hit else "miss"
            for c in result.sunk_cells:
                self.opp_sea[c] = "sunk"
            for c in result.water:
                self.opp_sea.setdefault(c, "water")
        self.state = ("REVEALING" if self.game.over else
                      "MY_TURN" if self.game.turn == self.seat else "THEIR_TURN")

    def fire(self, cell: int, *, output_fn=print) -> None:
        problem = self.game.fire_problem(self.seat, cell)
        if problem is not None:
            raise rules.RuleError(problem)
        if self.state != "MY_TURN":
            raise rules.RuleError("不在開火階段")
        self.send_game("FIRE", cell=cell)
        self.state = "WAIT_REPLY"
        body = self.receive_game("REPLY")
        reveal = self.opponent_board.reveal(body.get("cell"), body.get("value"),
                                            body.get("nonce"), expected_cell=cell)
        output_fn(f"REPLY seq={body['seq']} {rules.to_coord(cell)} 承諾驗證通過 ✓")
        self.record_shot(self.seat, cell, reveal.value)

    def defend(self) -> None:
        if self.state != "THEIR_TURN":
            raise rules.RuleError("不在防守階段")
        body = self.receive_game("FIRE")
        cell = body.get("cell")
        shooter = 1 - self.seat
        if type(cell) is not int or not self.game.can_fire(shooter, cell):
            raise netproto.ProtocolError(f"對手開火座標或回合不合法：{cell!r}")
        value = self.board[cell]
        # 作弊時只改回覆的 value，nonce 不變，對方算出的雜湊就會對不上
        reply_value = 0 if self.cheat else value
        self.send_game("REPLY", cell=cell, value=reply_value, nonce=self.nonces[cell])
        self.record_shot(shooter, cell, value)

    def play(self, *, input_fn=input, output_fn=print) -> int:
        while not self.game.over:
            output_fn(self.render())
            if self.state == "MY_TURN":
                cell = ui.ask_fire(
                    set(self.game.revealed[1 - self.seat]),
                    config.BOARD_SIZE,
                    frame_fn=self.render,
                    input_fn=input_fn,
                    output_fn=output_fn,
                    problem_fn=lambda c: self.game.fire_problem(self.seat, c),
                )
                try:
                    self.fire(cell, output_fn=output_fn)
                except (commitment.CommitError, rules.CheatError) as exc:
                    self.game.winner = self.seat
                    self.game.turn = None
                    self.state = "GAME_OVER"
                    shot = sum(len(cells) for cells in (self.game.revealed[0], self.game.revealed[1])) + 1
                    self.forfeit("cheat", f"第 {shot} 槍 {rules.to_coord(cell)}：回覆與承諾不符")
                    output_fn(f"第 {shot} 槍 {rules.to_coord(cell)}：回覆與承諾不符，判對手作弊")
                    output_fn(f"【遊戲結束】你獲勝：對手 REPLY 驗證失敗（{exc}）")
                    return self.seat
            elif self.state == "THEIR_TURN":
                output_fn("等待對手開火…")
                self.defend()
            else:
                raise netproto.ProtocolError(f"不合法的遊戲狀態：{self.state}")
        output_fn(self.render())
        return self.final_reveal(output_fn=output_fn)

    def final_reveal(self, *, output_fn=print) -> int:
        if self.state != "REVEALING" or not self.game.over:
            raise netproto.ProtocolError("尚未達到終局")
        output_fn("進入 REVEAL_ALL，驗證整個盤面…")
        # Shared sequence requires a deterministic order (seat 0, then seat 1).
        if self.seat == 0:
            self.send_game("REVEAL_ALL", values=self.board, nonces=self.nonces)
        body = self.receive_game("REVEAL_ALL")
        try:
            self.opponent_board.final_check(body.get("values"), body.get("nonces"))
            rules.validate_fleet(body["values"])
        except (commitment.CommitError, rules.PlacementError) as exc:
            # 先送 FORFEIT，對方才看得到原因
            self.forfeit("cheat", f"終局驗證失敗：{exc}")
            # Both clients already reached the end; let the peer verify ours too.
            if self.seat == 1:
                self.send_game("REVEAL_ALL", values=self.board, nonces=self.nonces)
            self.game.winner = self.seat
            self.game.turn = None
            self.state = "GAME_OVER"
            output_fn(f"【遊戲結束】你獲勝：對手終局驗證失敗（{exc}）")
            return self.seat
        if self.seat == 1:
            self.send_game("REVEAL_ALL", values=self.board, nonces=self.nonces)
        self.final_verified = True
        self.state = "GAME_OVER"
        output_fn("REVEAL_ALL 驗證通過：全部承諾一致，船隊合法 ✓")
        output_fn("【遊戲結束】" + ("你獲勝！" if self.game.winner == self.seat else "對手獲勝。"))
        return self.game.winner



def play_bot(session: MatchSession, rng: random.Random) -> int:
    """重用 S06 開火、防守與終局驗證；只替換擺船和輸入。"""
    session.exchange_ready(rules.random_board(rng))
    quiet = lambda *_: None
    while not session.game.over:
        if session.state == "MY_TURN":
            choices = [cell for cell in range(config.BOARD_SIZE ** 2)
                       if session.game.fire_problem(session.seat, cell) is None
                       and cell not in session.opp_sea]
            if not choices:
                raise rules.RuleError("沒有合法開火座標")
            session.fire(rng.choice(choices), output_fn=quiet)
        elif session.state == "THEIR_TURN":
            session.defend()
        else:
            raise netproto.ProtocolError(f"Bot 狀態錯誤：{session.state}")
    return session.final_reveal(output_fn=quiet)


def save_metrics(path, rows):
    with pathlib.Path(path).open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(("metric", "seq_or_ping_token", "cell", "ms"))
        writer.writerows(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="海戰棋 Client (S06)")
    parser.add_argument("--name", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--cheat", action="store_true", help="demo 用：謊報被打中的格子")
    parser.add_argument("--bot", action="store_true", help="自動完成一局")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--metrics", help="輸出延遲 CSV")
    netproto.add_tls_args(parser)
    args = parser.parse_args(argv)
    if not 1 <= len(args.name) <= 16:
        parser.error("玩家名稱必須為 1–16 字元")
    client = None
    try:
        sock = netproto.connect(args.host, args.port, tls=not args.no_tls,
                              cafile=args.cert)
        client = LobbyClient(sock, args.verbose)
        match = client.join_lobby(args.name)
        print(f"配對成功：match_id={match['match_id']}，seat={match['seat']}，"
              f"對手={match['opponent']}", flush=True)
        client.wait_ping(client.ping())
        ui.init_output()
        session = MatchSession(client, match, cheat=args.cheat)
        try:
            if args.bot:
                winner = play_bot(session, random.Random(args.seed))
                print(f"BOT winner={winner} final_verified={session.final_verified}")
                if not session.final_verified:
                    return 1
            else:
                session.exchange_ready(choose_board(input_fn=make_input(client)))
                session.play(input_fn=make_input(client))
        except QuitRequested:
            session.forfeit("quit", "玩家輸入 quit")
            print("【遊戲結束】你輸入 quit 認輸，對手獲勝。")
        except MoveTimeout as exc:
            session.forfeit("timeout", str(exc))
            print(f"【遊戲結束】你獲勝：對手逾時（{exc}）。")
        except (netproto.ProtocolError, commitment.CommitError,
                rules.PlacementError, rules.RuleError) as exc:
            session.forfeit("cheat", str(exc))
            print(f"【遊戲結束】你獲勝：對手違反協定（{exc}）")
        except OpponentLeft:
            print("【遊戲結束】你獲勝：對手已斷線。")
        except Forfeited as exc:
            if exc.reason == "quit":
                print("【遊戲結束】你獲勝：對手輸入 quit 認輸。")
            else:
                # timeout／cheat 是送出方宣告我方違規
                why = {"cheat": "判你作弊", "timeout": "判你逾時"}.get(exc.reason, exc.reason)
                print(f"【遊戲結束】對手獲勝：{why}（{exc.detail}）")
    except KeyboardInterrupt:
        return 0
    except (OSError, netproto.ProtocolError, commitment.CommitError, rules.PlacementError, rules.RuleError, EOFError) as exc:
        print(f"連線或協定錯誤：{exc}", file=sys.stderr)
        return 1
    finally:
        if client is not None:
            client.close()
            if args.metrics:
                save_metrics(args.metrics, client.metric_rows())
    return 0


if __name__ == "__main__":
    sys.exit(main())
