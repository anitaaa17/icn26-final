import pathlib
import sys

# 讓測試可以直接 `import netproto`（程式碼放在 src/）
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
