"""Reproduction 2: an upload WITH a user loses its .metadata.json entry when a folder listing
starts after the uploaded file has landed on disk but before add_file() has finished saving
the metadata. With a large .metadata.json that save is slow (~1 s here, ~6 s on a Pi 3B+),
so this is the window. Afterwards every listing re-saves unchanged metadata, and the file's
analysis result is dropped. No server, no printer; plugin system in safe mode."""
import json
import os
import tempfile
import threading

import octoprint
from octoprint.filemanager.storage.local import LocalFileStorage
from octoprint.filemanager.util import DiskFileWrapper

basedir = tempfile.mkdtemp(prefix="op-basedir-")
octoprint.init_pluginsystem(octoprint.init_settings(basedir, None), safe_mode=True)

base = tempfile.mkdtemp(prefix="op-race-")
meta_path = os.path.join(base, ".metadata.json")

# a large .metadata.json, like a long-lived instance with PrintTimeGenius analysis data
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
storage.list_storage_entries()  # warm the metadata cache, as on a running instance

landed = threading.Event()


class Upload(DiskFileWrapper):
    def save(self, path, *args, **kwargs):
        super().save(path, *args, **kwargs)
        landed.set()  # the file is on disk; add_file() now saves its metadata entry


def lister():
    # e.g. a GET /api/files from the web UI or another client arriving during the upload
    landed.wait()
    storage.list_storage_entries(force_refresh=True)


t = threading.Thread(target=lister)
t.start()
fd, tmp = tempfile.mkstemp(suffix=".gcode")
os.write(fd, b"G28\n")
os.close(fd)
storage.add_file("new.gcode", Upload("new.gcode", tmp), user="someuser")
t.join()

print("entry for new.gcode on disk:", json.load(open(meta_path)).get("new.gcode"))
m1 = os.stat(meta_path).st_mtime_ns
storage.list_storage_entries(force_refresh=True)
print("a later plain listing rewrote .metadata.json:", os.stat(meta_path).st_mtime_ns != m1)
storage.set_additional_metadata("new.gcode", "analysis", {"estimatedPrintTime": 123.0}, overwrite=True)
print("analysis stored for new.gcode:", storage.get_additional_metadata("new.gcode", "analysis"))
