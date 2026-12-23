# Browser demo (no server)

The live demo at <https://elkhoms-university.pages.dev> is the **unchanged Django app** running in the visitor's
browser: the same URLs, views, templates, models, service layer and PDF/Excel exports answer every request.

How a page load works:

1. `kit/index.html` starts a Web Worker (`kit/__host/worker.js`) that loads [Pyodide](https://pyodide.org)
   (CPython compiled to WebAssembly), installs the pinned wheels in `requirements-wheels.txt` from PyPI with
   micropip, and unpacks the app plus a demo database built by `seed_demo`.
2. A Service Worker (`kit/sw.js`) catches every request the app page makes (links, form posts, redirects, file
   downloads) and hands it to the host page, which keeps the session cookie and passes the request to the worker.
3. `bridge.py` turns the request into a WSGI call to `config.wsgi.application`. Collected static files are served
   as plain files under `/static/`.

Demo-only pieces:

- `wasm_compat.py` supplies `hashlib.pbkdf2_hmac` (missing from Pyodide's build) from the `cryptography` package, so
  Django's password hashes verify exactly as on a server. It does nothing on CPython.
- `DJANGO_ALLOW_ASYNC_UNSAFE`: Pyodide runs everything in one thread inside an event loop, so Django's guard against
  database calls from async code is switched off there (and only there).
- `demo_login.py` adds `/demo-login/<admin|instructor|student>/` so visitors can switch roles without typing a
  password. The real deployment never imports it. The normal sign-in form also works (`demo12345`).
- Each page load starts from a fresh copy of the synthetic database with a random secret key, so nothing is shared
  between visitors and everything resets on reload.

Build and test:

```bash
./browser-demo/build.sh                 # writes browser-demo/dist (static files)
python browser-demo/test_bridge.py      # bridge, CSRF sign-in and demo sign-in on CPython
```

`dist/` is deployed as static files (Cloudflare Pages direct upload).
