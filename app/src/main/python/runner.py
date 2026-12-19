"""تشغيل سكربتات المستخدم في خيط منفصل مع بثّ المخرجات حيًّا.

تستدعيها واجهة التطبيق (Java) عبر Chaquopy:

    runner.start("/path/to/script.py", "/path/to/cwd", "--serve --port 8088")
    runner.poll(session_id)   -> {"text": "...", "done": false, "code": null}
    runner.stop(session_id)
"""

import io
import json
import os
import shlex
import sys
import threading
import time
import traceback
import webbrowser

_lock = threading.Lock()
_sessions = {}
_counter = [0]


class _Stop(BaseException):
    """استثناء يُرفع داخل خيط السكربت لإيقافه."""


class _Session:
    __slots__ = ("id", "chunks", "done", "code", "thread", "started")

    def __init__(self, sid):
        self.id = sid
        self.chunks = []
        self.done = False
        self.code = None
        self.thread = None
        self.started = time.time()


class _Stream(io.TextIOBase):
    """بديل sys.stdout/sys.stderr يجمع النص ليقرأه التطبيق."""

    def __init__(self, session):
        self._session = session

    def write(self, text):
        if text:
            with _lock:
                self._session.chunks.append(text)
        return len(text)

    def flush(self):
        return None

    def isatty(self):
        return False

    def writable(self):
        return True


def _open_url(url, *args, **kwargs):
    """بديل webbrowser.open: لا يوجد متصفح داخل بايثون على أندرويد."""
    try:
        sys.stdout.write("\n[رابط] %s\n" % url)
        sys.stdout.flush()
    except Exception:
        pass
    return True


webbrowser.open = _open_url
webbrowser.open_new = _open_url
webbrowser.open_new_tab = _open_url


def start(path, cwd="", args_line=""):
    """يبدأ تشغيل الملف ويعيد {"ok": true, "id": "..."}."""
    if not os.path.isfile(path):
        return json.dumps({"ok": False, "error": "الملف غير موجود: %s" % path},
                          ensure_ascii=False)
    try:
        args = shlex.split(args_line or "")
    except ValueError as exc:
        return json.dumps({"ok": False, "error": "خطأ في الوسائط: %s" % exc},
                          ensure_ascii=False)

    with _lock:
        _counter[0] += 1
        sid = str(_counter[0])
        session = _Session(sid)
        _sessions[sid] = session

    thread = threading.Thread(target=_run, args=(session, path, cwd, args),
                              name="script-%s" % sid, daemon=True)
    session.thread = thread
    thread.start()
    return json.dumps({"ok": True, "id": sid})


def _run(session, path, cwd, args):
    saved_out, saved_err, saved_argv = sys.stdout, sys.stderr, sys.argv
    script_dir = os.path.dirname(os.path.abspath(path))
    added_path = False
    code = 0
    stream = _Stream(session)
    try:
        if cwd:
            os.makedirs(cwd, exist_ok=True)
            os.chdir(cwd)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
            added_path = True
        sys.argv = [path] + args
        sys.stdout = stream
        sys.stderr = stream
        import runpy
        runpy.run_path(path, run_name="__main__")
    except SystemExit as exc:
        value = exc.code
        if value is None or value == 0:
            code = 0
        elif isinstance(value, int):
            code = value
        else:
            stream.write(str(value) + "\n")
            code = 1
    except _Stop:
        stream.write("\n[أُوقف بواسطة المستخدم]\n")
        code = 130
    except BaseException:
        stream.write(traceback.format_exc())
        code = 1
    finally:
        sys.stdout, sys.stderr, sys.argv = saved_out, saved_err, saved_argv
        if added_path:
            try:
                sys.path.remove(script_dir)
            except ValueError:
                pass
        with _lock:
            session.done = True
            session.code = code


def poll(sid):
    """يعيد النص الجديد من المخرجات وهل انتهى التشغيل."""
    with _lock:
        session = _sessions.get(sid)
        if session is None:
            return json.dumps({"text": "", "done": True, "code": None})
        text = "".join(session.chunks)
        session.chunks = []
        return json.dumps({"text": text, "done": session.done, "code": session.code},
                          ensure_ascii=False)


def stop(sid):
    """يحاول إيقاف الخيط برفع استثناء داخله."""
    session = _sessions.get(sid)
    if session is None or session.done:
        return json.dumps({"ok": False, "error": "لا يوجد تشغيل جارٍ"})
    ident = session.thread.ident if session.thread else None
    if ident is None:
        return json.dumps({"ok": False, "error": "لم يبدأ الخيط بعد"})
    try:
        import ctypes
        raise_exc = ctypes.pythonapi.PyThreadState_SetAsyncExc
        raise_exc.argtypes = [ctypes.c_ulong, ctypes.py_object]
        raise_exc.restype = ctypes.c_int
        count = raise_exc(ctypes.c_ulong(ident), ctypes.py_object(_Stop))
        if count > 1:
            raise_exc(ctypes.c_ulong(ident), None)
        return json.dumps({"ok": count == 1, "count": count})
    except Exception as exc:
        return json.dumps({"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)},
                          ensure_ascii=False)


def clear(sid):
    with _lock:
        _sessions.pop(sid, None)
    return json.dumps({"ok": True})
