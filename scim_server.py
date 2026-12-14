"""Minimal SCIM 2.0 server for Okta user provisioning (Lab 1).

SCIM = System for Cross-domain Identity Management (RFC 7643/7644).
Okta (the identity provider) calls these endpoints to create, update and
deactivate users in "our app" automatically.

Run:   .venv/Scripts/python scim_server.py
Token: set SCIM_TOKEN env var (default below). Okta sends it as
       "Authorization: Bearer <token>".
Every request and response is logged to scim.log so you can debug from logs.
"""
import hmac
import json
import os
import uuid
from datetime import datetime, timezone

from flask import Flask, jsonify, request

app = Flask(__name__)
TOKEN = os.environ.get("SCIM_TOKEN", "lab1-secret-token")
DB_FILE = "users.json"          # our "app database": a JSON file
LOG_FILE = "scim.log"
USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
# Only these can be set by PUT/PATCH; "id" and "meta" belong to the server.
MUTABLE = ("userName", "name", "emails", "displayName", "active")


# ---------- storage ----------
def load_users():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_users(users):
    with open(DB_FILE, "w", encoding="utf-8") as f:
        json.dump(users, f, indent=2)


# ---------- helpers ----------
def scim_error(status, detail):
    """SCIM errors have their own JSON shape (RFC 7644 section 3.12)."""
    return jsonify({"schemas": [ERROR_SCHEMA], "status": str(status), "detail": detail}), status


def to_scim(user):
    """Return the stored user in SCIM format, with meta info."""
    out = dict(user)
    out["schemas"] = [USER_SCHEMA]
    out["meta"] = {"resourceType": "User", "location": f"{request.host_url}scim/v2/Users/{user['id']}"}
    return out


def redact(obj):
    """Copy of a request body with every password replaced, safe to print and log."""
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if not isinstance(obj, dict):
        return obj
    if str(obj.get("path", "")).lower() == "password":   # PATCH {"path": "password", "value": "..."}
        obj = {**obj, "value": "[redacted]"}
    return {k: "[redacted]" if k.lower() == "password" else redact(v) for k, v in obj.items()}


def log(entry):
    entry["time"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


# ---------- auth + logging around every request ----------
@app.before_request
def check_token():
    body = redact(request.get_json(silent=True))
    print(f"\n>>> {request.method} {request.full_path}")
    if body:
        print(json.dumps(body, indent=2))
    log({"dir": "in", "method": request.method, "path": request.full_path, "body": body})
    sent = request.headers.get("Authorization", "").encode()
    if not hmac.compare_digest(sent, f"Bearer {TOKEN}".encode()):   # constant time: no timing leak
        return scim_error(401, "Invalid or missing bearer token")


@app.after_request
def log_response(resp):
    print(f"<<< {resp.status}")
    log({"dir": "out", "status": resp.status_code, "body": resp.get_json(silent=True)})
    return resp


# ---------- endpoints ----------
@app.get("/scim/v2/Users")
def list_users():
    """Okta checks if a user exists first: ?filter=userName eq "jane@x.com"."""
    users = list(load_users().values())
    flt = request.args.get("filter", "")
    if flt.startswith("userName eq "):
        wanted = flt.split(" eq ", 1)[1].strip('"').lower()
        users = [u for u in users if u["userName"].lower() == wanted]
    try:
        start = int(request.args.get("startIndex", 1))
        count = int(request.args.get("count", 100))
    except ValueError:
        return scim_error(400, "startIndex and count must be integers")
    if start < 1 or count < 0:
        return scim_error(400, "startIndex must be 1 or more and count 0 or more")
    page = users[start - 1:start - 1 + count]
    return jsonify({
        "schemas": [LIST_SCHEMA],
        "totalResults": len(users),
        "startIndex": start,
        "itemsPerPage": len(page),
        "Resources": [to_scim(u) for u in page],
    })


@app.post("/scim/v2/Users")
def create_user():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data.get("userName"):
        return scim_error(400, "userName is required")
    users = load_users()
    if any(u["userName"].lower() == data["userName"].lower() for u in users.values()):
        return scim_error(409, "User already exists")  # 409 = conflict
    user = {
        "id": str(uuid.uuid4()),
        "userName": data["userName"],
        "name": data.get("name", {}),
        "emails": data.get("emails", []),
        "displayName": data.get("displayName", ""),
        "active": data.get("active", True),
    }
    users[user["id"]] = user
    save_users(users)
    return jsonify(to_scim(user)), 201


@app.get("/scim/v2/Users/<uid>")
def get_user(uid):
    user = load_users().get(uid)
    return jsonify(to_scim(user)) if user else scim_error(404, "User not found")


@app.put("/scim/v2/Users/<uid>")
def replace_user(uid):
    """Okta sends the full user when a profile field changes."""
    users = load_users()
    if uid not in users:
        return scim_error(404, "User not found")
    data = request.get_json()
    for key in MUTABLE:
        if key in data:
            users[uid][key] = data[key]
    save_users(users)
    return jsonify(to_scim(users[uid]))


@app.patch("/scim/v2/Users/<uid>")
def patch_user(uid):
    """Okta deactivates a user with PATCH: {"op": "replace", "value": {"active": false}}."""
    users = load_users()
    if uid not in users:
        return scim_error(404, "User not found")
    for op in request.get_json().get("Operations", []):
        if op.get("op", "").lower() != "replace":
            continue
        if "path" in op:                       # form 1: {"path": "active", "value": false}
            changes = {op["path"]: op.get("value")}
        else:                                  # form 2: {"value": {"active": false}}
            changes = op.get("value") or {}
        # Read-only fields (id, meta) and unknown keys are ignored, like PUT does.
        users[uid].update({k: v for k, v in changes.items() if k in MUTABLE})
    save_users(users)
    return jsonify(to_scim(users[uid]))


if __name__ == "__main__":
    print(f"SCIM server on http://localhost:5000/scim/v2  (token: {TOKEN})")
    app.run(port=5000)
