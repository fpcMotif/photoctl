import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from fakes import HANG_UP, FakeCapabilityHost, ok_run  # noqa: E402

ORIGINAL = os.environ.get("PHOTOCTL_ORIGINAL", str(Path.home() / "bin/photoctl"))
BLOOD = str(ROOT / "blood/build/photoctl")

COMMANDS = [
    "recent", "recent --json", "--json recent", "recent --json --json --no-color", "recent --days 7 --type video",
    "recent --limit=5 --offset=3", "recent --limit 500", "recent --limit 501", "recent --limit 0", "recent --limit x",
    "recent --limit", "recent --lim 5", "recent --limit 005", "recent --subtype screenshot --cursor start --json",
    "recent --subtype nope", "recent --sort Date", "recent --favorite --no-favorite", "recent --in-cloud --local",
    "recent extra", "recent --since 2026-01-01 --until 2026-02-01", "recent --days 0", "recent --days -3",
    "favorites --json", "favorites --favorite", "search", "search IMG_1234", "search IMG_1234 --json",
    "search --limit 5 IMG", "search --json IMG --limit 5", "search a b", "search -- --json", "search --near 41.9,12.5",
    "search --near -33.8,151.2", "search --near 91,0", "search --near 1", "search --near 41.9,12.5 --radius-km 5",
    "search --radius-km abc", "search --radius-km 1,2", "search --radius-km 1.2.3", "search --near 1.2.3,4",
    "search --album A --album-id 3", "search --album A --keyword b --label dog",
    "search --icloud --icloud x", "albums", "albums --kind user", "albums --kind=nope", "albums --limit 10000",
    "albums --limit 10001", "albums --type shared --offset 2", "folders", "folders Travel", "folders a b",
    "folders --id 3", "folders --id 3 --name x", "show 1", "show", "show 1 2", "show -1", "info 42 --json",
    "info 42 --icloud", "resources 42", "lookup 1 2 3", "lookup", "lookup 1 --json 2", "lookup --json 1 2",
    "duplicates --verify --limit 200", "duplicates --limit 201", "duplicates --type photo --days 3 --json",
    "selection", "selection --json", "stats", "stats --json", "stats extra", "version", "--version", "-V",
    "--version --json", "version --json", "delete 4", "nonsense", "recent --help", "help stats", "completion bash",
    "permissions status --json", "permissions",
]


def framed(body):
    return len(body).to_bytes(4, "big") + body


ANSWERS = {
    "ok": lambda _r: ok_run("[]\n"),
    "unicode": lambda _r: ok_run("café 📷\n", stderr="note – partial\n"),
    "relayed": lambda _r: {**ok_run("x\n", stderr="already shown\n"), "stderrRelayed": True},
    "exit 1": lambda _r: ok_run("", exit_code=1, stderr='{"code" : "not_found"}\n'),
    "exit 2": lambda _r: ok_run("", exit_code=2, stderr='{"code" : "invalid_argument"}\n'),
    "large": lambda _r: ok_run("0123456789abcdef" * 300_000),
    "empty": lambda _r: ok_run(""),
    "slashes": lambda _r: framed(json.dumps(ok_run("???" * 9000 + "\n")).replace("/", "\\/").encode()),
    "refused": lambda _r: {"status": "error", "code": "invalid_argument", "message": "bad"},
    "failed": lambda _r: {"status": "error", "code": "library_unavailable", "message": "no"},
    "protocol": lambda _r: {**ok_run("x"), "protocolVersion": 9},
    "no preview": lambda _r: ok_run("x\n", preview_error={"code": "preview_unavailable", "message": "in iCloud"}),
    "hang up": lambda _r: HANG_UP,
    "not json": lambda _r: bytes([0, 0, 0, 3]) + b"abc",
    "zero frame": lambda _r: bytes(4),
    "short frame": lambda _r: bytes([0, 0, 0, 9]) + b"abc",
    "bad base64": lambda _r: {**ok_run("x"), "stdoutBase64": "a"},
}


def answer(request, reply):
    if request.get("operation") == "permissionStatus":
        return {"status": "ok", "protocolVersion": 2, "permissions": {"photos": "authorized"}}
    return reply(request)


LIVE = [
    "stats --json", "stats", "albums --json", "albums", "albums --kind user --json", "folders --json", "recent --json",
    "recent --limit 20", "favorites --json", "search --limit 5 --json", "duplicates --json", "selection --json",
    "show 999999 --json", "recent --limit 0", "version --json",
]


def live(program, line, original):
    env = {**os.environ, "PHOTOCTL_ORIGINAL": original}
    done = subprocess.run([program, *line.split()], capture_output=True, env=env, timeout=180)
    return done.returncode, done.stdout, done.stderr


def run(program, line, reply, original=ORIGINAL, **host):
    with FakeCapabilityHost(lambda request: answer(request, reply), **host) as fake:
        env = {**os.environ, "PHOTOCTL_CAPABILITY_HOST_SOCKET": str(fake.path), "PHOTOCTL_ORIGINAL": original}
        done = subprocess.run([program, *line.split()], capture_output=True, env=env, timeout=30)
        asked = [request.get("argv") for request in fake.requests]
        path = str(fake.path).encode()
        return done.returncode, done.stdout.replace(path, b"@"), done.stderr.replace(path, b"@"), asked


def main():
    cases = [(line, "ok", {}) for line in COMMANDS]
    cases += [(line, name, {}) for name in ANSWERS for line in ("recent", "recent --json", "info 42")]
    cases += [("recent --json", "ok", {"socket_mode": 0o666}), ("recent --json", "ok", {"parent_mode": 0o755})]
    failed = []
    for line, name, host in cases:
        want = run(ORIGINAL, line, ANSWERS[name], **host)
        got = run(BLOOD, line, ANSWERS[name], **host)
        if want[:3] != got[:3] or want[3][-1:] != got[3][-1:]:
            failed.append({"line": line, "answer": name, "host": str(host), "want": repr(want)[:400], "got": repr(got)[:400]})
    for name in ("ok", "empty", "slashes"):
        want = run(ORIGINAL, "recent --json", ANSWERS[name])
        got = run(BLOOD, "recent --json", ANSWERS[name], original="/usr/bin/false")
        if want[:3] != got[:3]:
            failed.append({"line": "recent --json", "answer": name, "handed over": True})
    report = {"cases": len(cases), "same": len(cases) - len(failed), "failed": failed}
    if "--live" in sys.argv:
        want = {line: live(ORIGINAL, line, ORIGINAL) for line in LIVE}
        differ = [line for line in LIVE if want[line] != live(BLOOD, line, ORIGINAL)]
        alone = [line for line in LIVE if want[line] == live(BLOOD, line, "/usr/bin/false")]
        report["live"] = {"cases": len(LIVE), "same": len(LIVE) - len(differ), "differ": differ, "handed over": [line for line in LIVE if line not in alone]}
        failed += differ
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


raise SystemExit(main())
