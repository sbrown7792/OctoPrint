# Maintaining the fork's metadata-locking fix

This branch (`maint/metadata-fix`) holds the tools and the procedure for keeping a patched OctoPrint release on the fork `sbrown7792/OctoPrint`. The owner's Raspberry Pi installs that release until upstream OctoPrint fixes the bug.

The scheduled cloud agent follows this file once a week. It has no other memory of past runs: it reads `state.json`, and it reports through the tracking issue named there.

## Background

### The bug (upstream `OctoPrint/OctoPrint`, `src/octoprint/filemanager/storage/local.py`)

- **The locks don't lock.** `_get_metadata_lock()` and `_get_persisted_metadata_lock()` yield their `RLock` without acquiring it, so `with self._get_metadata_lock(path):` gives no mutual exclusion.
- **Most writers take no lock at all.** This covers:
  - `set_additional_metadata()` and `remove_additional_metadata()`;
  - the history methods (`_add_history()`, `_update_history()`, `_delete_history()`, `_calculate_stats_from_history()`);
  - `get_storage_entry()`, which saves when an entry is dirty.
- **Overlapping writes lose data.** Each writer copies the cached metadata dict, changes it and saves all of it, so when two writers overlap the later save discards the earlier change.
- **Real-world effect:** right after an upload, core analysis and plugins (Obico layer count, Ultimaker Format Package thumbnail, File Check) write at the same moment. The `analysis` key gets lost, and Cura then waits forever at "Waiting for OctoPrint to complete analysis".

Two related problems are **already fixed upstream**, on `bugfix`/`dev`, commits `eab3383b3` and `4e7c55d5d` (2026-12-08). They were not released as of 2.0.3:

- the listing backfill bug, where `.metadata.json` was rewritten on every listing;
- the analysis being dropped for files that have no metadata entry.

### The fork's fix: branch `fix/metadata-lost-updates`

The branch is currently based on upstream tag `2.0.3` and has three commits:

1. `fix(storage): always keep a metadata entry for files in local storage`: Part 1. Upstream's own fixes supersede it from the first release that contains `eab3383b3` and `4e7c55d5d`; **drop it when porting onto such a release.**
2. `fix(storage): make .metadata.json read-modify-writes atomic`: Part 2, the commit that matters.
   - `_get_metadata_lock()` hands out ONE storage-wide `RLock`: the `_filelist_cache_mutex` that `_list_folder()` already holds for its whole read-modify-write.
   - It is one lock on purpose. `get_storage_entry()` on a folder recurses into `_list_folder()` through `_enrich_folder()`, so per-folder locks would be taken in opposite orders.
   - `_get_persisted_metadata_lock()` really acquires its lock, and it is only ever the innermost lock (file I/O).
   - These hold the lock across their read-modify-write: `set_additional_metadata()`, `remove_additional_metadata()`, the history methods, `_calculate_stats_from_history()`, `get_storage_entry()`, `_add_basic_metadata()`, the uncached part of `_get_metadata()`, and `add_file()`'s metadata block.
3. `perf(storage): write .metadata.json without indentation`: `_save_metadata()` uses `json.dumps(metadata, separators=(",", ":"), allow_nan=False)`. Indentation forces the slow pure-Python encoder.

Upstream added `_thumbnail_cache_mutex` in `87255a7dd`. On `dev` it only guards dict operations and never takes another lock, so it can't create a lock-order problem. Re-check that whenever you port.

### How the Pi consumes the fork

- OctoPrint's Software Update check for `octoprint` is overridden in the Pi's config.yaml (`plugins.softwareupdate.checks.octoprint`): `user: sbrown7792`, `repo: OctoPrint`, `pip: https://github.com/sbrown7792/OctoPrint/archive/{target_version}.zip`. Type `github_release`, stable channel.
- OctoPrint offers the newest **non-prerelease, non-draft** GitHub release on the fork whose version is higher than the installed one. The owner clicks Update.
- OctoPrint takes its version from `git archive` keywords (`src/octoprint/_version.py`, `git_refnames`). A release must therefore be a **tag** named `<upstream version>.post<N>`, for example `2.0.4.post1`, so the archive installs with that version.
- Without a tag in `git_refnames` the version becomes `0+unknown.g<sha>`, which breaks plugin compatibility checks. **Never publish a release without verifying this.**

## Hard rules

- **Never** open, comment on or otherwise touch pull requests, issues, discussions or anything else on upstream `OctoPrint/OctoPrint`. That project bans AI-generated contributions. Write only to `sbrown7792/OctoPrint`.
- **Never** publish a fork release unless every check in "Port and release" passed.
- **Never** delete or move existing tags or releases. If a published release needs a fix, publish `.post<N+1>`.
- Release only on upstream **stable** releases: tags matching `^\d+\.\d+\.\d+$`. Ignore `rc`, `dev` and other prerelease tags.
- If anything is ambiguous, or porting needs judgement you are not confident about, don't release. Push your work to `port/<version>` and explain it in the tracking issue.

## Procedure for each run

All paths are relative to a checkout of the fork.

1. **Setup.**
   - Make sure `upstream` points at `https://github.com/OctoPrint/OctoPrint`, then `git fetch upstream --tags` plus `git fetch upstream dev bugfix main`.
   - Fetch `origin` as well, including `fix/metadata-lost-updates`, `maint/metadata-fix` and tags.
   - Use `git ls-remote --tags upstream` to tell upstream's tags apart from the fork's own `.post` tags.
2. **Read state.** Check out `maint/metadata-fix` in a separate worktree and read `state.json`.
3. **Sync the fork's `dev`.** Fast-forward `origin/dev` to `upstream/dev` (`git push origin upstream/dev:refs/heads/dev`). If it isn't a fast-forward, skip it and mention that in the summary.
4. **Find what's new since `state.json`:**
   - new upstream stable tags newer than `last_upstream_release`;
   - new commits on `upstream/bugfix` and `upstream/dev` since the recorded SHAs that touch `src/octoprint/filemanager/` (`git log --oneline <old>..upstream/<branch> -- src/octoprint/filemanager/`).
5. **Nothing relevant?** If there is no new stable tag and no new filemanager commit, update the SHAs and `last_run` in `state.json`, commit and push `maint/metadata-fix`, and stop with a one-line summary. Don't touch the tracking issue.
6. **Test upstream** whenever there are new filemanager commits or a new stable tag. Test the tip of `upstream/dev`, and the new tag if there is one:
   - Create a fresh venv (Python ≥ 3.11) and `pip install <checkout>`. A non-editable install of a git worktree is fine.
   - From a directory outside the checkout, run with `python -I`:
     - `tools/repro_writers.py` 5×: fixed only if every run prints `missing: none`;
     - `tools/repro_race.py` 2×: the entry must contain `'user'` and `analysis stored` must not be `None`;
     - `tools/repro_metadata_entry.py` once: no rewrites across listings, and analysis stored for both files.
   - Read the code as well: do the lock helpers really acquire? Do all read-modify-writes of `.metadata.json` hold a lock?
   - The scripts drive `LocalFileStorage` directly. If upstream changed an API they use, adapt the script minimally and say so.
   - "Fixed upstream" means all repro runs pass **and** the code shows real locking.
7. **Fixed in a released stable tag?** Don't port. Comment on the tracking issue:
   - say that upstream release `<tag>` fixes it, with evidence;
   - tell the owner to switch the Pi back to upstream, using the steps in "Switching the Pi back to upstream" below;
   - set `bug_status` to `fixed upstream in <tag>`.

   Fixed only on `dev`/`bugfix`, not yet released? Comment once with the commits, then keep watching for the release.
8. **Port and release** when there's a new stable tag `X` and the bug is still present in `X`:
   1. `git switch -c port/X X`. Cherry-pick the fix commits (Part 2 and the compact-JSON commit). Drop Part 1 if `X` contains `eab3383b3` and `4e7c55d5d` (`git merge-base --is-ancestor`); otherwise keep it. Resolve conflicts so that the result keeps all of upstream's own changes and satisfies the Part 2 design above. Check whether upstream added any new read-modify-write of `.metadata.json` or any new lock, and cover them.
   2. Run `ruff format` and `ruff check` on the changed file, with the ruff version pinned in `X`'s `.pre-commit-config.yaml`.
   3. Run `pytest -q tests/filemanager` in a venv where the **ported** code is installed, from the port checkout. Make sure the tests import that install (print `octoprint.filemanager.storage.local.__file__`). Compare against unpatched `X`: there must be no new failures.
   4. Run the three repro scripts as in step 6 against the ported install. All must pass: writers `missing: none` 5/5.
   5. Run `tools/stress_locks.py` twice. Each run must end with `no deadlock` and `unexpected errors: 0`.
   6. Check that `requires-python` in `X`'s `pyproject.toml` allows 3.11, because the Pi runs Python 3.11.2. If it doesn't, stop and report.
   7. Only if everything passed:
      - force-update `fix/metadata-lost-updates` to `port/X` (`git push --force-with-lease origin port/X:fix/metadata-lost-updates`);
      - create an annotated tag `X.post1` on its head and push it;
      - `gh release create X.post1 --repo sbrown7792/OctoPrint --verify-tag --title X.post1 --notes "<upstream X + fork fix; summary of the port>"`, not a draft and not a prerelease.
   8. Verify: download `https://github.com/sbrown7792/OctoPrint/archive/X.post1.zip` and confirm that `src/octoprint/_version.py` has `tag: X.post1` in `git_refnames`. Then build a wheel from it (`pip wheel --no-deps`) and confirm the file name is `octoprint-X.post1-*.whl`.
   9. Comment on the tracking issue:
      - the new release is available;
      - what changed in the port;
      - the test results;
      - a pointer to upstream's release notes for `X`. Flag a minor or major version change (for example 2.0 → 2.1) prominently.

      Then add: "Your OctoPrint will offer the update; install it when nothing is printing. Afterwards, check that FilamentManager and PrintHistory still load, since they carry local fixes on the Pi."
9. **Update state.** Write the new values to `state.json` (SHAs, `last_upstream_release`, `fork_release`, `bug_status`, `last_run`, plus a short `notes` line). Commit and push `maint/metadata-fix`.
10. **Report.** Comment on the tracking issue only when something relevant happened (steps 6–8 or a failure). Always end the run with a short summary.

## Switching the Pi back to upstream

These steps go in the tracking issue for the owner. Run them on the Pi when nothing is printing:

    sudo service octoprint stop
    ~/oprint/bin/octoprint config set plugins.softwareupdate.checks.octoprint.user OctoPrint
    ~/oprint/bin/octoprint config set plugins.softwareupdate.checks.octoprint.pip "https://github.com/OctoPrint/OctoPrint/archive/{target_version}.zip"
    sudo service octoprint start

These set the two values back to upstream's defaults. Don't use `octoprint config remove`: it writes `null` into config.yaml, and a `null` user breaks the update check.

OctoPrint then checks upstream again and offers the upstream release whose version is higher than the installed `X.postN`. If the fix ships in a release whose version is *not* higher than the installed fork version, reinstall it explicitly: `~/oprint/bin/pip install https://github.com/OctoPrint/OctoPrint/archive/<tag>.zip`, then restart.
