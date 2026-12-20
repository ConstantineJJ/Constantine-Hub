"""Package the private stdio diagnostic without the workstation or model assets."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

here = Path(__file__).resolve().parent
repo = here.parents[1]
src = here / "reaper-mcp"
version = json.loads((src / "plugin.json").read_text(encoding="utf-8"))["version"]
out = repo / "artifacts" / f"Reaper-MCP-{version}.zip"
out.parent.mkdir(exist_ok=True)
with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
    for name in ("plugin.json", "mcp.json", "server.py"):
        z.write(src / name, "reaper-mcp/" + name)
    z.write(repo / "apps/ConstantineHub/Assets/reaper_avatar_5.png", "reaper-mcp/assets/reaper.png")
with ZipFile(out) as z:
    assert z.testzip() is None and len(z.infolist()) == 4
print(out.name)
