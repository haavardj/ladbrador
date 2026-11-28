"""Rebuild badge.svg from mascot.svg, then run render.py for the PNGs.

The badge embeds a copy of the mascot drawing, so that the SVG stands
on its own. Run this after editing mascot.svg:  python build_badge.py
"""
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPEN = '<g transform="translate(-26 6) scale(0.527)">'

mascot = (HERE / "mascot.svg").read_text(encoding="utf-8")
body = mascot[mascot.index(">", mascot.index("<svg")) + 1 : mascot.rindex("</svg>")]
body = re.sub(r"<title>.*?</title>", "", body, flags=re.S)
# Ids must not clash with the badge's own.
for name in ("fur", "bite"):
    body = body.replace(f'id="{name}"', f'id="m-{name}"').replace(f"url(#{name})", f"url(#m-{name})")

badge = (HERE / "badge.svg").read_text(encoding="utf-8")
start = badge.index(OPEN)
end = badge.index("</g>\n  </g>", start)
(HERE / "badge.svg").write_bytes((badge[:start] + OPEN + body + badge[end:]).encode("utf-8"))
print("badge.svg rebuilt")
subprocess.run([sys.executable, str(HERE / "render.py")], check=True)
