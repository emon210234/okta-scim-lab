# Okta SCIM 2.0 provisioning lab

I connected a free Okta org to a small SCIM 2.0 server running on my PC, so that Okta creates, updates and deactivates users in "the app" automatically. Then I broke the connection on purpose in four ways (plus one real outage) and traced each failure from both ends: Okta's provisioning errors and the server's request log.

## What this shows

- **SCIM provisioning end to end:** a real Okta org creates, updates and deactivates users in a small Flask SCIM 2.0 server over HTTPS with a bearer token, and the table below records exactly what Okta sent for each admin action.
- **Troubleshooting from both sides:** four deliberate failures and one real outage, each traced through Okta's provisioning tasks and the server's own request log, with screenshots.
- **Identity-matching pitfalls:** how a case-insensitive `userName` match links an existing account, and how a username mismatch silently leaves an orphan account behind.

Stack: Python, Flask, Okta (free Integrator plan), Cloudflare quick tunnel (`cloudflared`), pytest.

![Okta Tasks page showing a failed profile push: "Unauthorized. Errors reported by remote server: Invalid or missing bearer token"](screenshots/caseA_wrong_token_error.png)

*Case A: the server rejected Okta's token, and Okta shows the app's own error message.*

## The system

```
Okta (source of truth)  ──HTTPS + Bearer token──▶  Cloudflare Tunnel  ──▶  scim_server.py (Flask, localhost:5000)  ──▶  users.json
        ▲                                                                              │
        └──────────────────────── reply code (2xx = done, 4xx/5xx/none = failed task) ─┘
```

- **Okta** is the boss list. It sends orders; the app never edits Okta.
- **The tunnel** (`cloudflared`) gives my PC a public HTTPS address that Okta can call.
- **`scim_server.py`** is a toy "app" that only keeps its own user list (`users.json`) in step with Okta. It checks the bearer token on every request and logs every request and reply to `scim.log`.
- **Feedback loop:** Okta reads each reply code. A failure becomes a task in Okta (Dashboard → Tasks) that an admin can retry after fixing the cause.

## What Okta sent (observed in the log)

| Okta action | Request | Reply |
|---|---|---|
| Test API Credentials / Save | `GET /scim/v2/Users?startIndex=1&count=2`, `GET /scim/v2/Groups` | 200, 404 (no Groups support) |
| Assign a person | `GET /Users?filter=userName eq "…"` (duplicate check), then `POST /Users` | 200, then 201 Created with the app's `id` |
| Change a profile field | `GET /Users/{app id}`, then `PUT /Users/{app id}` with the full user | 200, 200 |
| Unassign a person | `PATCH /Users/{app id}` with `{"op": "replace", "value": {"active": false}}` | 200 (deactivated, not deleted) |

A PUT replaces the whole user, so Okta reads the app's copy first. A PATCH sends only the change, so it's one call.

## Troubleshooting cases

| Case | What broke | Reached `scim.log`? | Okta's error (Dashboard → Tasks) | Fix |
|---|---|---|---|---|
| Real outage | Cloudflare stopped publishing the quick-tunnel address (the process still looked healthy) | no | "…push profile update…: null" | new tunnel, new Base URL, Retry |
| A: wrong token | server started with a different `SCIM_TOKEN` | yes, `401` | "Unauthorized. Errors reported by remote server: Invalid or missing bearer token" | same token on both sides, Retry |
| B: tunnel down | `cloudflared` stopped | no | "…The host is configured as a Cloudflare Tunnel, but Cloudflare is currently unable to reach it." | start the tunnel (new address, see C) |
| C: address changed | tunnel restarted, Okta still had the old Base URL | no | "…: null" | update Base URL, Test, Save, Retry |
| D: username matching | an account already existed in the app before Okta | yes | none | see below |

Screenshots (in [`screenshots/`](screenshots/)): [`update-failed.png`](screenshots/update-failed.png) (outage), [`error_api_integration.png`](screenshots/error_api_integration.png) (a throttled fallback tunnel answering "Bad Gateway"), [`caseA_wrong_token_error.png`](screenshots/caseA_wrong_token_error.png), [`caseB.png`](screenshots/caseB.png), [`restarting_cloudfared_caseC.png`](screenshots/restarting_cloudfared_caseC.png), [`cannot_create_Carol.png`](screenshots/cannot_create_Carol.png) (free-org email-domain rule), [`new-base-url-not-working.png`](screenshots/new-base-url-not-working.png) (Base URL missing `/scim/v2`).

**Case D in detail.** The server matches `userName` case-insensitively.
- Same username, different capitals (`JANE.DOE@EXAMPLE.COM` in the app, lowercase in Okta): Okta's filter found the old account, read it, and sent a PUT. **Linked, no duplicate.**
- Different username (`TEST.CAROL@example.com` in the app, another address in Okta): the filter found nothing, so Okta sent a POST. **Duplicate account, and the old one is an orphan** that Okta will never deactivate. The real-world fix is to align usernames or use Okta's Import before assigning.

**The rule I took from this:** read *who* is talking in Okta's error. The app's own words → the problem is in the app. Cloudflare's words → the tunnel. "null", a timeout or "Bad Gateway" → something before the app, and the app's log is empty. In this lab Okta never retried these failures on its own while I watched; each one needed the cause fixed and a manual Retry.

| Cloudflare's words (case B) | "null", the app's log empty (real outage) |
|---|---|
| ![Okta task error: "The host is configured as a Cloudflare Tunnel, but Cloudflare is currently unable to reach it."](screenshots/caseB.png) | ![Okta task error ending in "push profile update for test.alice@example.com: null"](screenshots/update-failed.png) |

## Run it locally

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python scim_server.py          # token defaults to lab1-secret-token; override with $env:SCIM_TOKEN
```

In a second terminal, check that it answers:

```powershell
curl.exe -H "Authorization: Bearer lab1-secret-token" http://localhost:5000/scim/v2/Users
```

Run the tests:

```powershell
.venv\Scripts\python -m pytest
```

## Connect Okta

```powershell
cloudflared tunnel --url http://localhost:5000
```

In Okta: add the **SCIM 2.0 Test App (OAuth Bearer Token)**, set the Base URL to `https://<tunnel>.trycloudflare.com/scim/v2` and the token, then enable Create, Update and Deactivate. `LAB_GUIDE.md` has the full step-by-step guide.

## Notes

- `scim_server.py` was written with an AI assistant (Claude). I set up Okta and the tunnel, ran every step, broke and fixed the integration, and read the logs.
- `users.json` and `scim.log` are not committed. Okta sends a generated password on create; the server replaces every password with `[redacted]` before printing or logging a request.
- The token here is a lab placeholder, and the tunnel addresses in the screenshots no longer exist.
- Not production code: no persistence beyond a JSON file, no Groups, a minimal PATCH implementation.

## Licence

MIT. See [LICENSE](LICENSE).
