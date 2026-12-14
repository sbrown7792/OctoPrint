"""Reproduction 3: concurrent metadata writers overwrite each other. After an upload, several
writers update the new file's entry at about the same time: core analysis, and plugins
via file_manager.set_additional_metadata() (here: obico layer count, Ultimaker Format Package
thumbnail + thumbnail_src, file_check). set_additional_metadata() reads the cached metadata,
copies it, adds its key and saves, with no lock. With a large .metadata.json each save takes
seconds, so overlapping writers drop each other's keys, often including "analysis".
No server, no printer; plugin system in safe mode."""
import faulthandler
import json
import os
import sys
import tempfile
import threading

import octoprint
from octoprint.filemanager.storage.local import LocalFileStorage
from octoprint.filemanager.util import DiskFileWrapper

faulthandler.dump_traceback_later(300, exit=True)  # deadlock guard

basedir = tempfile.mkdtemp(prefix="op-basedir-")
octoprint.init_pluginsystem(octoprint.init_settings(basedir, None), safe_mode=True)

base = tempfile.mkdtemp(prefix="op-writers-")
meta_path = os.path.join(base, ".metadata.json")
N = 330
big = {}
for i in range(N):
    name = f"old_{i:03d}.gcode"
    open(os.path.join(base, name), "w").write("G28\n")
    big[name] = {"notes": [], "analysis": {"estimatedPrintTime": 1.0,
                                           "progress": [[j * 0.001, j * 1.5] for j in range(900)]}}
json.dump(big, open(meta_path, "w"), indent=2)
print(f"OctoPrint {octoprint.__version__}, .metadata.json {os.path.getsize(meta_path) / 1e6:.1f} MB, {N} entries")

storage = LocalFileStorage(base)
storage.list_storage_entries()

fd, tmp = tempfile.mkstemp(suffix=".gcode")
os.write(fd, b"G28\n")
os.close(fd)
storage.add_file("new.gcode", DiskFileWrapper("new.gcode", tmp), user="someuser")

writers = {
    "analysis": lambda: storage.set_additional_metadata("new.gcode", "analysis", {"estimatedPrintTime": 123.0}, overwrite=True),
    "obico": lambda: storage.set_additional_metadata("new.gcode", "obico", {"totalLayerCount": 303}, overwrite=True),
    "thumbnail": lambda: (storage.set_additional_metadata("new.gcode", "thumbnail", "plugin/x/thumb.png", overwrite=True),
                          storage.set_additional_metadata("new.gcode", "thumbnail_src", "x", overwrite=True)),
    "file_check": lambda: storage.set_additional_metadata("new.gcode", "file_check", {"version": 1, "checks": []}, overwrite=True),
}
go = threading.Barrier(len(writers) + 1)


def run(fn):
    go.wait()
    fn()


def poller():  # e.g. a client polling GET /api/files/local/new.gcode
    go.wait()
    for _ in range(5):
        storage.get_storage_entry("new.gcode")


threads = [threading.Thread(target=run, args=(fn,)) for fn in writers.values()] + [threading.Thread(target=poller)]
for t in threads:
    t.start()
for t in threads:
    t.join()

entry = json.load(open(meta_path)).get("new.gcode") or {}
expected = ["user", "analysis", "obico", "thumbnail", "thumbnail_src", "file_check"]
print("keys on disk:", sorted(entry))
print("missing:", [k for k in expected if k not in entry] or "none")
sys.exit(0 if all(k in entry for k in expected) else 1)
