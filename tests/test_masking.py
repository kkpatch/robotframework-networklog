"""Secrets must not reach the log, and normal data must stay readable"""
import json

import NetworkLog as N
import pytest

JWT="eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.SECRETSIG"
def entry(url="https://x.test/a", rh=(), body=None, resp="{}", sh=(), method="POST"):
    h=lambda p:[{"name":a,"value":b} for a,b in p]
    e={"request":{"method":method,"url":url,"headers":h(rh)},"response":{"status":200,"headers":h(sh),"content":{"mimeType":"application/json","text":resp}},"startedDateTime":"2026-01-01T00:00:00Z","time":1}
    if body is not None: e["request"]["postData"]={"text":body}
    return e
cases={
 "query api_key":entry("https://x.test/a?api_key=SECRETVAL"),
 "query session_id":entry("https://x.test/a?sessionId=SECRETVAL"),
 "query oauth code":entry("https://x.test/cb?code=SECRETVAL"),
 "query signature":entry("https://x.test/a?X-Amz-Signature=SECRETVAL"),
 "referer header":entry(rh=[("Referer","https://x.test/p?token=SECRETVAL")]),
 "location header":entry(sh=[("Location","https://x.test/cb#access_token=SECRETVAL")]),
 "jwt in path":entry(f"https://x.test/reset/{JWT}"),
 "user:pass in url":entry("https://bob:SECRETVAL@x.test/a"),
 "body apiKey":entry(body='{"apiKey":"SECRETVAL"}'),
 "body sessionId":entry(resp='{"sessionId":"SECRETVAL"}'),
 "body jwt other name":entry(resp=json.dumps({"data":JWT})),
 "body bare string":entry(resp=json.dumps(JWT)),
 "json in string":entry(resp=json.dumps({"payload":json.dumps({"password":"SECRETVAL"})})),
 "bearer in text":entry(resp=json.dumps({"msg":"sent Bearer SECRETVALSECRETVAL ok"})),
 "account as key":entry(resp='{"1112224417":1}'),
 "x-pin header":entry(rh=[("X-Pin","SECRETVAL")]),
 "password":entry(body='{"password":"SECRETVAL"}'),
 "bearer header":entry(rh=[("Authorization","Bearer SECRETVAL")]),
 "cookie":entry(rh=[("Cookie","a=SECRETVAL")],sh=[("Set-Cookie","a=SECRETVAL")]),
 "form body":entry(body="password=SECRETVAL"),
}


@pytest.mark.parametrize("name", cases)
def test_secret_is_hidden(name):
    call = N.read_entry(cases[name], False, 30)
    call["start"] = 0
    html = N.render([call])
    assert not any(s in html for s in ("SECRETVAL", "SECRETSIG", "1112224417"))


def test_normal_data_is_kept():
    call = N.read_entry(entry("https://x.test/a?page=2", resp='{"code":"E01","author":"Ann"}'), False, 30)
    assert call["path"] == "/a?page=2"
    assert json.loads(call["response"]) == {"code": "E01", "author": "Ann"}


def test_html_and_shell_are_escaped():
    call = N.read_entry(entry(method="GET|calc", resp='{"a":"<script>"}'), False, 30)
    call["start"] = 0
    assert "<script>" not in N.render([call])
    assert "'GET|calc'" in call["curl"]


@pytest.mark.parametrize("text", ["2026-12-25 01:00:17", "from 2026-12-25 23:59 to 2026-12-26 00:10"])
def test_dates_stay_readable(text):
    assert N.mask_text(text) == text


@pytest.mark.parametrize("text", ["2026-12-25 0100", "2012 1225 1234 5678", "1234567890", "12026-12-25 01:00", "2026-13-25 01:00"])
def test_numbers_that_only_look_like_dates_are_masked(text):
    assert N.mask_text(text).startswith("***")


def test_number_after_a_date_is_masked():
    assert "0812345678" not in N.mask_text("2026-12-25 01:00:17 0812345678")


def with_response(status, size, body_size, method="GET"):
    e = entry(method=method, resp="")
    e["response"].update(status=status, bodySize=body_size)
    e["response"]["content"]["size"] = size
    call = N.read_entry(e, False, 30)
    call["start"] = 0
    return call


@pytest.mark.parametrize("args, start", [
    ((200, -1, 429), "Not recorded"), ((200, -1, -743), "Not recorded"), ((200, 0, 1951), "No body"), ((204, 0, 470), "No body"),
    ((302, -1, 456), "No body"), ((200, -1, 429, "HEAD"), "No body"), ((-1, -1, -1), "No reply")])
def test_missing_body_says_why(args, start):
    assert with_response(*args)["response"].startswith(start)


def test_errors_with_a_status_come_before_calls_without_a_reply():
    ok, silent, bad = (with_response(s, 0, 0) for s in (200, -1, 401))
    page = N.render([ok, silent, bad])
    assert "<h4>1 of 3 API calls failed, 1 got no reply</h4>" in page
    assert page.index("<b>401</b>") < page.index("<b>No reply</b>")
    assert "Call 3 of 3" in page
    assert "<h4>1 of 2 API calls got no reply</h4>" in N.render([ok, silent])
    assert "<h4>1 of 2 API calls failed</h4>" in N.render([ok, bad])


def test_api_calls_and_page_files_share_one_time_scale():
    api, page_file = (with_response(200, 0, 0) for _ in range(2))
    api.update(start=1000, ms=500)
    page_file.update(start=0, ms=2000, extra=True)
    page = N.render([api, page_file])
    assert page.count("<span>0.000 s</span><span>2.000 s</span>") == 2
    assert "left:50.00%;width:25.00%" in page and "left:0.00%;width:100.00%" in page
