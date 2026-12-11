"""Daily backups of KITT's user and order data, on the Pi, and restoring one.

What is backed up, from services/data: kitt_users.json, kitt_adjustments.jsonl, admin_audit.jsonl,
roster_overrides.json (each only if it exists) and orders.db (copied with SQLite's backup API, so the
copy is consistent even while the web app or KITT LINK is writing).

Where: services/data/backups/YYYY-MM-DD/, one folder per day (plus backups/manual-<time>/ for each
"Backup now" in KITT LINK's Users & totals tab), with a manifest.json that lists what
was copied and what did not exist yet. A backup is built in a temporary folder and renamed when
complete, so a folder with a manifest is always a whole backup. daily_backup() makes today's backup
once (calling it again the same day does nothing) and deletes backups older than 30 days.

Restore: restore() first backs up the current state to backups/pre-restore-<time>/, then copies the
chosen backup's files back. Two limits:

- admin_audit.jsonl is never rolled back. The audit log only grows; the restore itself is added to it.
- If the backup has no orders.db (it was made before the first order), the current orders.db is left
  as it is, and the result says so.

Nothing here opens a serial port or talks to a board. Python 3.11 compatible. Standard library only.

Command line::

    python3 -m services.pi_services.kitt_backup --now            # today's backup (if not made yet)
    python3 -m services.pi_services.kitt_backup --list
    python3 -m services.pi_services.kitt_backup --restore 2026-12-09
"""

from __future__ import annotations

import argparse
import datetime as dt
import getpass
import json
import os
import pathlib
import re
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from services.pi_services import kitt_users as ku

BACKUP_DIR = "backups"
MANIFEST = "manifest.json"
ORDERS_DB = ku.ORDERS_DB
ROSTER_OVERRIDES = "roster_overrides.json"
FILES = (ku.USERS_FILE, ku.ADJUSTMENTS_FILE, ku.AUDIT_FILE, ROSTER_OVERRIDES)
NOT_RESTORED = (ku.AUDIT_FILE,)
KEEP_DAYS = 30
DAILY_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")
PRE_RESTORE_RE = re.compile(r"^pre-restore-(\d{4}-\d{2}-\d{2})T(\d{6})(?:-\d+)?$")
MANUAL_RE = re.compile(r"^manual-(\d{4}-\d{2}-\d{2})T(\d{6})(?:-\d+)?$")


class BackupError(RuntimeError):
    """A backup or restore that cannot be done; the message is plain English."""


@dataclass
class Backup:
    name: str
    path: pathlib.Path
    kind: str                       # "daily", "manual" (Backup now) or "pre-restore"
    day: dt.date
    files: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    made: str = ""
    problem: str = ""               # "" for a complete backup


@dataclass
class RestoreResult:
    restored_from: str
    pre_restore: pathlib.Path
    restored: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    left: List[str] = field(default_factory=list)


def backups_dir(data_dir: pathlib.Path) -> pathlib.Path:
    return pathlib.Path(data_dir) / BACKUP_DIR


def _day_of(name: str) -> Optional[dt.date]:
    match = DAILY_RE.match(name) or PRE_RESTORE_RE.match(name) or MANUAL_RE.match(name)
    if not match:
        return None
    try:
        return dt.date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _copy_db(src: pathlib.Path, dst: pathlib.Path) -> None:
    """A consistent copy of a SQLite database with the backup API. ``dst`` gets the same contents."""
    source = sqlite3.connect(src.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        target = sqlite3.connect(dst)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def _copy_file(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Copy so that ``dst`` is either the old file or the whole new one."""
    tmp = dst.with_name(f".{dst.name}.tmp-{os.getpid()}")
    try:
        shutil.copy2(src, tmp)
        with open(tmp, "rb") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink()


def _make(data_dir: pathlib.Path, name: str, kind: str, now: dt.datetime) -> pathlib.Path:
    """Copy the data files into backups/<name>/ (built in a temporary folder, then renamed)."""
    data_dir = pathlib.Path(data_dir)
    final = backups_dir(data_dir) / name
    tmp = backups_dir(data_dir) / f".tmp-{name}-{os.getpid()}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    manifest = {"name": name, "kind": kind, "made": ku.iso(now), "files": [], "missing": [], "problems": []}
    try:
        for fname in FILES:
            src = data_dir / fname
            if src.is_file():
                shutil.copy2(src, tmp / fname)
                manifest["files"].append(fname)
            else:
                manifest["missing"].append(fname)
        db = data_dir / ORDERS_DB
        if db.is_file():
            try:
                _copy_db(db, tmp / ORDERS_DB)
            except sqlite3.Error as exc:
                (tmp / ORDERS_DB).unlink(missing_ok=True)
                shutil.copy2(db, tmp / ORDERS_DB)
                manifest["problems"].append(f"{ORDERS_DB} copied as a plain file: {exc}")
            manifest["files"].append(ORDERS_DB)
        else:
            manifest["missing"].append(ORDERS_DB)
        ku.atomic_write_text(tmp / MANIFEST, json.dumps(manifest, indent=2) + "\n")
        if final.exists():
            shutil.rmtree(final)          # only an incomplete folder (no manifest) reaches here
        os.rename(tmp, final)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    return final


def prune(data_dir: pathlib.Path, now: Optional[dt.datetime] = None, keep_days: int = KEEP_DAYS) -> List[str]:
    """Delete backups older than ``keep_days`` days (today counts as day 1). Returns their names."""
    today = ku.aware(now or ku.now_local()).astimezone().date()
    oldest_kept = today - dt.timedelta(days=keep_days - 1)
    removed = []
    folder = backups_dir(data_dir)
    if not folder.is_dir():
        return removed
    for path in sorted(folder.iterdir()):
        day = _day_of(path.name)
        if path.is_dir() and day is not None and day < oldest_kept:
            shutil.rmtree(path)
            removed.append(path.name)
    return removed


def daily_backup(data_dir: pathlib.Path = ku.DATA_DIR, now: Optional[dt.datetime] = None) -> Optional[pathlib.Path]:
    """Make today's backup if it is not made yet, then delete old ones. Returns the new folder, or
    None if today's backup already existed."""
    now = ku.aware(now or ku.now_local())
    name = now.astimezone().date().isoformat()
    final = backups_dir(data_dir) / name
    made = None
    if not (final / MANIFEST).is_file():
        made = _make(data_dir, name, "daily", now)
    prune(data_dir, now)
    return made


def _stamped(data_dir: pathlib.Path, prefix: str, now: dt.datetime) -> str:
    """A new folder name such as manual-2026-12-10T153000 (with -2, -3 if made in the same second)."""
    stamp = now.astimezone().strftime("%Y-%m-%dT%H%M%S")
    name, n = f"{prefix}-{stamp}", 1
    while (backups_dir(data_dir) / name).exists():
        n += 1
        name = f"{prefix}-{stamp}-{n}"
    return name


def backup_now(data_dir: pathlib.Path = ku.DATA_DIR, by: str = "", now: Optional[dt.datetime] = None) -> pathlib.Path:
    """An extra backup made on request (KITT LINK's Backup now button), as backups/manual-<time>/. It is
    kept 30 days like the daily ones, and written to the audit log."""
    by = " ".join(str(by or "").split())
    if not by:
        raise BackupError("Say who is making the backup.")
    now = ku.aware(now or ku.now_local())
    made = _make(data_dir, _stamped(data_dir, "manual", now), "manual", now)
    try:
        ku.audit(data_dir, "backup", by, None, {"backup": made.name}, now)
    except OSError as exc:              # every admin action is logged: no log line, no backup
        try:
            shutil.rmtree(made)
        except OSError as undo_exc:
            raise BackupError(f"Cannot write the audit log ({exc}); backup {made.name} was made but could "
                              f"not be removed ({undo_exc}).") from exc
        raise BackupError(f"Cannot write the audit log ({exc}), so no backup was made.") from exc
    return made


def list_backups(data_dir: pathlib.Path = ku.DATA_DIR) -> List[Backup]:
    """Backups, newest first. One without a readable manifest is listed with a problem."""
    out = []
    folder = backups_dir(data_dir)
    if not folder.is_dir():
        return out
    for path in folder.iterdir():
        day = _day_of(path.name)
        if not path.is_dir() or day is None:
            continue
        kind = "daily" if DAILY_RE.match(path.name) else "manual" if MANUAL_RE.match(path.name) else "pre-restore"
        backup = Backup(path.name, path, kind, day)
        try:
            manifest = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
            backup.files = [str(f) for f in manifest.get("files", [])]
            backup.missing = [str(f) for f in manifest.get("missing", [])]
            backup.made = str(manifest.get("made", ""))
        except FileNotFoundError:
            backup.problem = "incomplete: no manifest"
        except (OSError, ValueError, AttributeError) as exc:
            backup.problem = f"cannot read the manifest: {exc}"
        out.append(backup)
    return sorted(out, key=lambda b: (b.made or b.day.isoformat(), b.name), reverse=True)


def restore(name: str, data_dir: pathlib.Path = ku.DATA_DIR, by: str = "", now: Optional[dt.datetime] = None) -> RestoreResult:
    """Back up the current state to pre-restore-<time>, then copy backup ``name`` (a date such as
    2026-12-09, or a pre-restore folder name) back. Written to the audit log."""
    data_dir = pathlib.Path(data_dir)
    by = " ".join(str(by or "").split())
    if not by:
        raise BackupError("Say who is restoring.")
    now = ku.aware(now or ku.now_local())
    chosen = next((b for b in list_backups(data_dir) if b.name == str(name).strip()), None)
    if chosen is None:
        raise BackupError(f"There is no backup called {name}.")
    if chosen.problem:
        raise BackupError(f"Backup {chosen.name} cannot be restored: {chosen.problem}.")
    for fname in chosen.files:
        if not (chosen.path / fname).is_file():
            raise BackupError(f"Backup {chosen.name} is missing {fname}; nothing was restored.")

    pre_name = _stamped(data_dir, "pre-restore", now)
    result = RestoreResult(chosen.name, _make(data_dir, pre_name, "pre-restore", now))

    # What will change, worked out first: the audit line is written before anything is replaced, so a
    # restore that cannot be logged replaces nothing.
    plan: List[Tuple[str, bool]] = []          # (file, True: copy it back / False: remove it)
    for fname in FILES:
        if fname in NOT_RESTORED:
            continue
        if fname in chosen.files:
            plan.append((fname, True))
            result.restored.append(fname)
        elif (data_dir / fname).exists():
            plan.append((fname, False))        # it did not exist then; the pre-restore backup has it
            result.removed.append(fname)
    if ORDERS_DB in chosen.files:
        result.restored.append(ORDERS_DB)
    elif (data_dir / ORDERS_DB).exists():
        result.left.append(ORDERS_DB)
    result.left += [f for f in NOT_RESTORED]
    try:
        ku.audit(data_dir, "restore", by, {"current_state_saved_as": result.pre_restore.name},
                 {"restored_from": chosen.name, "restored": result.restored, "removed": result.removed,
                  "left_as_is": result.left}, now)
    except OSError as exc:
        raise BackupError(f"Cannot write the audit log ({exc}), so nothing was restored.") from exc

    try:
        for fname, copy in plan:
            live = data_dir / fname
            if copy:
                _copy_file(chosen.path / fname, live)
            else:
                live.unlink()
        if ORDERS_DB in chosen.files:
            _copy_db(chosen.path / ORDERS_DB, data_dir / ORDERS_DB)
    except (OSError, sqlite3.Error) as exc:
        try:
            ku.audit(data_dir, "restore_failed", by, {"restoring_from": chosen.name},
                     {"error": str(exc), "state_before_saved_as": result.pre_restore.name}, now)
        except OSError:
            pass
        raise BackupError(f"Restore from {chosen.name} failed part way ({exc}). The state before is saved as "
                          f"{result.pre_restore.name}: restore that to go back.") from exc
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m services.pi_services.kitt_backup",
                                     description="Back up KITT's users and orders, list the backups, or restore one.")
    parser.add_argument("--data-dir", type=pathlib.Path, default=ku.DATA_DIR,
                        help="folder of the data files (default: services/data)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--now", action="store_true", help="make today's backup if it is not made yet (default)")
    action.add_argument("--list", action="store_true", help="list the backups, newest first")
    action.add_argument("--restore", metavar="DATE", help="restore a backup (the current state is backed up first)")
    return parser


def main(argv: Optional[list] = None, out=None, err=None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    args = build_parser().parse_args(argv)
    try:
        if args.list:
            backups = list_backups(args.data_dir)
            for b in backups:
                detail = b.problem or ", ".join(b.files) or "no files"
                print(f"{b.name:<30} {b.kind:<12} {detail}", file=out)
            print(f"{len(backups)} backup(s) in {backups_dir(args.data_dir)}", file=out)
        elif args.restore:
            result = restore(args.restore, args.data_dir, by=f"terminal ({getpass.getuser()})")
            print(f"Current state saved as {result.pre_restore.name}.", file=out)
            print(f"Restored from {result.restored_from}: {', '.join(result.restored) or 'nothing'}.", file=out)
            if result.removed:
                print(f"Removed (not in that backup): {', '.join(result.removed)}.", file=out)
            print(f"Left as it is: {', '.join(result.left)}.", file=out)
        else:
            made = daily_backup(args.data_dir)
            print(f"Backup made: {made}" if made else "Today's backup already exists.", file=out)
    except (BackupError, OSError, sqlite3.Error) as exc:
        print(f"Not done: {exc}", file=err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
