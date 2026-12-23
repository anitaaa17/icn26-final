"""S06 client state-machine tests using in-memory RELAY messages.

Run with pytest after S05 (ui_terminal.py) is available.
No listening port or certificate is required.
"""
import queue
import threading
import unittest
from collections import deque

import client
import commitment
import config
import netproto
import rules


def relay(kind, seq, **fields):
    return {"type": "RELAY", "body": {"type": kind, "seq": seq, **fields}}


def legal_board():
    board = rules.empty_board()
    for ship, coord, horizontal in (
        (5, "A1", True), (4, "G1", False), (3, "A3", True),
        (2, "A5", False), (1, "E5", True),
    ):
        board = rules.place_ship(board, ship, rules.to_index(coord), horizontal)
    return board


class ScriptedTransport:
    def __init__(self, messages=()):
        self.inbox = deque(messages)
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def receive(self):
        return self.inbox.popleft()


class QueueTransport:
    def __init__(self, incoming, outgoing):
        self.incoming = incoming
        self.outgoing = outgoing

    def send(self, message):
        self.outgoing.put(message)

    def receive(self):
        return self.incoming.get(timeout=5)


def make_session(transport, seat=0):
    return client.MatchSession(
        transport, {"match_id": "test-match", "seat": seat, "opponent": "peer"}
    )


class TestClient(unittest.TestCase):
    def setUp(self):
        self.board = legal_board()
        self.commits, self.nonces = commitment.make_commits("test-match", 1, self.board)

    def session(self, *messages):
        ready = relay("READY", 1, rules=config.RULES_VERSION, commits=self.commits)
        session = make_session(ScriptedTransport([ready, *messages]))
        session.exchange_ready(self.board)
        return session

    def test_protocol_version_integer(self):
        self.assertIs(type(client.PROTOCOL_VERSION), int)
        self.assertEqual(client.PROTOCOL_VERSION, 1)

    def test_known_water_shot_rejected(self):
        cell = rules.to_index("E5")
        water = rules.to_index("D5")
        session = self.session(
            relay("REPLY", 3, cell=cell, value=1,
                  nonce=self.nonces[cell])
        )
        session.fire(cell)

        with self.assertRaisesRegex(
            rules.RuleError, "在擊沉的船旁邊，一定是水域"
        ):
            session.fire(water)

        self.assertEqual(len(session.client.sent), 2)

    def test_ready_exchange(self):
        session = self.session()
        sent = session.client.sent[0]["body"]
        self.assertEqual((sent["type"], sent["seq"]), ("READY", 0))
        self.assertEqual(len(sent["commits"]), config.BOARD_SIZE ** 2)
        self.assertNotIn("values", sent)
        self.assertNotIn("nonces", sent)
        self.assertEqual(session.state, "MY_TURN")
        self.assertEqual(session.next_seq, 2)

    def test_ready_rejects_wrong_rules_or_seq(self):
        for seq, version in ((0, config.RULES_VERSION), (True, config.RULES_VERSION),
                             (1, "wrong-version")):
            with self.subTest(seq=seq, version=version):
                msg = relay("READY", seq, rules=version, commits=self.commits)
                session = make_session(ScriptedTransport([msg]))
                with self.assertRaises(netproto.ProtocolError):
                    session.exchange_ready(self.board)

    def test_wrong_reply_seq(self):
        session = self.session(relay("REPLY", 4, cell=0, value=5, nonce=self.nonces[0]))
        with self.assertRaises(netproto.ProtocolError):
            session.fire(0)
        self.assertEqual(session.game.revealed[1], {})

    def test_wrong_reply_cell(self):
        session = self.session(relay("REPLY", 3, cell=1, value=5, nonce=self.nonces[1]))
        with self.assertRaises(commitment.CommitError):
            session.fire(0)
        self.assertEqual(session.game.revealed[1], {})

    def test_lying_reply(self):
        session = self.session(relay("REPLY", 3, cell=0, value=0, nonce=self.nonces[0]))
        logs = []
        self.assertEqual(session.play(input_fn=lambda _: "A1", output_fn=logs.append), 0)
        self.assertEqual(session.state, "GAME_OVER")
        self.assertIn("REPLY 驗證失敗", logs[-1])
        self.assertEqual(session.game.revealed[1], {})

    def test_invalid_shot_not_sent(self):
        session = self.session()
        for cell in (-1, config.BOARD_SIZE**2, True):
            with self.subTest(cell=cell), self.assertRaises(rules.RuleError):
                session.fire(cell)
        self.assertEqual(len(session.client.sent), 1)

    def test_duplicate_shot_rejected(self):
        session = self.session(relay("REPLY", 3, cell=0, value=5, nonce=self.nonces[0]))
        session.fire(0)
        with self.assertRaises(rules.RuleError):
            session.fire(0)
        self.assertEqual(len(session.client.sent), 2)

    def test_invalid_final_reveal_changes_winner(self):
        # A hash-valid but illegal fleet, or a hash-invalid reveal.
        bad = self.board.copy()
        bad[0] = 0
        for hash_valid in (True, False):
            with self.subTest(hash_valid=hash_valid):
                committed_board = bad if hash_valid else self.board
                commits, nonces = commitment.make_commits("test-match", 1, committed_board)
                transport = ScriptedTransport([
                    relay("READY", 1, rules=config.RULES_VERSION, commits=commits),
                    relay("REVEAL_ALL", 3, values=bad, nonces=nonces),
                ])
                session = make_session(transport)
                session.exchange_ready(self.board)
                session.state = "REVEALING"
                session.game.winner = 1
                session.game.turn = None
                self.assertEqual(session.final_reveal(), 0)
                self.assertFalse(session.final_verified)

    def test_complete_two_client_game(self):
        q0, q1 = queue.Queue(), queue.Queue()
        a = make_session(QueueTransport(q0, q1), 0)
        b = make_session(QueueTransport(q1, q0), 1)
        # A misses, B misses, then A hits all 15 ship cells.
        shots = ["F7"] + [rules.to_coord(i) for i, v in enumerate(self.board) if v]
        shots[6:6] = ["A1", "F1"]
        logs = {0: [], 1: []}
        results = queue.Queue()

        def run(session, moves):
            try:
                session.exchange_ready(self.board)
                moves = iter(moves)
                winner = session.play(input_fn=lambda _: next(moves), output_fn=logs[session.seat].append)
                results.put(winner)
            except Exception as exc:
                results.put(exc)

        threads = [
            threading.Thread(target=run, args=(a, shots), daemon=True),
            threading.Thread(target=run, args=(b, ["F7"]), daemon=True),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive(), "game did not finish")
        self.assertEqual([results.get_nowait(), results.get_nowait()], [0, 0])
        self.assertEqual(a.game.revealed, b.game.revealed)
        self.assertEqual(a.next_seq, 38)
        self.assertTrue(any("已經打過了" in msg for msg in logs[0]))
        self.assertTrue(any("在擊沉的船旁邊，一定是水域" in msg for msg in logs[0]))
        self.assertEqual(a.next_seq, b.next_seq)
        for session in (a, b):
            self.assertTrue(session.final_verified)
            self.assertEqual(session.state, "GAME_OVER")
        self.assertEqual(a.opp_sea[rules.to_index("A1")], "sunk")
        self.assertEqual(a.opp_sea[rules.to_index("F1")], "water")


if __name__ == "__main__":
    unittest.main()
