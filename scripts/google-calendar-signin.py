#!/usr/bin/env python3
"""One-off Google sign-in for Bede's read-only calendar access.

Run on your own machine, in a real terminal. Sign in as the assistant account,
then paste the address the browser lands on (the page itself need not load).
Writes a refresh token next to the client file and lists the visible calendars.
Standard library only.
"""

import base64
import hashlib
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

DIR = os.path.expanduser("~/.config/bede")
CLIENT_FILE = os.path.join(DIR, "google-client.json")
TOKEN_FILE = os.path.join(DIR, "google-token.json")
SCOPE = "https://www.googleapis.com/auth/calendar.readonly"


def call(url, data=None, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = urllib.parse.urlencode(data).encode() if data else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, body, headers), timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"Google returned HTTP {e.code}: {e.read().decode()[:500]}")


def main():
    with open(CLIENT_FILE) as f:
        client = next(iter(json.load(f).values()))
    redirect = next(
        (u for u in client.get("redirect_uris", []) if u.endswith("/oauth2callback")), None
    )
    if not redirect:
        sys.exit(f"No .../oauth2callback redirect URI in {CLIENT_FILE}")

    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    url = client["auth_uri"] + "?" + urllib.parse.urlencode({
        "client_id": client["client_id"],
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent select_account",
        "state": state,
        "code_challenge": challenge.rstrip(b"=").decode(),
        "code_challenge_method": "S256",
    })

    print("Sign in as the ASSISTANT account, not your own. Opening:\n\n" + url + "\n")
    webbrowser.open(url)
    print("After approving, the browser shows an error page. That is expected.")
    pasted = input("Paste the whole address from the address bar here: ").strip()

    query = urllib.parse.parse_qs(urllib.parse.urlparse(pasted).query)
    if query.get("state", [None])[0] != state:
        sys.exit("That address does not belong to this sign-in attempt. Run the script again.")
    if "code" not in query:
        sys.exit(f"Sign-in was not approved: {query.get('error', ['no code'])[0]}")

    token = call(client["token_uri"], {
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "code": query["code"][0],
        "code_verifier": verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect,
    })
    if "refresh_token" not in token:
        sys.exit("Google sent no refresh token. Run the script again.")
    if SCOPE not in token.get("scope", "").split():
        sys.exit("Calendar access was not granted. Run again and tick the calendar box.")

    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "refresh_token": token["refresh_token"],
            "token_uri": client["token_uri"],
        }, f)
    os.chmod(TOKEN_FILE, 0o600)
    print(f"\nSaved {TOKEN_FILE}")

    calendars = call(
        "https://www.googleapis.com/calendar/v3/users/me/calendarList",
        token=token["access_token"],
    ).get("items", [])
    print(f"\n{len(calendars)} calendars visible to this account (access level, name):")
    for c in calendars:
        name = c.get("summaryOverride") or c.get("summary", "?")
        print(f"  {c.get('accessRole', '?'):16} {name}{'  [own]' if c.get('primary') else ''}")


if __name__ == "__main__":
    main()
