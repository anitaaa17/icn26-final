"""S07：逾時、斷線、認輸與 FORFEIT。"""
from unittest import mock

import pytest

import client
import netproto

MATCH = {"match_id": "m1", "seat": 0, "opponent": "B"}


def forfeit_msg(reason):
    return {"type": "RELAY", "body": {
        "type": "FORFEIT", "seq": 2, "reason": reason, "detail": "d"}}


def test_quit_input_raises():
    lobby = client.LobbyClient(None)
    with mock.patch("builtins.input", return_value=" QUIT "):
        with pytest.raises(client.QuitRequested):
            client.make_input(lobby)("> ")


def test_timeout_when_opponent_is_silent():
    lobby = client.LobbyClient(None)
    lobby.timeout = 0.1
    with pytest.raises(client.MoveTimeout):
        lobby.receive()


def test_opponent_left():
    lobby = client.LobbyClient(None)
    lobby.inbox.put({"type": "OPPONENT_LEFT", "reason": "disconnect"})
    with pytest.raises(client.OpponentLeft):
        lobby.receive()


@pytest.mark.parametrize("reason", ["quit", "timeout", "cheat"])
def test_receive_forfeit(reason):
    lobby = client.LobbyClient(None)
    lobby.inbox.put(forfeit_msg(reason))
    session = client.MatchSession(lobby, MATCH)
    with pytest.raises(client.Forfeited) as info:
        session.receive_game("FIRE")
    assert info.value.reason == reason


def test_typing_player_learns_match_ended():
    lobby = client.LobbyClient(None)
    lobby._note_end(forfeit_msg("timeout"))
    with mock.patch("builtins.input", return_value=""):
        with pytest.raises(client.Forfeited):
            client.make_input(lobby)("> ")


@pytest.mark.parametrize("error, reason", [
    (client.QuitRequested(), "quit"),
    (client.MoveTimeout("too slow"), "timeout"),
    (netproto.ProtocolError("bad"), "cheat"),
])
def test_main_sends_forfeit(error, reason):
    with mock.patch.object(netproto, "connect"), \
            mock.patch.object(client.LobbyClient, "join_lobby", return_value=MATCH), \
            mock.patch.object(client.LobbyClient, "send") as send, \
            mock.patch.object(client.LobbyClient, "close"), \
            mock.patch.object(client.ui, "init_output"), \
            mock.patch.object(client, "choose_board"), \
            mock.patch.object(client.MatchSession, "exchange_ready"), \
            mock.patch.object(client.MatchSession, "play", side_effect=error):
        client.main(["--name", "A"])
    body = send.call_args.args[0]["body"]
    assert (body["type"], body["reason"]) == ("FORFEIT", reason)
