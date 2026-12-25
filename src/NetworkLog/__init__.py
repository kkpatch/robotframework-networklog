"""Shows the API calls of a failed test under the failed keyword in log.html

    Library        Browser
    Library        NetworkLog
    Suite Setup    Open Browser With Network Log    ${URL}

- NetworkLog is the keyword that opens the browser and records a HAR file.
- Recorder runs after the tests. It reads the HAR and adds the table to output.xml before log.html is created.
"""
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from robot.api import ExecutionResult, ResultVisitor, logger
from robot.api.deco import keyword, library
from robot.libraries.BuiltIn import BuiltIn
from robot.output import LOGGER
from robot.output.loggerapi import LoggerApi
from robot.utils import escape as escape_robot, timestr_to_secs

__version__ = "0.1.2"

# Names to mask. Case, dashes and underscores are ignored, so access_token matches accessToken.
SECRET_WORDS = ("password", "passwd", "passcode", "token", "secret", "otp", "cvv", "apikey", "accesskey", "privatekey",
                "session", "signature", "credential", "authorization", "cookie", "jwt")   # masked if the name contains one of these
SECRET_NAMES = {"pin", "xpin", "auth", "sid", "sig", "pwd", "citizenid", "idcard", "nationalid", "mobileno", "phoneno"}   # masked if the name is exactly one of these
SECRET_HEADERS = ("auth", "key")   # also masked in header names
SECRET_QUERIES = {"code", "key"}   # also masked in URLs, like the OAuth code. In a body, "code" is usually an error code and must stay visible.
# Values that look like secrets, masked whatever their name is
JWT = re.compile(r"eyJ[\w-]{5,}\.[\w-]+(?:\.[\w-]*)*")
BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{16,}")
URL_LOGIN = re.compile(r"://[^/\s@]+@")
URL_VALUE = re.compile(r"([?&#;])([^=&?#;\s]{1,80})=([^&#;\s\"'<>]+)")
CURL_SKIPS = {"host", "connection", "content-length", "accept-encoding"}   # added by curl itself, or would change the result
# 10-19 digits, like account numbers. The last 4 stay visible. Group 1 is a date before a time, 2026-12-25 01:00, which is kept.
LONG_NUMBER = re.compile(r"(?<!\d)((?:19|20)\d\d-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]) (?:[01]\d|2[0-3])(?=:[0-5]\d))"
                         r"|\d(?:[ -]?\d){9,18}")

# Page files are hidden at first and move to the main table only when they fail
PAGE_FILES = re.compile(r"^(image|font|audio|video)/|^text/(css|html|javascript)|javascript|font|wasm")

# Arguments of New Browser. Any other extra argument goes to New Context, including proxy, which both accept.
BROWSER_OPTIONS = {"args", "chromiumSandbox", "devtools", "downloadsPath", "env", "executablePath", "firefoxUserPrefs", "handleSIGHUP",
                   "handleSIGINT", "handleSIGTERM", "ignoreDefaultArgs", "reuse_existing", "slowMo", "timeout"}


@library(scope="GLOBAL", version=__version__)
class NetworkLog:
    """Shows the API calls of a failed test under the failed keyword in log.html. Use it with Browser library."""

    def __init__(self):
        self.recorder = None

    @keyword
    def open_browser_with_network_log(self, url=None, browser="chromium", headless: bool = False, pause_on_failure: bool = False,
                                      bypassCSP: bool = True, *, api_pattern=None, real_curl: bool = False, slow_after="30s",
                                      channel=None, wait_until=None, **options):
        """Use this instead of Open Browser in Suite Setup. The rest of the tests stay the same.

        Test files must still import Browser themselves.

        Takes the same arguments as Open Browser, in the same order. Only the default of pause_on_failure differs:
        it is False here, so that a failed test does not stop the run and wait for Enter.

        All arguments of New Browser, New Context and New Page work too, such as channel, args, viewport or locale.
        The exception is recordHar, which this library sets itself. proxy goes to New Context.

        To maximize the window: args=['--start-maximized']    viewport=None

        - api_pattern: record only URLs containing this text. Separate several with commas: /api/,/gateway/. Default: record everything.
        - real_curl: True puts real tokens in the curl button. Do not share a log made this way.
        - slow_after: calls slower than this are orange. Accepts 10 or 1 min.
        """
        if url is None:
            # Robot Framework reads https://site/?a=b as an argument named "https://site/?a"
            name = next((k for k in options if not k.isidentifier()), None)
            if name is not None:
                url = f"{name}={options.pop(name)}"
        if "recordHar" in options:
            raise ValueError("recordHar cannot be used here, because NetworkLog records its own HAR file")
        browser_options = {k: options.pop(k) for k in list(options) if k in BROWSER_OPTIONS}
        if channel is not None:
            browser_options["channel"] = channel
        slow_after = timestr_to_secs(slow_after)
        if self.recorder is None or self.recorder.closed:
            self.recorder = Recorder()
            LOGGER.register_logger(self.recorder)
        har = self.recorder.new_file(api_pattern, real_curl, slow_after)
        browser_id = run("New Browser", browser=browser, headless=headless, **browser_options)
        run("New Context", recordHar=har, bypassCSP=bypassCSP, **options)
        page = [] if url is None else [escape_robot(str(url))]
        run("New Page", *page, **({} if wait_until is None else {"wait_until": wait_until}))
        if pause_on_failure:
            BuiltIn().get_library_instance("Browser").pause_on_failure.add(browser_id)


def run(name, *args, **options):
    # Passed as text so Browser library converts the types, as it does in a .robot file
    return BuiltIn().run_keyword(name, *args, *(f"{k}={escape_robot(str(v))}" for k, v in options.items()))


class Recorder(LoggerApi):
    """Robot Framework calls output_file after output.xml is written and before log.html is created.

    Registered through LOGGER because a listener that belongs to a library is not called at that point.
    """

    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="network-log-"))
        self.closed = False
        # The raw HAR holds real tokens, so delete it even if Robot Framework ends abnormally
        atexit.register(self.close)

    def new_file(self, api_pattern, real_curl, slow_after):
        handle, name = tempfile.mkstemp(suffix=".har", dir=self.folder)
        os.close(handle)
        Path(name).with_suffix(".json").write_text(json.dumps({"real_curl": real_curl, "slow_after": slow_after}))
        har = {"path": Path(name).as_posix()}
        if api_pattern:
            words = [re.escape(w.strip()).replace("/", r"\/") for w in api_pattern.split(",") if w.strip()]
            har["urlFilter"] = f"/{'|'.join(words)}/"
        return har

    def output_file(self, path):
        try:
            if path and not self.closed:
                add_tables(Path(path), self.folder)
        except Exception as err:   # the test results and the normal log must survive
            tell(f"Could not add the network table to the log: {type(err).__name__}: {err}")
        finally:
            self.close()

    def close(self):
        self.closed = True
        shutil.rmtree(self.folder, ignore_errors=True)


def tell(text):
    stream = sys.__stderr__
    if stream:
        # Some terminals cannot print every character, so replace those instead of failing
        encoding = stream.encoding or "ascii"
        print(f"[ NetworkLog ] {text}".encode(encoding, "replace").decode(encoding), file=stream)


def add_tables(output, folder):
    calls = []
    for har in folder.glob("*.har"):
        options = json.loads(har.with_suffix(".json").read_text())
        if not har.stat().st_size:
            tell("A browser was still open when the suite ended, so its network calls are missing.")
            continue
        entries = json.loads(har.read_text(encoding="utf-8"))["log"]["entries"]
        calls += [read_entry(e, **options) for e in entries]
    if not calls:
        return
    calls.sort(key=lambda c: c["began"])
    result = ExecutionResult(output)
    adder = TableAdder(calls)
    result.visit(adder)
    if adder.count:
        # Write a new file first, then swap, so a failure halfway cannot damage the original output
        fresh = output.with_name("network-log-" + output.name)
        try:
            result.save(fresh)
            os.replace(fresh, output)
        finally:
            fresh.unlink(missing_ok=True)


class TableAdder(ResultVisitor):

    def __init__(self, calls):
        self.calls = calls
        self.count = 0

    def start_suite(self, suite):
        if suite.has_setup and suite.setup.failed:
            self.add(suite.setup, [suite.setup])

    def visit_test(self, test):
        if test.failed:
            self.add(test, [test.setup, *test.body, test.teardown])

    def add(self, period, items):
        """Puts every call made during the test, including those after the failure, under the failed keyword"""
        target = None
        for item in items:
            # A teardown failure counts only if nothing failed before it
            if target is None or item is not items[-1]:
                target = deepest_failed(item) or target
        calls = [c for c in self.calls if period.start_time <= c["began"] <= period.end_time]
        if target is None or not calls:
            return
        for call in calls:
            call["start"] = (call["began"] - period.start_time) / timedelta(milliseconds=1)
        target.body.create_message(render(calls, take_picture(target)), "INFO", html=True, timestamp=target.end_time)
        self.count += 1


def take_picture(target):
    """Moves the screenshot Browser library took on failure into the same box as the table"""
    for message in reversed(list(target.body.filter(messages=True))):
        found = PICTURE.fullmatch(message.message) if message.html else None
        if found:
            target.body.remove(message)
            return found[1]
    return ""


def deepest_failed(item):
    """Finds the innermost keyword that failed last"""
    if not getattr(item, "failed", False):
        return None
    result = item
    for child in item.body:
        result = deepest_failed(child) or result
    return result


def read_entry(entry, real_curl, slow_after):
    request, response = entry["request"], entry["response"]
    # HAR times are UTC, output.xml times are local
    began = datetime.fromisoformat(entry["startedDateTime"].replace("Z", "+00:00"))
    url = urlsplit(request["url"])
    query = "?" + mask_form(url.query) if url.query else ""
    content = response.get("content", {})
    status = response["status"]
    bad = status < 200 or status >= 400   # -1 means no response before the browser closed
    page_file = bool(PAGE_FILES.search(content.get("mimeType", "").lower()))
    return {
        "method": request["method"],
        "path": mask_text(url.path) + query,
        "status": status,
        "bad": bad,
        "extra": (page_file and not bad and entry.get("time", 0) <= slow_after * 1000) or url.path.endswith("/favicon.ico"),
        "began": began.astimezone().replace(tzinfo=None),
        "ms": max(entry.get("time", 0), 0),
        "slow": entry.get("time", 0) > slow_after * 1000,
        "slow_after": slow_after,
        "request": mask_body((request.get("postData") or {}).get("text")),
        "response": "" if page_file and not bad else response_body(request, response),
        "request_headers": mask_headers(request.get("headers", [])),
        "response_headers": mask_headers(response.get("headers", [])),
        "curl": to_curl(request, real_curl),
        "real_curl": real_curl,
    }


def response_body(request, response):
    content, status = response.get("content", {}), response["status"]
    if status <= 0:
        return "No reply"
    # The HAR has size -1 when the browser dropped the body before it was saved
    dropped = not content.get("text") and content.get("size") == -1 and response.get("bodySize", 0) != 0
    if dropped and request["method"] != "HEAD" and status != 204 and not 300 <= status < 400:
        return "Not recorded. The page probably changed before the body was saved."
    return mask_body(content.get("text"), content.get("encoding"))


def is_secret(name):
    name = re.sub(r"[^a-z0-9]", "", str(name).lower())
    return name in SECRET_NAMES or any(word in name for word in SECRET_WORDS)


def is_secret_query(name):
    return is_secret(name) or name.lower() in SECRET_QUERIES


def mask_number(text):
    return LONG_NUMBER.sub(lambda m: m[1] or "***" + re.sub(r"\D", "", m[0])[-4:], text)


def mask_text(text):
    """Masks secrets inside longer text, such as a URL in Referer or a token in an error message"""
    text = JWT.sub("***", text)
    text = BEARER.sub(r"\1 ***", text)
    text = URL_LOGIN.sub("://***@", text)
    text = URL_VALUE.sub(lambda m: f"{m[1]}{m[2]}=***" if is_secret_query(m[2]) else m[0], text)
    return mask_number(text)


def mask(value):
    if isinstance(value, dict):
        return {mask_number(k): "***" if is_secret(k) else mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    if isinstance(value, str):
        if value.lstrip()[:1] in ("{", "["):   # JSON stored as text inside JSON
            try:
                return json.dumps(mask(json.loads(value)), ensure_ascii=False)
            except ValueError:
                pass
        return mask_text(value)
    if isinstance(value, int) and not isinstance(value, bool) and len(str(abs(value))) >= 10:
        return mask_number(str(value))
    return value


def is_noise(name):
    """Headers the browser adds itself, no help in finding the cause"""
    return name.startswith(":") or name.lower().startswith("sec-")


def is_secret_header(name, value):
    # Checks the name, and values that look like tokens whatever the header is called
    return (is_secret(name) or any(word in name.lower() for word in SECRET_HEADERS)
            or bool(re.match(r"(?i)(bearer|basic) |eyJ", value)))


def mask_headers(headers):
    return [f"{h['name']}: {'***' if is_secret_header(h['name'], h['value']) else mask_text(h['value'])}"
            for h in headers if not is_noise(h["name"])]


def mask_form(text):
    pairs = parse_qsl(text, keep_blank_values=True)
    return urlencode([(k, "***" if is_secret_query(k) else mask_text(v)) for k, v in pairs], safe="*")


def mask_body(text, encoding=None):
    if not text:
        return "No body"
    try:
        if encoding == "base64":
            raise ValueError
        return json.dumps(mask(json.loads(text)), ensure_ascii=False, indent=2)
    except ValueError:
        return "Hidden: not JSON, so secrets cannot be masked"


# The message Take Screenshot of Browser library writes, both as a file and embedded
PICTURE = re.compile(r'</td></tr><tr><td colspan="3">(<a [^>]*><img [^>]*></a>|<img [^>]*>)')

# The log sets data-theme on body, so the colors follow its own light/dark button
STYLE = """<style>
.netlog{color-scheme:light;--nl-hover-soft:rgba(22,24,29,.08);--nl-card:#fff;--nl-edge:#ccc;--nl-text:#16181d;--nl-muted:#5b6270;--nl-label:#404652;--nl-line:#e7eaef;--nl-track:#eef1f5;--nl-box:#f3f5f8;--nl-pic:#d5dae2;--nl-blue:#0b6bcb;--nl-ok-bg:#e4f4ed;--nl-ok:#0c6244;--nl-red:#c9252d;--nl-bad-bg:#fdeeee;--nl-bad-hover:#fbdfe0;--nl-bad-tag:#fde8e8;--nl-bad:#a31720;--nl-slow-bg:#fff1e0;--nl-slow:#c2570c;--nl-late:#9a3f00;--nl-warn-bg:#ffe58a;--nl-warn:#3b2c00}
[data-theme="dark"] .netlog{color-scheme:dark;--nl-hover-soft:rgba(255,255,255,.09);--nl-card:#1c2227;--nl-edge:#424f5a;--nl-text:#e2e1d7;--nl-muted:#a3acb5;--nl-label:#c3cad1;--nl-line:#35414a;--nl-track:#2c373f;--nl-box:#12171b;--nl-pic:#424f5a;--nl-blue:#58a6ff;--nl-ok-bg:#1e3d31;--nl-ok:#8fdcb5;--nl-red:#ff7b72;--nl-bad-bg:#38232a;--nl-bad-hover:#492b33;--nl-bad-tag:#5a2a30;--nl-bad:#ffb9b2;--nl-slow-bg:#38291a;--nl-slow:#e8883a;--nl-late:#ffb070;--nl-warn-bg:#54430c;--nl-warn:#ffe9a3}
.messages:has(.netlog),.messages:has(.netlog)>tbody,.messages tr:has(>td>.netlog),.messages td:has(>.netlog){display:block}
.netlog{box-sizing:border-box;min-width:868px;margin:10px 0 30px;padding:22px 24px;border-radius:4px;background:var(--nl-card);border:1px solid var(--nl-edge);
color:var(--nl-text);font:13px/1.5 Helvetica,sans-serif;white-space:normal}
.netlog h4{margin:0 0 10px;font-size:15px;font-weight:600}
.netlog .row{display:flex;gap:14px;align-items:center;padding:10px;font:12px/1.5 monospace}
.netlog .head{padding:6px 10px;color:var(--nl-muted);font-family:inherit;font-size:13px}
.netlog details{border-top:1px solid var(--nl-line)}
.netlog summary{list-style:none;cursor:pointer;border-radius:4px}
.netlog summary::-webkit-details-marker{display:none}
.netlog summary:hover{background:var(--nl-track)}
.netlog summary:focus-visible{outline:3px solid var(--nl-blue);outline-offset:-2px}
.netlog summary::before{content:"\\203A";width:10px;font-size:18px;line-height:1;color:var(--nl-muted)}
.netlog details[open]>summary::before{transform:rotate(90deg)}
.netlog .head::before{content:"";width:10px}
.netlog .no{width:20px;color:var(--nl-muted)}.netlog .api{width:300px;overflow-wrap:anywhere}.netlog .api i{font-style:normal;color:var(--nl-muted)}
.netlog .track{flex:1;position:relative;height:14px;min-width:120px;border-radius:7px;background:var(--nl-track)}
.netlog .head .track{background:none;height:auto;display:flex;justify-content:space-between}
.netlog .bar{position:absolute;top:0;height:14px;min-width:6px;border-radius:7px;background:var(--nl-blue)}
.netlog .code{width:64px;padding:2px 0;border-radius:4px;text-align:center;background:var(--nl-ok-bg);color:var(--nl-ok)}
.netlog .head .code{background:none;color:inherit}
.netlog .bad .bar{background:var(--nl-red)}.netlog .bad .code{background:var(--nl-bad-tag);color:var(--nl-bad)}
.netlog .sec{width:80px;text-align:right}
.netlog .bodies{display:grid;grid-template:auto auto 1fr/1fr 1fr;column-gap:16px;padding:4px 10px 18px 34px}.netlog .bodies div{min-width:0;font-weight:600}
.netlog .bodies>div{display:grid;grid-row:span 3;grid-template-rows:subgrid;grid-template-columns:minmax(0,1fr)}
.netlog pre{margin:2px 0 0;padding:14px;border:0;border-radius:4px;background:var(--nl-box);color:var(--nl-text);
font:12px/1.6 monospace;white-space:pre-wrap;overflow-wrap:anywhere}
.netlog .err{margin:0 0 8px;border:0;border-radius:4px;background:var(--nl-bad-bg)}
.netlog .err>summary{display:flex;gap:18px;align-items:center;padding:10px 16px;border-radius:4px;font:12px/1.4 monospace}
.netlog .err>summary:hover{background:var(--nl-bad-hover)}.netlog .err>summary b{font-size:24px;line-height:1;color:var(--nl-red)}
.netlog .err>summary .api{flex:1;width:auto;font-size:14px}.netlog .err .bodies{padding:2px 16px 16px}.netlog .err pre{background:var(--nl-card)}
.netlog .cap{display:flex;align-items:center;justify-content:space-between;min-height:30px}
.netlog .copy{display:flex;gap:6px;align-items:center;padding:5px 8px;border:0;border-radius:4px;background:none;color:var(--nl-label);font:13px/1.4 Helvetica,sans-serif;cursor:pointer}
.netlog .copy:hover{background:var(--nl-hover-soft);color:var(--nl-text)}.netlog .copy:focus-visible{outline:2px solid var(--nl-blue)}
.netlog .hdr{border:0;margin:0 0 4px}.netlog .hdr.none{padding:6px 4px;font-weight:400;font-size:13px;color:var(--nl-label)}.netlog .hdr pre{margin-bottom:8px}.netlog .hdr>summary{font-weight:400;display:flex;gap:6px;align-items:center;padding:6px 4px;font-size:13px;color:var(--nl-label)}
.netlog .hdr>summary:hover{background:var(--nl-hover-soft)}
.netlog .warn{margin:0 0 12px;padding:9px 14px;border-radius:4px;background:var(--nl-warn-bg);color:var(--nl-warn);font-weight:600}
.netlog details.slow{background:var(--nl-slow-bg)}.netlog .slow .bar{background:var(--nl-slow)}
.netlog .late{font-weight:700;color:var(--nl-late)}
.netlog .more{margin-top:14px}.netlog .more>summary{padding:12px 10px;display:flex;gap:10px;align-items:center}
.netlog .err{margin-bottom:12px}
.netlog h5{margin:20px 0 4px;font-size:14px;font-weight:600}
.netlog details.bad{background:var(--nl-bad-bg)}
.netlog .shot{border:0;margin:0 0 18px}.netlog .shot>summary{display:flex;gap:10px;align-items:center;padding:4px 0 8px;font-size:14px;font-weight:600}
.netlog .shot img{display:block;box-sizing:border-box;max-width:100%!important;max-height:50vh!important;border:1px solid var(--nl-pic)!important;border-radius:4px}
.netlog .hdr[open]{display:flex;flex-direction:column}.netlog .hdr pre{flex:1;max-height:360px;overflow:auto}
.netlog .hdr::details-content{display:flex;flex-direction:column}
.netlog .hdr[open]::details-content{flex:1}
</style>"""


def to_curl(request, real):
    """With real=False secrets are masked. Fill in the <...> and *** parts before running the command."""
    def quote(text):
        return "'" + text.replace("'", "'\\''") + "'"

    url, text = request["url"], (request.get("postData") or {}).get("text")
    if not real:
        parts = urlsplit(url)
        query = "?" + mask_form(parts.query) if parts.query else ""
        host = parts.netloc.rpartition("@")[2]   # drop user:password@
        url = f"{parts.scheme}://{host}{mask_text(parts.path)}{query}"
        if text:
            try:
                text = json.dumps(mask(json.loads(text)), ensure_ascii=False)
            except ValueError:
                text = "<BODY>"
    command = ["curl", "-X", quote(request["method"]), quote(url)]
    for header in request.get("headers", []):
        name, value = header["name"], header["value"]
        if is_noise(name) or name.lower() in CURL_SKIPS:
            continue
        if not real:
            value = f"<{name.upper()}>" if is_secret_header(name, value) else mask_text(value)
        command += ["-H", quote(f"{name}: {value}")]
    if text:
        command += ["--data-raw", quote(text)]
    return " ".join(command)


# execCommand is the fallback for logs opened over http, where the clipboard is blocked
ICON = ('<svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5">'
        '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 3v-.5h-8v8H3"/></svg>')
COPY = ("var b=this,t=b.dataset.curl,s=b.querySelector('span'),done=function(ok){s.textContent=ok?'Copied':'Copy failed';"
        "setTimeout(function(){s.textContent='curl'},2000)},"
        "old=function(){var a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();"
        "var ok=document.execCommand('copy');a.remove();done(ok)};"
        "navigator.clipboard?navigator.clipboard.writeText(t).then(function(){done(true)},old):old()")


# Opening or closing one side does the same to the other, so both stay the same height
PAIR = ("var o=this.parentNode,p=o.nextElementSibling||o.previousElementSibling;"
        "p=p.children[[].indexOf.call(o.children,this)];if(p.tagName=='DETAILS')p.open=this.open")


def fold(headers):
    """Headers start closed because they are long and needed less often than the body"""
    if not headers:
        return '<div class="hdr none">No headers</div>'
    return (f'<details class="hdr" ontoggle="{PAIR}"><summary>Headers ({len(headers)})</summary>'
            f'<pre>{escape(chr(10).join(headers))}</pre></details>')


def render(calls, picture=""):
    main = [c for c in calls if not c["extra"]]
    extra = [c for c in calls if c["extra"]]
    first = min(c["start"] for c in calls)
    last = max(c["start"] + c["ms"] for c in calls)
    if main:
        first = min(c["start"] for c in main)
        last = max(c["start"] + c["ms"] for c in main)
    # Calls with a status come first, because calls without a reply are often just cancelled by a page change
    errors = sorted(((n, c) for n, c in enumerate(main, 1) if c["bad"]), key=lambda e: e[1]["status"] <= 0)
    slow = [c for c in main if c["slow"]]
    cards = [
        f'<details class="err"{"" if i else " open"}><summary><b>{status_of(c)}</b>{api_of(c)}'
        f'<span>Call {n} of {len(main)}</span>{time_of(c)}</summary>{bodies_of(c)}</details>'
        for i, (n, c) in enumerate(errors)]
    if errors:
        silent = sum(c["status"] <= 0 for _, c in errors)
        failed = len(errors) - silent
        title = f"{failed or silent} of {len(main)} API calls {'failed' if failed else 'got no reply'}"
        if failed and silent:
            title += f", {silent} got no reply"
    elif slow:
        title = f"No API errors, but {len(slow)} of {len(main)} calls took longer than {main[0]['slow_after']:g} s"
    elif main:
        title = "No API errors. Check the response data."
    else:
        title = "No API calls, only page files"
    # Start a new full-width row. Log rows have 4 cells.
    parts = ['</td></tr><tr><td colspan="4">', STYLE, '<div class="netlog">']
    if picture:
        parts.append(f'<details class="shot" open><summary>Screenshot</summary>{picture}</details>')
    parts.append(f"<h4>{title}</h4>")
    if any(c["real_curl"] for c in calls):
        parts.append('<p class="warn">The curl commands in this log contain real tokens and data. Do not share this file.</p>')
    parts += cards
    if main:
        parts.append(f"<h5>All API calls</h5>{rows_of(main, first, last)}")
    if extra:
        begin, end = min(c["start"] for c in extra), max(c["start"] + c["ms"] for c in extra)
        parts.append(f'<details class="more"><summary>Page files ({len(extra)})</summary>'
                     f'{rows_of(extra, begin, end)}</details>')
    return "".join(parts) + "</div>"


def rows_of(calls, first, last):
    span = max(last - first, 1)
    rows = ['<div class="row head"><span class="no">#</span><span class="api">API</span>'
            f'<span class="track"><span>{first / 1000:.3f} s</span><span>{last / 1000:.3f} s</span></span>'
            '<span class="code">Status</span><span class="sec">Start</span><span class="sec">Duration</span></div>']
    for number, c in enumerate(calls, 1):
        left = min((c["start"] - first) / span * 100, 99)
        width = min(c["ms"] / span * 100, 100 - left)
        rows.append(
            f'<details class="{"bad" if c["bad"] else "slow" if c["slow"] else "ok"}"><summary class="row"><span class="no">{number}</span>{api_of(c)}'
            f'<span class="track"><span class="bar" style="left:{left:.2f}%;width:{width:.2f}%"></span></span>'
            f'<span class="code">{status_of(c)}</span><span class="sec">{c["start"] / 1000:.3f} s</span>'
            f'{time_of(c)}</summary>{bodies_of(c)}</details>')
    return "".join(rows)


def status_of(c):
    return c["status"] if c["status"] > 0 else "No reply"


def time_of(c):
    if c["status"] <= 0 and not c["ms"]:
        return '<span class="sec">-</span>'   # cancelled before a response, so the duration is unknown
    text = f'{c["ms"]:.0f} ms' if c["ms"] < 10000 else f'{c["ms"] / 1000:.1f} s'
    return f'<span class="sec{" late" if c["slow"] else ""}">{text}</span>'


def api_of(c):
    return f'<span class="api"><i>{escape(c["method"])}</i> {escape(c["path"])}</span>'


def body_of(text):
    return f'<details class="hdr" ontoggle="{PAIR}" open><summary>Body</summary><pre>{escape(text)}</pre></details>'


def bodies_of(c):
    copy = (f'<button type="button" class="copy" data-curl="{escape(c["curl"])}" onclick="{COPY}">'
            f'{ICON}<span>curl</span></button>')
    return (f'<div class="bodies"><div><div class="cap">Request{copy}</div>'
            f'{fold(c["request_headers"])}{body_of(c["request"])}</div>'
            f'<div><div class="cap">Response</div>{fold(c["response_headers"])}'
            f'{body_of(c["response"] or "Not kept in the log for page files")}</div></div>')
