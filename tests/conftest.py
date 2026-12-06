import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# The tests never ask GitHub for a newer release.
os.environ["HEAT3D_NO_UPDATE"] = "1"
