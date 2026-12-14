"""Deadlock/consistency stress for the metadata locking: folders, recursion, moves, copies,
removals, metadata writes and listings from many threads at once. Fails (exit 2) on a hang."""
import faulthandler
import json
import os
import random
import tempfile
import threading
import time

import octoprint
from octoprint.filemanager.storage.local import LocalFileStorage
from octoprint.filemanager.util import DiskFileWrapper

faulthandler.dump_traceback_later(240, exit=True)
basedir = tempfile.mkdtemp(prefix="op-basedir-")
octoprint.init_pluginsystem(octoprint.init_settings(basedir, None), safe_mode=True)
base = tempfile.mkdtemp(prefix="op-stress-")
storage = LocalFileStorage(base)
storage.add_folder("sub")
storage.add_folder("sub/deeper")


def tmpfile():
    fd, tmp = tempfile.mkstemp(suffix=".gcode")
    os.write(fd, b"G28\n" * 50)
    os.close(fd)
    return tmp


for i in range(40):
    for folder in ("", "sub/", "sub/deeper/"):
        storage.add_file(f"{folder}f{i}.gcode", DiskFileWrapper(f"f{i}.gcode", tmpfile()), user="u")

stop = time.time() + 20
errors = []
counts = {}


def worker(kind):
    rnd = random.Random(hash(kind))
    n = 0
    while time.time() < stop:
        folder = rnd.choice(["", "sub/", "sub/deeper/"])
        i = rnd.randrange(40)
        p = f"{folder}f{i}.gcode"
        try:
            if kind == "list":
                storage.list_storage_entries(force_refresh=True)
            elif kind == "entry":
                storage.get_storage_entry(rnd.choice(["sub", "sub/deeper", p]))
            elif kind == "meta":
                storage.set_additional_metadata(p, f"k{rnd.randrange(3)}", {"v": n}, overwrite=True)
            elif kind == "unmeta":
                storage.remove_additional_metadata(p, f"k{rnd.randrange(3)}")
            elif kind == "upload":
                storage.add_file(f"{folder}up{i}.gcode", DiskFileWrapper("x.gcode", tmpfile()), user="u", allow_overwrite=True)
            elif kind == "move":
                src = f"{folder}up{i}.gcode"
                dst = f"{rnd.choice(['', 'sub/', 'sub/deeper/'])}mv{i}_{n}.gcode"
                if storage.file_exists(src):
                    storage.move_file(src, dst)
                    storage.copy_file(dst, src.replace("up", "cp"))
                    storage.remove_file(dst)
            elif kind == "history":
                storage.add_history(p, {"timestamp": time.time(), "success": True, "printTime": 10.0,
                                        "printerProfile": "_default"})
        except Exception as e:  # races on files that another thread just moved are fine
            if not isinstance(e, (FileNotFoundError,)) and "does not exist" not in str(e) and "already exist" not in str(e):
                errors.append(f"{kind}: {type(e).__name__}: {e}")
        n += 1
    counts[kind] = n


kinds = ["list", "list", "entry", "entry", "meta", "meta", "unmeta", "upload", "move", "history"]
threads = [threading.Thread(target=worker, args=(k,)) for k in kinds]
for t in threads:
    t.start()
for t in threads:
    t.join()
for folder in ("", "sub", "sub/deeper"):
    json.load(open(os.path.join(base, folder, ".metadata.json")))
print("no deadlock; ops:", counts)
print("unexpected errors:", len(errors), errors[:5])
