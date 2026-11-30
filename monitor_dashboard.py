"""Place beside ai_monitor.py and run with Python 3."""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAGE = """<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>Solana Research Monitor</title><style>
*{box-sizing:border-box}body{margin:0;background:#101619;color:#dce6e6;font:16px system-ui}
main{max-width:1100px;margin:7vh auto;padding:0 5vw}h1{font-size:clamp(28px,5vw,52px);letter-spacing:-.05em}
header{border-bottom:1px solid #405052;padding-bottom:16px}#state{color:#81dfba}
pre{padding:20px;background:#182124;border-left:3px solid #81dfba;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.65}
</style><main><header><h1>Solana research monitor</h1><div id=state>Connecting…</div></header>
<h2>Scanner output</h2><pre id=feed aria-label="Scanner output"></pre></main>
<script>async function update(){try{const r=await fetch('/status',{cache:'no-store'});
if(!r.ok)throw Error();const d=await r.json();document.querySelector('#state').textContent=d.state;
document.querySelector('#feed').textContent=d.lines.join(String.fromCharCode(10))||'Waiting for the first scanner message…';
}catch{document.querySelector('#state').textContent='Disconnected. Check the launcher window.'}
setTimeout(update,2000)}update()</script></html>"""

def main():
    monitor = ROOT / "ai_monitor.py"
    if not monitor.is_file():
        sys.exit("Place this file in the folder containing ai_monitor.py and run it again.")
    venv = ROOT / ".venv" / "Scripts" / "python.exe"
    lines = deque(maxlen=400)
    lock = threading.Lock()

    class Dashboard(BaseHTTPRequestHandler):
        def do_GET(self):
            port = self.server.server_port
            if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
                self.send_error(403)
                return
            if self.path == "/":
                data, mime = PAGE.encode(), "text/html; charset=utf-8"
            elif self.path == "/status":
                code = scanner.poll()
                state = "Scanner running" if code is None else f"Scanner stopped (exit {code})"
                with lock:
                    data = json.dumps(dict(state=state, lines=list(lines))).encode()
                mime = "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Dashboard) as server:
        scanner = subprocess.Popen([str(venv if venv.exists() else sys.executable), "-u", str(monitor)],
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", env={**os.environ, "PYTHONIOENCODING":"utf-8"})
        def collect():
            secrets = [v for k,v in os.environ.items() if len(v)>=5 and
                       any(word in k.upper() for word in ("TOKEN","API_KEY","SECRET","CHAT_ID"))]
            for line in scanner.stdout:
                line = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", line.rstrip())
                for secret in secrets:
                    line = line.replace(secret, "[hidden]")
                line = re.sub(r"bot\d+:[\w-]+", "bot[hidden]", line)
                if line:
                    with lock:
                        lines.append(time.strftime("%H:%M:%S  ") + line)
        try:
            threading.Thread(target=collect, daemon=True).start()
            url = f"http://localhost:{server.server_port}/"
            print(f"Open in Firefox: {url}\nPress Ctrl+C here to stop.", flush=True)
            paths = [Path(os.environ.get(key,"")) / "Mozilla Firefox" / "firefox.exe"
                     for key in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA")]
            firefox = shutil.which("firefox") or next((p for p in paths if p.is_file()), None)
            if firefox:
                try:
                    subprocess.Popen([str(firefox), "-new-tab", url])
                except OSError:
                    print("Open the address above manually in Firefox.")
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if scanner.poll() is None:
                scanner.terminate()
            scanner.wait()

if __name__ == "__main__":
    main()


