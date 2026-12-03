"""Write a synthetic closet file. Usage: python scripts/make_sample_data.py [FILE]"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from loancloset import core, sample  # noqa: E402

path = sys.argv[1] if len(sys.argv) > 1 else "sample.db"
if os.path.exists(path):
    sys.exit(f"{path} already exists. Pick a new name.")
conn = core.connect(path)
sample.build(conn)
conn.close()
print(f"Wrote {path}. Use it with: --db {path} --today {sample.DEMO_TODAY}")
