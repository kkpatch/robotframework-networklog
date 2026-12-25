"""Mock site for the example. All data is made up."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOGIN = """<meta charset=utf-8><input id=username><input id=password type=password><button id=login>Login</button>
<script>login.onclick=async()=>{await fetch('/api/v1/auth/login',{method:'POST',
body:JSON.stringify({username:username.value,password:password.value})});document.body.innerHTML='<h1 id=home>Home</h1>'}</script>"""
TRANSFER = """<meta charset=utf-8><link rel=stylesheet href=/app.css><script src=/app.js></script><input id=account><input id=amount><button id=confirm>Confirm</button><p id=result></p>
<script>fetch('/api/v1/accounts');fetch('/api/v1/banks');
confirm.onclick=async()=>{const r=await fetch('/api/v1/transfers/confirm',{method:'POST',
body:JSON.stringify({toAccountNo:account.value,amount:+amount.value})});
result.innerHTML=r.ok?'<b id=transfer-success>Transfer complete</b>':'Something went wrong. Please try again.'}</script>""".replace(
    "confirm.onclick", "document.getElementById('confirm').onclick")


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, cookie=False):
        is_page = isinstance(body, str)
        kind = {"/app.css": "text/css", "/app.js": "text/javascript"}.get(self.path, "text/html")
        data = (body if is_page else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind if is_page else "application/json")
        self.send_header("Content-Length", str(len(data)))
        if cookie:
            self.send_header("Set-Cookie", "session=demo; Path=/")
        self.end_headers()
        try:
            self.wfile.write(data)
        except ConnectionError:
            pass   # the browser closed the page before the response

    def do_GET(self):
        logged_in = "session=demo" in self.headers.get("Cookie", "")
        if self.path == "/transfer":
            self.reply(200, TRANSFER if logged_in else LOGIN)
        elif self.path in ("/app.css", "/app.js"):
            self.reply(200, "/* demo */")
        elif self.path == "/api/v1/accounts":
            time.sleep(0.18)
            self.reply(200, {"accounts": [{"accountNo": "1112224417", "balance": 25000}]})
        elif self.path == "/api/v1/banks":
            time.sleep(0.09)
            self.reply(200, {"total": 18})
        else:
            self.reply(200, LOGIN)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/v1/auth/login":
            self.reply(200, {"accessToken": "demo-token"}, cookie=True)
        elif body["amount"] == 999:
            time.sleep(1.5)
            self.reply(500, {"code": "DEST_BANK_TIMEOUT", "message": "Destination bank did not respond"})
        else:
            time.sleep(1.2 if body["amount"] == 555 else 0)
            self.reply(200, {"status": "SUCCESS"})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("http://127.0.0.1:8099")
    ThreadingHTTPServer(("127.0.0.1", 8099), Handler).serve_forever()
