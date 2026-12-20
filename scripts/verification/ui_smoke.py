"""Browser-level UI smoke test (optional): drives headless Edge/Chrome through the Chrome DevTools Protocol.

It logs in, opens every page, performs a few interactions and reports JavaScript exceptions, console
errors, CSP violations, failed network requests, error states and how many charts/tables rendered.
Standard library only (minimal WebSocket client below) - no extra packages are installed.

Usage (server must already be running, e.g. via run.bat):
    .venv\\Scripts\\python.exe scripts\\verification\\ui_smoke.py --base http://127.0.0.1:5000 --user demo_admin
(the password is read from instance/DEMO_CREDENTIALS.txt unless --password is given)
Exit code 0 = no problems found.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"]
PAGES = ["/", "/market", "/quant", "/backtesting", "/portfolio", "/optimization", "/risk", "/predictive", "/fraud", "/aml", "/cases",
         "/copilot", "/data-sources", "/reports", "/settings"]
INTERACTIONS = {  # extra JavaScript run after the page settles: (description, script, check-expression)
    "/risk": [("credit tab", "document.querySelector('#tab-credit').click()", "document.querySelectorAll('#t-credit table').length > 0"),
              ("stress test", "document.querySelector('#sc-run').click()", "document.querySelectorAll('#sres table').length > 0"),
              ("reports tab", "document.querySelector('#tab-reports').click()", "document.querySelectorAll('#reports table').length > 0")],
    "/aml": [("customers tab", "document.querySelector('#tab-cust').click()", "document.querySelectorAll('#customers table').length > 0"),
             ("customer profile", "document.querySelector('#customers tbody tr').click()", "document.querySelectorAll('#profile table').length > 2"),
             ("screening tab", "document.querySelector('#tab-screen').click()", "document.querySelectorAll('#scr-results table').length > 0"),
             ("rules tab", "document.querySelector('#tab-rules').click()", "document.querySelectorAll('#rules-fields input').length > 5"),
             ("alert detail", "document.querySelector('[data-bs-target=\"#t-alerts\"]').click(); document.querySelector('#alerts tbody tr').click()",
              "!document.querySelector('#detail').classList.contains('hidden')")],
    "/fraud": [("alert detail", "document.querySelector('#alerts tbody tr').click()", "!document.querySelector('#detail').classList.contains('hidden')")],
    "/predictive": [("model card", "document.querySelector('#registry tbody tr').click()", "!document.querySelector('#detail').classList.contains('hidden')")],
    "/backtesting": [("run backtest", "document.querySelector('#bt-run').click()", "!document.querySelector('#bt-result').classList.contains('hidden')")],
    "/cases": [("case detail", "document.querySelector('#cases tbody tr').click()", "document.querySelectorAll('#detail table').length > 0")],
    "/optimization": [("optimise", "document.querySelector('#opt-run').click()", "!document.querySelector('#opt-result').classList.contains('hidden')")],
    "/data-sources": [("source detail", "document.querySelector('#registry tbody tr').click()", "document.querySelector('#src-kv') !== null")],
}
SUMMARY_JS = """JSON.stringify({
  title: document.title,
  errors: [...document.querySelectorAll('.state.error')].map(e => e.textContent.slice(0, 160)),
  spinners: document.querySelectorAll('.state .spinner-border').length,
  tables: document.querySelectorAll('table').length,
  charts: [...document.querySelectorAll('canvas')].filter(c => window.Chart && Chart.getChart(c)).length
})"""


class WebSocket:
    def __init__(self, url: str):
        rest = url.split("://", 1)[1]
        hostport, path = rest.split("/", 1)
        host, port = hostport.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=60)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.sock.recv(1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head[:200])

    def _exact(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            chunk = self.sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("socket closed")
            out += chunk
        return out

    def send(self, text: str) -> None:
        data, mask = text.encode(), os.urandom(4)
        hdr = bytearray([0x81])
        n = len(data)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr += struct.pack(">H", n)
        else:
            hdr.append(0x80 | 127)
            hdr += struct.pack(">Q", n)
        self.sock.sendall(bytes(hdr) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self) -> str:
        msg = b""
        while True:
            b1, b2 = self._exact(2)
            op, ln = b1 & 0x0F, b2 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._exact(8))[0]
            payload = self._exact(ln)
            if op == 8:
                raise ConnectionError("closed by browser")
            if op in (9, 10):
                continue
            msg += payload
            if b1 & 0x80:
                return msg.decode("utf-8", "replace")


class CDP:
    def __init__(self, ws: WebSocket):
        self.ws, self.n, self.events = ws, 0, []

    def call(self, method: str, **params):
        self.n += 1
        my = self.n
        self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == my:
                return m.get("result", {})
            if "method" in m:
                self.events.append(m)

    def drain(self, seconds: float) -> None:
        end = time.time() + seconds
        self.ws.sock.settimeout(0.3)
        while time.time() < end:
            try:
                m = json.loads(self.ws.recv())
                if "method" in m:
                    self.events.append(m)
            except (socket.timeout, TimeoutError):
                continue
        self.ws.sock.settimeout(60)

    def eval(self, expr: str):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        return (r.get("result") or {}).get("value")

    def wait_for(self, expr: str, timeout: float = 20.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.eval(f"(() => {{ try {{ return !!({expr}); }} catch (e) {{ return false; }} }})()"):
                return True
            self.drain(0.5)
        return False


def problems(events: list) -> list[str]:
    out = []
    for e in events:
        m, p = e["method"], e.get("params", {})
        if m == "Runtime.exceptionThrown":
            d = p.get("exceptionDetails", {})
            out.append("JS exception: " + ((d.get("exception") or {}).get("description") or d.get("text", ""))[:300])
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            out.append("console.error: " + " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))[:300])
        elif m == "Log.entryAdded" and p.get("entry", {}).get("level") == "error":
            out.append("browser log: " + p["entry"].get("text", "")[:300] + " " + p["entry"].get("url", ""))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:5000")
    ap.add_argument("--user", default="demo_admin")
    ap.add_argument("--password", default=None,
                    help="omit to read the password for --user from instance/DEMO_CREDENTIALS.txt")
    ap.add_argument("--port", type=int, default=9333)
    ap.add_argument("--settle", type=float, default=4.0)
    ap.add_argument("--screenshots", default=None, help="folder for one PNG per page (optional)")
    ap.add_argument("--json-out", default=None, help="write a machine-readable summary to this file (optional)")
    args = ap.parse_args()
    if args.password is None:
        cred = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "instance", "DEMO_CREDENTIALS.txt")
        try:
            with open(cred, encoding="utf-8") as fh:
                found = re.search(rf"^{re.escape(args.user)}\s+role=\S+\s+password=(\S+)", fh.read(), re.M)
        except OSError:
            found = None
        if not found:
            print(f"No password given and none found for {args.user} in instance/DEMO_CREDENTIALS.txt.")
            return 2
        args.password = found.group(1)
    browser = next((b for b in BROWSERS if os.path.exists(b)), None)
    if not browser:
        print("No Edge/Chrome found - UI smoke test skipped.")
        return 2
    page_results: list[dict] = []
    started = time.time()
    profile = tempfile.mkdtemp(prefix="fine-ui-")
    proc = subprocess.Popen([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                             f"--remote-debugging-port={args.port}", f"--user-data-dir={profile}", "--window-size=1440,1000", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    failures = 0
    try:
        targets = None
        for _ in range(40):
            try:
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{args.port}/json/list", timeout=2))
                break
            except OSError:
                time.sleep(0.5)
        page = next(t for t in targets if t.get("type") == "page")
        cdp = CDP(WebSocket(page["webSocketDebuggerUrl"]))
        for dom in ("Runtime", "Page", "Log", "Network"):
            cdp.call(f"{dom}.enable")
        cdp.call("Page.navigate", url=args.base + "/login")
        cdp.wait_for("document.querySelector('#username')")
        cdp.eval(f"document.querySelector('#username').value={json.dumps(args.user)};"
                 f"document.querySelector('#password').value={json.dumps(args.password)};document.querySelector('form').submit();")
        if not cdp.wait_for("location.pathname === '/'", 20):
            print("LOGIN FAILED")
            return 1
        for path in PAGES:
            cdp.events = []
            cdp.call("Page.navigate", url=args.base + path)
            cdp.wait_for("document.readyState === 'complete'", 30)
            cdp.wait_for("document.querySelectorAll('.state .spinner-border').length === 0", 40)
            cdp.drain(args.settle)
            if args.screenshots:  # the page as a user first sees it, before the scripted interactions
                os.makedirs(args.screenshots, exist_ok=True)
                cdp.eval("window.scrollTo(0, 0)")
                shot = cdp.call("Page.captureScreenshot", format="png")
                name = (path.strip("/") or "executive").replace("-", "_")
                with open(os.path.join(args.screenshots, f"{name}.png"), "wb") as fh:
                    fh.write(base64.b64decode(shot["data"]))
            notes = []
            for desc, script, check in INTERACTIONS.get(path, []):
                target = script.split("document.querySelector(")[-1].split(")")[0]
                cdp.wait_for(f"document.querySelector({target})", 30)  # the element the interaction needs
                cdp.eval(f"(() => {{ {script} }})()")
                ok = cdp.wait_for(check, 45)
                cdp.wait_for("document.querySelectorAll('.state .spinner-border').length === 0", 30)
                notes.append(f"{desc}: {'ok' if ok else 'NOT CONFIRMED'}")
                failures += 0 if ok else 1
            summ = json.loads(cdp.eval(SUMMARY_JS) or "{}")
            fails = problems(cdp.events) + [f"error state: {e}" for e in summ.get("errors", [])]
            failures += len(fails)
            page_results.append({"path": path, "tables": summ.get("tables"), "charts": summ.get("charts"),
                                 "interactions": notes, "problems": fails,
                                 "ok": not fails and all(n.endswith(": ok") for n in notes)})
            print(f"{path:15s} tables={summ.get('tables'):>3} charts={summ.get('charts'):>2} spinners={summ.get('spinners')} "
                  f"{'OK' if not fails else 'PROBLEMS'}  {'; '.join(notes)}")
            for f in fails:
                print("    - " + f)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)
    print(f"UI smoke test finished: {failures} problem(s).")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump({"browser": os.path.basename(browser), "pages": page_results, "problems": failures,
                       "seconds": round(time.time() - started, 1)}, fh, indent=2)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
