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
