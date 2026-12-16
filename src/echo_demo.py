"""最小的 echo 範例：確認 send_msg / recv_msg 在 TLS 上能來回傳訊息（S01）。

    python scripts/gen_cert.py                       # 第一次先產生憑證
    python src/echo_demo.py server                   # 終端機 1
    python src/echo_demo.py client 你好               # 終端機 2
    python src/echo_demo.py server --no-tls          # 不加密，給 Wireshark 對比用
    python src/echo_demo.py client 你好 --no-tls
"""

from __future__ import annotations

import argparse
import sys
import threading

import netproto


def handle(conn) -> None:
    with conn:
        try:
            while True:
                msg = netproto.recv_msg(conn)
                netproto.send_msg(conn, {"type": "ECHO", "body": msg})
        except netproto.ConnectionClosed:
            pass
        except netproto.ProtocolError as e:
            print(f"協定錯誤，中斷連線：{e}", file=sys.stderr)


def serve(lsock, ctx, stop: threading.Event | None = None) -> None:
    while stop is None or not stop.is_set():
        try:
            conn, addr = netproto.accept(lsock, ctx)
        except OSError as e:  # 包含 TLS 交握失敗；監聽 socket 被關掉時也會到這裡
            if stop is not None and stop.is_set():
                return
            print(f"連線失敗：{e}", file=sys.stderr)
            continue
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="TLS echo 範例")
    ap.add_argument("role", choices=["server", "client"])
    ap.add_argument("text", nargs="?", default="hello")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5000)
    netproto.add_tls_args(ap)
    args = ap.parse_args(argv)

    if args.role == "server":
        ctx = None if args.no_tls else netproto.server_context(args.cert, args.key)
        lsock = netproto.listen(args.host, args.port)
        print(f"echo server 在 {args.host}:{args.port}（{'不加密' if ctx is None else 'TLS'}），Ctrl+C 結束")
        try:
            serve(lsock, ctx)
        except KeyboardInterrupt:
            pass
        return 0

    with netproto.connect(args.host, args.port, tls=not args.no_tls, cafile=args.cert) as sock:
        netproto.send_msg(sock, {"type": "SAY", "text": args.text})
        print(netproto.recv_msg(sock))
    return 0


if __name__ == "__main__":
    sys.exit(main())
