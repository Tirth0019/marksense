"""Let tools import the app modules when run as `python3 tools/x.py`."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
