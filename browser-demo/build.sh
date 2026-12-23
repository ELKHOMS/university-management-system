#!/usr/bin/env bash
# Build the static "runs in your browser" demo of the University Management System into
# browser-demo/dist. The unchanged Django app runs in Pyodide inside a Web Worker; a
# Service Worker routes the page's requests to it. Static files are served as plain files.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
repo="$(dirname "$here")"
out="$here/dist"
work="$(mktemp -d)"
rm -rf "$out" && mkdir -p "$out/__host"
cp -r "$here/kit/." "$out/"
cp "$here/bridge.py" "$here/wasm_compat.py" "$here/demo_login.py" "$out/__host/"

# The synthetic demo database and the collected static files, built with CPython.
(cd "$repo" && DATABASE_URL="sqlite:///$work/db.sqlite3" DJANGO_DEBUG=1 python3 manage.py migrate -v 0 \
  && DATABASE_URL="sqlite:///$work/db.sqlite3" DJANGO_DEBUG=1 python3 manage.py seed_demo >/dev/null \
  && DJANGO_DEBUG=1 python3 manage.py collectstatic --noinput -v 0)
cp "$work/db.sqlite3" "$out/__host/db.sqlite3"
cp -r "$repo/staticfiles" "$out/static"
find "$out/static" -name '*.gz' -o -name '*.br' | xargs -r rm -f
(cd "$repo" && zip -qr "$out/__host/app.zip" manage.py config accounts academics templates -x '*__pycache__*')
rm -rf "$work"
python3 - "$out" <<'PY'
import json, os, sys
out = sys.argv[1]
here = os.path.dirname(os.path.abspath(out))
pins = [l.strip() for l in open(os.path.join(here, "requirements-wheels.txt")) if l.strip() and not l.startswith("#")]
cfg = {
    "title": "University Management System",
    "about": "A Django app for a university: students, courses, registration, attendance, marks, GPA and reports.",
    "banner": "Live demo: the real Django app in your browser, synthetic data. Sign in as:",
    "links": [["Admin", "/demo-login/admin/"], ["Instructor", "/demo-login/instructor/"],
              ["Student", "/demo-login/student/"]],
    "repo": "https://github.com/ELKHOMS/university-management-system",
    "pyodide": "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/",
    "packages": ["cryptography", "pillow", "tzdata"],
    "wheels": [],
    "pip": pins,  # loaded from PyPI by micropip at page load (Django alone is 8 MB)
    "archives": [{"url": "/__host/app.zip", "to": "/home/pyodide/uni"}],
    "files": [{"url": "/__host/bridge.py", "to": "/home/pyodide/kit/bridge.py"},
              {"url": "/__host/wasm_compat.py", "to": "/home/pyodide/kit/wasm_compat.py"},
              {"url": "/__host/demo_login.py", "to": "/home/pyodide/kit/demo_login.py"},
              {"url": "/__host/db.sqlite3", "to": "/home/pyodide/uni/db.sqlite3"}],
    "env": {"DJANGO_SETTINGS_MODULE": "config.settings", "DJANGO_DEBUG": "0", "DJANGO_SSL_REDIRECT": "0",
            "DJANGO_ALLOWED_HOSTS": "*",
            # One thread, inside Pyodide's event loop: Django's "called from async" guard does not apply.
            "DJANGO_ALLOW_ASYNC_UNSAFE": "true", "DATABASE_URL": "sqlite:////home/pyodide/uni/db.sqlite3"},
    "cwd": "/home/pyodide/uni",
    "sys_path": ["/home/pyodide/kit", "/home/pyodide/uni"],
    # A fresh signing key per page load; then Django starts and the demo sign-in route is added.
    "prelude": "import secrets; os.environ['DJANGO_SECRET_KEY'] = secrets.token_urlsafe(48)\nimport wasm_compat\nimport django; django.setup()\nimport demo_login",
    "kind": "wsgi",
    "app": "config.wsgi:application",
    "static": ["/static/"],
    "start": "/demo-login/admin/",
}
json.dump(cfg, open(os.path.join(out, "__host", "demo.json"), "w"), indent=1)
PY
du -sh "$out"
