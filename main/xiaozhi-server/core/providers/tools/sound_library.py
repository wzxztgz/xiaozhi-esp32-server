"""Single-instance persistent sound collection with a separate last-played pointer."""
import atexit
import hashlib
import logging
from contextlib import contextmanager
import os
import re
import sqlite3
import threading
import uuid
from pathlib import Path

_lock = threading.RLock()
_initialized = set()
_leases = {}
_directory_locks = {}
_log = logging.getLogger(__name__)


def owner_key(conn):
    identity = getattr(conn, "user_id", None)
    value = ("user:" + str(identity)) if identity else ("device:" + str(getattr(conn, "device_id", "") or ""))
    if value == "device:":
        raise ValueError("Sound reuse requires a device identity")
    return hashlib.sha256(value.encode()).hexdigest()


def safe_name(description):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", description).strip(" ._")[:60].rstrip(" .")
    return (text or "sound") + "_" + uuid.uuid4().hex[:12] + ".mp3"


def _managed_name(filename):
    return Path(filename).name == filename and bool(re.fullmatch(r"[^/\\]+_[0-9a-f]{12}\.(?:mp3|part)", filename))


def _acquire_directory(root):
    key = str(root)
    if key in _directory_locks:
        return
    handle = (root / "library.lock").open("a+b")
    try:
        handle.seek(0, os.SEEK_END)
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError("Sound directory is already used by another process") from None
    _directory_locks[key] = handle


def _release_directories():
    for handle in _directory_locks.values():
        handle.close()
    _directory_locks.clear()


atexit.register(_release_directories)


class SoundLease:
    def __init__(self, library, item_id, owner, filename, description, loop):
        self.library, self.item_id, self.owner = library, item_id, owner
        self.filename, self.description, self.loop = filename, description, loop
        self.closed = False
        key = (str(library.root), filename)
        _leases[key] = _leases.get(key, 0) + 1

    @property
    def path(self):
        return self.library.audio / self.filename

    def cleanup(self):
        with _lock:
            if self.closed:
                return
            self.closed = True
            key = (str(self.library.root), self.filename)
            count = _leases.get(key, 0) - 1
            if count > 0:
                _leases[key] = count
            else:
                _leases.pop(key, None)
                self.library._remove_unreferenced(self.filename)

    def __del__(self):
        try:
            self.cleanup()
        except Exception:
            pass


class SoundLibrary:
    def __init__(self, root=None):
        self.root = Path(root or Path(__file__).resolve().parents[3] / "data/sound_library").resolve()
        self.audio = self.root / "audio"
        with _lock:
            self.audio.mkdir(parents=True, exist_ok=True)
            _acquire_directory(self.root)
            with self._db() as db:
                db.execute("CREATE TABLE IF NOT EXISTS sound_items (id TEXT PRIMARY KEY, owner TEXT NOT NULL, filename TEXT UNIQUE NOT NULL, description TEXT NOT NULL, loop INTEGER NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
                db.execute("CREATE INDEX IF NOT EXISTS sound_owner ON sound_items(owner)")
                db.execute("CREATE TABLE IF NOT EXISTS last_sound (owner TEXT PRIMARY KEY, sound_id TEXT NOT NULL)")
                if db.execute("PRAGMA user_version").fetchone()[0] < 2:
                    legacy = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sounds'").fetchone()
                    if legacy:
                        for owner, filename, description, loop in db.execute("SELECT owner,filename,description,loop FROM sounds").fetchall():
                            item_id = uuid.uuid4().hex
                            db.execute("INSERT OR IGNORE INTO sound_items(id,owner,filename,description,loop) VALUES(?,?,?,?,?)", (item_id,owner,filename,description,loop))
                            actual = db.execute("SELECT id FROM sound_items WHERE owner=? AND filename=?", (owner, filename)).fetchone()
                            if actual:
                                db.execute("INSERT OR IGNORE INTO last_sound VALUES(?,?)", (owner,actual[0]))
                    db.execute("PRAGMA user_version=2")
            if str(self.root) not in _initialized:
                self._sweep()
                _initialized.add(str(self.root))

    @contextmanager
    def _db(self):
        if str(self.root) not in _directory_locks:
            raise RuntimeError("Sound library is closed")
        db = sqlite3.connect(self.root / "library.sqlite3")
        try:
            with db:
                yield db
        finally:
            db.close()

    def close(self):
        """Explicit shutdown for an idle directory; normal app exit releases OS locks."""
        with _lock:
            if any(root == str(self.root) for root, _ in _leases):
                raise RuntimeError("Sound library still has active playback leases")
            handle = _directory_locks.pop(str(self.root), None)
            if handle:
                handle.close()
            _initialized.discard(str(self.root))

    def _remove_unreferenced(self, filename):
        # A cleanup failure must never fail a successful save or interrupt playback.
        if (str(self.root) not in _directory_locks or not _managed_name(filename)
                or _leases.get((str(self.root), filename), 0)):
            return
        try:
            with self._db() as db:
                referenced = db.execute("SELECT 1 FROM sound_items WHERE filename=?", (filename,)).fetchone()
            if not referenced:
                (self.audio / filename).unlink(missing_ok=True)
        except (OSError, sqlite3.Error, RuntimeError) as exc:
            _log.warning("Deferred sound cleanup: %s", type(exc).__name__)

    def _sweep(self):
        for path in self.audio.iterdir():
            if path.is_file() and _managed_name(path.name):
                self._remove_unreferenced(path.name)

    def save(self, owner, description, data, loop=False, remember=True):
        with _lock:
            filename, item_id = safe_name(description), uuid.uuid4().hex
            path = self.audio / filename
            partial = path.with_suffix(".part")
            try:
                with partial.open("xb") as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                partial.replace(path)
                with self._db() as db:
                    db.execute("INSERT INTO sound_items(id,owner,filename,description,loop) VALUES(?,?,?,?,?)", (item_id,owner,filename,description,int(loop)))
                    if remember:
                        db.execute("INSERT OR REPLACE INTO last_sound VALUES(?,?)", (owner,item_id))
                return SoundLease(self,item_id,owner,filename,description,loop)
            except BaseException:
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
                self._remove_unreferenced(filename)
                raise

    def remember(self, lease):
        with _lock, self._db() as db:
            if db.execute("SELECT 1 FROM sound_items WHERE owner=? AND id=?", (lease.owner,lease.item_id)).fetchone():
                db.execute("INSERT OR REPLACE INTO last_sound VALUES(?,?)", (lease.owner,lease.item_id))

    def get(self, owner, item_id):
        with _lock:
            with self._db() as db:
                row = db.execute("SELECT id,filename,description,loop FROM sound_items WHERE owner=? AND id=?", (owner,item_id)).fetchone()
            if not row or not _managed_name(row[1]):
                return None
            path = self.audio / row[1]
            if path.is_symlink() or not path.is_file():
                return None
            return SoundLease(self,row[0],owner,row[1],row[2],bool(row[3]))

    def last(self, owner):
        with _lock, self._db() as db:
            row = db.execute("SELECT sound_id FROM last_sound WHERE owner=?", (owner,)).fetchone()
            return self.get(owner,row[0]) if row else None

    def list(self, owner, offset=0):
        with _lock, self._db() as db:
            rows = db.execute("SELECT id,description,loop,created_at FROM sound_items WHERE owner=? ORDER BY rowid DESC LIMIT 20 OFFSET ?", (owner,offset)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM sound_items WHERE owner=?", (owner,)).fetchone()[0]
            return dict(sounds=[dict(sound_id=r[0],name=r[1],continuous=bool(r[2]),created_at=r[3]) for r in rows], total=total, next_offset=offset+20 if offset+20<total else None)
