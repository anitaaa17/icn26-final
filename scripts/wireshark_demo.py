"""在本機跑完整 Bot 對戰，選用 TCP 代理保存實際傳輸位元組（不是封包檔）。"""
from __future__ import annotations
import argparse
import concurrent.futures
import pathlib
import random
import socket
import threading
import sys

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
import client
import netproto
import server

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--no-tls",action="store_true")
    p.add_argument("--port",type=int,default=5555)
    p.add_argument("--cert",default=str(ROOT/"certs/server.crt"))
    p.add_argument("--key",default=str(ROOT/"certs/server.key"))
    p.add_argument("--output",type=pathlib.Path,default=ROOT/"docs/report/s09_wire")
    a=p.parse_args()
    mode="tcp" if a.no_tls else "tls"
    a.output.mkdir(parents=True,exist_ok=True)
    ctx=None if a.no_tls else netproto.server_context(a.cert,a.key)
    ls=netproto.listen("127.0.0.1",0)
    target=ls.getsockname()[1]
    proxy=netproto.listen("127.0.0.1",a.port)
    proxy.settimeout(30)
    srv=server.GameServer(tls_ctx=ctx)
    server_thread=threading.Thread(target=srv.serve_forever,args=(ls,),daemon=True)
    server_thread.start()
    proxy_threads=[]
    errors=[]
    def relay(source,destination,path):
        # 透明代理在 TLS 外層轉發位元組，從不解密；不是遊戲協定實作。
        try:
            with path.open("wb") as f:
                while True:
                    data=source.recv(65536)
                    if not data:
                        break
                    f.write(data)
                    destination.sendall(data)
        except (ConnectionResetError, ConnectionAbortedError):
            pass  # 對局結束後的正常斷線，Windows 會丟這兩種錯誤
        except OSError as e:
            errors.append(str(e))
        finally:
            try:
                destination.shutdown(socket.SHUT_WR)
            except OSError:
                pass
    def bridge(incoming,index):
        with incoming,socket.create_connection(("127.0.0.1",target),timeout=30) as outgoing:
            for s in (incoming,outgoing):
                s.settimeout(30)
            threads=[threading.Thread(target=relay,args=(incoming,outgoing,a.output/f"{mode}_{index}_client_to_server.bin")),
                     threading.Thread(target=relay,args=(outgoing,incoming,a.output/f"{mode}_{index}_server_to_client.bin"))]
            for t in threads:t.start()
            for t in threads:t.join(35)
    def accept_two():
        for i in range(2):
            conn,_=proxy.accept()
            t=threading.Thread(target=bridge,args=(conn,i),daemon=True)
            proxy_threads.append(t)
            t.start()
    ap=threading.Thread(target=accept_two,daemon=True)
    ap.start()
    def bot(i):
        sock=netproto.connect("127.0.0.1",a.port,tls=not a.no_tls,cafile=a.cert)
        transport=client.LobbyClient(sock)
        try:
            match=transport.join_lobby(f"wire-{i}")
            transport.wait_ping(transport.ping())
            session=client.MatchSession(transport,match)
            winner=client.play_bot(session,random.Random(11427001+i))
            if not session.final_verified:
                raise RuntimeError("終局驗證失敗")
            return winner
        finally:
            transport.close()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            winners=list(pool.map(bot,range(2)))
        if len(set(winners))!=1:
            raise RuntimeError("勝負不一致")
        ap.join(5)
        for t in proxy_threads:t.join(35)
        if errors:
            raise RuntimeError(errors)
        # 解析 client→server 的完整 byte stream。明文可用原本協定解碼；
        # TLS 只解析 record header，不碰金鑰。
        path=a.output/f"{mode}_0_client_to_server.bin"
        data=path.read_bytes()
        if a.no_tls:
            dec=netproto.FrameDecoder()
            messages=dec.feed(data)
            fire=next(m for m in messages if m.get("body",{}).get("type")=="FIRE")
            import json
            print("Observed plaintext FIRE:",json.dumps(fire))
            print("Decoded messages:",len(messages))
        else:
            counts={}
            pos=0
            while pos+5<=len(data):
                kind=data[pos]
                size=int.from_bytes(data[pos+3:pos+5],"big")
                if pos+5+size>len(data):
                    raise RuntimeError("TLS record 不完整")
                counts[kind]=counts.get(kind,0)+1
                pos+=5+size
            if pos!=len(data):
                raise RuntimeError("TLS stream 結尾不完整")
            print("Observed TLS record content-type counts:",counts)
            print("Literal FIRE marker present:",b'"FIRE"' in data)
        print(f"{mode.upper()} verified both clients; winner={winners[0]}; client-to-server bytes={len(data)}")
    finally:
        proxy.close()
        srv.shutdown()
        server_thread.join(2)
        srv.join_workers()

if __name__=="__main__":
    main()
