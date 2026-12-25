# robotframework-networklog

When a test that uses [Browser library](https://robotframework-browser.org) fails, this library shows the API calls made in that test under the failed keyword in `log.html`.

![API calls of a failed test in log.html: the call that returned 500, with its request and response, above a timeline of all calls](https://raw.githubusercontent.com/kkpatch/robotframework-networklog/main/docs/log.png)

## Install

```
pip install robotframework-networklog
```

Works with Python 3.9+, Robot Framework 7.0+ and Browser library 18.0+. Versions you already have are kept if they are new enough.

Browser library also needs its own setup once: run `rfbrowser init`, or install `robotframework-browser-batteries`.

## Use

```robotframework
*** Settings ***
Library           Browser
Library           NetworkLog
Suite Setup       Open Browser With Network Log    https://example.com
Suite Teardown    Close Browser
```

Run your tests as usual. No extra options are needed.

It takes the same arguments as `Open Browser`, in the same order: `url`, `browser`, `headless`, `pause_on_failure` and `bypassCSP`. Only the default of `pause_on_failure` differs: it is `False`, so that a failed test does not stop the run and wait for Enter.

All arguments of `New Browser`, `New Context` and `New Page` work too, except `recordHar`, which this library sets itself. `proxy` goes to `New Context`. For example, to maximize the window in an installed Edge:

```robotframework
Open Browser With Network Log    https://example.com    channel=msedge    args=['--start-maximized']    viewport=None
```

These arguments are for the network log:

| Argument | Default | Meaning |
| --- | --- | --- |
| `api_pattern` | record everything | Record only URLs containing this text, such as `/api/,/gateway/` |
| `slow_after` | `30s` | Calls slower than this are orange |
| `real_curl` | `False` | `True` puts real tokens in the curl button |

## Sensitive data

- Passwords, tokens, cookies, API keys, JWTs and numbers of 10 digits or more (last 4 kept) are masked before anything is written to the log.
- **Not masked:** names, email addresses, postal addresses, amounts, keyword arguments, and anything visible in the screenshot.
- `real_curl=True` writes real tokens to `log.html` and `output.xml`. Do not use it where other people can open the results.
- Raw network files stay in the temp folder during the run and are deleted at the end. If the process is killed, delete the `network-log-*` folders in temp yourself.
- The library sends nothing anywhere.

## Limits

- Only the browser opened with `Open Browser With Network Log` is recorded, not contexts your tests open themselves.
- Only calls made by the browser are recorded, not those made with RequestsLibrary.

## License

MIT
