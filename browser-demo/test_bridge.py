"""The browser demo's request bridge, run on CPython against the real Django app.

Pyodide itself is exercised by build.sh + a browser; this checks the plain-Python part:
WSGI dispatch, cookies, CSRF-protected posts and the demo sign-in route.

    python browser-demo/test_bridge.py
"""
import asyncio
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.update(DATABASE_URL=f"sqlite:///{tempfile.mkdtemp()}/demo.db", DJANGO_SETTINGS_MODULE="config.settings",
                  DJANGO_DEBUG="0", DJANGO_SSL_REDIRECT="0", DJANGO_ALLOWED_HOSTS="*",
                  DJANGO_SECRET_KEY="test-key-for-the-browser-demo-bridge-only",
                  DJANGO_ALLOW_ASYNC_UNSAFE="true")  # as in the browser: one thread inside an event loop
sys.path[:0] = [str(HERE), str(HERE.parent)]

import django  # noqa: E402

django.setup()
from django.core.management import call_command  # noqa: E402

call_command("migrate", verbosity=0)
call_command("seed_demo", stdout=open(os.devnull, "w"))

import bridge  # noqa: E402
import demo_login  # noqa: E402,F401

bridge.load("wsgi", "config.wsgi:application")


class Browser:
    def __init__(self):
        self.jar = {}

    def go(self, method, path, form=None):
        body = "&".join(f"{k}={v}" for k, v in (form or {}).items()).encode()
        headers = [("host", "demo.example"), ("referer", "https://demo.example/login/")]
        if form is not None:
            headers.append(("content-type", "application/x-www-form-urlencoded"))
        if self.jar:
            headers.append(("cookie", "; ".join(f"{k}={v}" for k, v in self.jar.items())))
        res = asyncio.run(bridge.handle(method, path, "", headers, body))
        for k, v in res["headers"]:
            if k.lower() == "set-cookie":
                name, value = v.split(";")[0].split("=", 1)
                self.jar[name] = value
        return res


class BridgeTests(unittest.TestCase):
    def test_demo_login_opens_each_role_dashboard(self):
        for role, home in [("admin", "/manage/"), ("instructor", "/instructor/"), ("student", "/student/")]:
            b = Browser()
            self.assertEqual(dict(b.go("GET", f"/demo-login/{role}/")["headers"])["Location"], "/")
            self.assertEqual(dict(b.go("GET", "/")["headers"])["Location"], home)
            self.assertEqual(b.go("GET", home)["status"], 200)

    def test_password_sign_in_with_csrf(self):
        b = Browser()
        token = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', b.go("GET", "/login/")["body"]).group(1)
        res = b.go("POST", "/login/", {"username": "s2023001", "password": "demo12345",
                                       "csrfmiddlewaretoken": token.decode()})
        self.assertEqual(res["status"], 302)
        self.assertEqual(b.go("GET", "/student/")["status"], 200)

    def test_pages_need_a_session(self):
        self.assertEqual(Browser().go("GET", "/manage/")["status"], 302)


if __name__ == "__main__":
    unittest.main()
