"""S09：配對時序、時間樣本與真實本機對戰。"""
import pathlib
import sys
import tempfile
import unittest

import client
import netproto

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"scripts"))
from stress_test import run_batch

class TestBotMetrics(unittest.TestCase):
    def test_only_matching_messages_recorded(self):
        c=client.LobbyClient(None)
        c._pending_ping[100]=1_000_000
        c._pending_fire[(3,4)]=2_000_000
        c._record_received({"type":"PONG","t":999},3_000_000)
        c._record_received({"type":"PONG","t":[]},3_000_000)
        c._record_received({"type":"RELAY","body":None},3_000_000)
        c._record_received({"type":"RELAY","body":{"type":"REPLY","seq":3,"cell":[]}},3_000_000)
        c._record_received({"type":"RELAY","body":{"type":"REPLY","seq":3,"cell":5}},3_000_000)
        self.assertEqual(c.metric_rows(),[])
        c._record_received({"type":"PONG","t":100},4_000_000)
        c._record_received({"type":"RELAY","body":{"type":"REPLY","seq":3,"cell":4}},5_000_000)
        self.assertEqual(c.metric_rows(),[("PING_RTT",100,"",3.0),("FIRE_REPLY",3,4,3.0)])
        c._record_received({"type":"PONG","t":100},6_000_000)
        self.assertEqual(len(c.metric_rows()),2)

    def test_full_two_simultaneous_games(self):
        games,rows,summary=run_batch(2,False,11427001,None,None,30)
        self.assertEqual(len(games),2)
        self.assertTrue(all(g[5] for g in games))
        self.assertEqual(len({g[3] for g in games}),2)
        self.assertTrue(all(r[-1]>=0 for r in rows))
        self.assertTrue(all(s[7]>0 for s in summary))

if __name__=="__main__":
    unittest.main()
