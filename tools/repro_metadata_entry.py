"""Reproduction 1: a file in the uploads folder that has no .metadata.json entry never gets one.
Every listing re-saves unchanged .metadata.json, and the file's analysis result is dropped.
No server, no printer; plugin system in safe mode (bundled plugins only)."""
import hashlib
import json
import os
import tempfile

import octoprint
from octoprint.filemanager.storage.local import LocalFileStorage
from octoprint.filemanager.util import DiskFileWrapper

print(f"OctoPrint {octoprint.__version__}")

basedir = tempfile.mkdtemp(prefix="op-basedir-")
octoprint.init_pluginsystem(octoprint.init_settings(basedir, None), safe_mode=True)

base = tempfile.mkdtemp(prefix="op-repro-")
meta_path = os.path.join(base, ".metadata.json")
storage = LocalFileStorage(base)

# control: a normal upload with a user gets an entry at upload time
fd, tmp = tempfile.mkstemp(suffix=".gcode")
os.write(fd, b"G28\n")
os.close(fd)
storage.add_file("uploaded.gcode", DiskFileWrapper("uploaded.gcode", tmp), user="someuser")

# a file without an entry: e.g. copied into the uploads folder directly (SSH/Samba),
# or an upload whose entry was lost to the race in reproduction 2
open(os.path.join(base, "copied.gcode"), "w").write("G28\n")


def on_disk():
    raw = open(meta_path, "rb").read()
    return json.loads(raw), (os.stat(meta_path).st_mtime_ns, hashlib.sha1(raw).hexdigest()[:10])


stamps = []
for i in range(3):
    storage.list_storage_entries(force_refresh=True)
    meta, stamp = on_disk()
    stamps.append(stamp)
    print(f"after listing {i + 1}: entries on disk = {sorted(meta)}  (mtime_ns, sha1) = {stamp}")

print(f"=> distinct .metadata.json writes across 3 listings: {len({s[0] for s in stamps})}, "
      f"content identical: {len({s[1] for s in stamps}) == 1}")

for name in ("uploaded.gcode", "copied.gcode"):
    storage.set_additional_metadata(name, "analysis", {"estimatedPrintTime": 123.0}, overwrite=True)
    print(f"analysis stored for {name}: {storage.get_additional_metadata(name, 'analysis')}")
