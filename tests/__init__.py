"""测试公共路径：把 scripts/ 挂到 sys.path，模拟 update.py 的运行方式。"""
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
