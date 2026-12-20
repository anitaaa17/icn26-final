"""產生 server 用的自簽憑證與私鑰（S01）。

    python scripts/gen_cert.py            # 產生 certs/server.crt、certs/server.key
    python scripts/gen_cert.py --force    # 已經有了也重新產生

需要 openssl（Linux / macOS 內建）。Windows 上 Git for Windows 會附一個，但只在 Git Bash 的
PATH 裡；這個腳本會自動去 Git 的安裝位置找，所以在 cmd、PowerShell 也能直接跑。
certs/ 整個資料夾被 .gitignore 排除，私鑰絕對不要 commit。

client 用 server.crt 驗證 server，所以 demo 時要把 server.crt（不是 .key）複製到 client 那台電腦。
"""

from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

SUBJECT_CN = "icn26-battleship"

# Git for Windows 安裝資料夾裡放 openssl.exe 的位置；原生版（ucrt64、mingw64）優先
_GIT_OPENSSL_DIRS = ["ucrt64/bin", "mingw64/bin", "clangarm64/bin", "usr/bin"]


def find_openssl(which=shutil.which, environ=os.environ, windows=os.name == "nt"):
    """找 openssl 執行檔，找不到回傳 None。

    先找 PATH；Windows 上再去 Git for Windows 的安裝位置找
    （從 git.exe 的位置往回推，以及 Program Files、使用者安裝的預設位置）。
    參數是給測試替換用的。
    """
    found = which("openssl")
    if found or not windows:
        return found

    roots = []
    git = which("git")
    if git:  # 通常是 <Git>\cmd\git.exe 或 <Git>\bin\git.exe
        roots.append(pathlib.Path(git).resolve().parent.parent)
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        if environ.get(var):
            roots.append(pathlib.Path(environ[var]) / "Git")
    if environ.get("LOCALAPPDATA"):
        roots.append(pathlib.Path(environ["LOCALAPPDATA"]) / "Programs" / "Git")

    for root in roots:
        for sub in _GIT_OPENSSL_DIRS:
            exe = root / sub / "openssl.exe"
            if exe.is_file():
                return str(exe)
    return None


def gen_cert(out_dir: str | pathlib.Path = "certs", days: int = 365, force: bool = False):
    """產生憑證，回傳 (cert_path, key_path)。"""
    out = pathlib.Path(out_dir)
    cert, key = out / "server.crt", out / "server.key"
    if cert.exists() and key.exists() and not force:
        return cert, key

    openssl = find_openssl()
    if openssl is None:
        raise RuntimeError("找不到 openssl。Windows 請安裝 Git for Windows（https://git-scm.com），"
                           "其他系統請用套件管理員安裝 openssl")

    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256",
         "-days", str(days), "-keyout", str(key), "-out", str(cert),
         "-subj", f"/CN={SUBJECT_CN}",
         "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
        check=True, capture_output=True,
    )
    return cert, key


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="certs", help="輸出資料夾（預設 certs/）")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--force", action="store_true", help="覆蓋既有的憑證")
    args = ap.parse_args(argv)
    try:
        cert, key = gen_cert(args.out, args.days, args.force)
    except (RuntimeError, subprocess.CalledProcessError) as e:
        err = getattr(e, "stderr", b"") or b""
        print(f"產生失敗：{e}\n{err.decode(errors='replace')}", file=sys.stderr)
        return 1
    print(f"憑證：{cert}\n私鑰：{key}（不要 commit、不要傳給別人）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
