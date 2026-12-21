import pathlib
import sys

# 讓測試可以直接 import src/ 的模組（ui_terminal、netproto 等）
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
