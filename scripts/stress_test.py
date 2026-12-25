"""S09：本機 Server 多局 Bot 壓力測試，輸出逐槍與逐局 CSV。"""
from __future__ import annotations
import argparse
import concurrent.futures
import csv
import pathlib
import random
import statistics
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import client
import netproto
import server

def quantile95(values):
    values = sorted(values)
    return values[max(0, (95 * len(values) + 99)//100 - 1)]

def run_batch(n, tls, seed, cert, key, timeout):
    ctx = netproto.server_context(cert, key) if tls else None
    listener = netproto.listen("127.0.0.1", 0, backlog=2*n)
    port = listener.getsockname()[1]
    srv = server.GameServer(tls_ctx=ctx)
    acceptor = threading.Thread(target=srv.serve_forever,args=(listener,),daemon=True)
    acceptor.start()
    gate = threading.Barrier(2*n)
    clients = []
    lock = threading.Lock()
    batch_start = time.perf_counter()
    def run(i):
        transport = None
        try:
            connect_start = time.perf_counter()
            sock = netproto.connect("127.0.0.1",port,tls=tls,cafile=cert)
            transport = client.LobbyClient(sock)
            with lock:
                clients.append(transport)
            match = transport.join_lobby(f"bot-{i}")
            # 所有 2N 個 Client 都已配對後才同時進行遊戲。
            gate.wait(timeout=timeout)
            begin = time.perf_counter()
            transport.wait_ping(transport.ping())
            session = client.MatchSession(transport,match)
            winner = client.play_bot(session, random.Random(seed+i))
            elapsed = time.perf_counter()-begin
            if not session.final_verified:
                raise RuntimeError("終局驗證失敗")
            rows = transport.metric_rows()
            shots = sum(row[0]=="FIRE_REPLY" for row in rows)
            expected = len(session.game.revealed[1-session.seat])
            if shots != expected:
                raise RuntimeError(f"開火樣本數不符：{shots} != {expected}")
            if not any(row[0]=="PING_RTT" for row in rows):
                raise RuntimeError("缺少 PING RTT")
            return {"match_id":session.match_id,"seat":session.seat,
                    "winner":winner,"verified":session.final_verified,
                    "elapsed_s":elapsed,"connect_to_end_s":time.perf_counter()-connect_start,
                    "rows":rows}
        except BaseException:
            gate.abort()
            raise
        finally:
            if transport:
                transport.close()
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=2*n)
    try:
        futures = [executor.submit(run,i) for i in range(2*n)]
        done, pending = concurrent.futures.wait(futures,timeout=timeout)
        if pending:
            raise TimeoutError(f"壓力測試逾時：{len(pending)} 個 Client 未結束")
        results = [f.result() for f in futures]
        elapsed = time.perf_counter()-batch_start
        grouped = {}
        for r in results:
            grouped.setdefault(r["match_id"],[]).append(r)
        if len(grouped)!=n:
            raise RuntimeError("配對數量不符")
        games, rows = [], []
        mode = "TLS" if tls else "TCP"
        for mid,pair in sorted(grouped.items()):
            if len(pair)!=2 or {r["seat"] for r in pair}!={0,1} or len({r["winner"] for r in pair})!=1:
                raise RuntimeError("雙方局數、座位或勝負不一致")
            games.append((mode,n,seed,mid,pair[0]["winner"],True,
                          max(r["elapsed_s"] for r in pair)))
            for r in pair:
                rows.extend((mode,n,seed,mid,r["seat"],*row) for row in r["rows"])
        summaries = []
        for metric in ("FIRE_REPLY","PING_RTT"):
            values = [row[-1] for row in rows if row[-4]==metric]
            summaries.append((mode,n,seed,len(games),elapsed,
                              statistics.mean(g[-1] for g in games),metric,len(values),
                              statistics.mean(values),statistics.median(values),
                              quantile95(values),max(values)))
        return games,rows,summaries
    finally:
        gate.abort()
        srv.shutdown()
        # 先關 Server，解除仍在等待的 client，再等執行緒回收。
        executor.shutdown(wait=True,cancel_futures=True)
        acceptor.join(2)
        srv.join_workers()

def write_csv(path,header,rows):
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f)
        w.writerow(header)
        w.writerows(rows)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--games",type=int,nargs="+",default=[1,5,10,20])
    p.add_argument("--mode",choices=["tcp","tls","both"],default="both")
    p.add_argument("--repeats",type=int,default=1)
    p.add_argument("--seed",type=int,default=11427001)
    p.add_argument("--cert",default=str(ROOT/"certs/server.crt"))
    p.add_argument("--key",default=str(ROOT/"certs/server.key"))
    p.add_argument("--timeout",type=float,default=120)
    p.add_argument("--output",type=pathlib.Path,default=ROOT/"docs/report/s09_results")
    a=p.parse_args()
    if min(a.games)<1 or a.repeats<1 or a.timeout<=0:
        p.error("games/repeats/timeout 必須大於零")
    a.output.mkdir(parents=True,exist_ok=True)
    games,rows,sums=[],[],[]
    for tls in ([False,True] if a.mode=="both" else [a.mode=="tls"]):
        for n in a.games:
            for repetition in range(a.repeats):
                g,r,s=run_batch(n,tls,a.seed+repetition*10000,a.cert,a.key,a.timeout)
                games.extend(g); rows.extend(r); sums.extend(s)
                for x in s:
                    print(f"RESULT {x[0]} N={n} done={x[3]}/{n} batch={x[4]:.3f}s mean_game={x[5]:.3f}s {x[6]} samples={x[7]} mean={x[8]:.3f}ms p95={x[10]:.3f}ms",flush=True)
                write_csv(a.output/"games.csv",["mode","n","seed","match_id","winner","verified","game_seconds"],games)
                write_csv(a.output/"latency.csv",["mode","n","seed","match_id","seat","metric","seq_or_ping_token","cell","ms"],rows)
                write_csv(a.output/"summary.csv",["mode","n","seed","completed","batch_seconds","mean_game_seconds","metric","samples","mean_ms","median_ms","p95_ms","max_ms"],sums)

if __name__=="__main__":
    main()
