"""One-time helper: get a Twitch chat OAuth token using your own app.

Uses the Authorization Code flow with a local callback server — no third-party
token generators needed.

Steps this script does:
1. Opens the Twitch authorization page in your browser.
2. Starts a temporary local server on http://localhost:3000.
3. After you click Allow, Twitch redirects to localhost with a code.
4. The script exchanges the code for a token and prints it.

Run once, copy the token, then use it in main.py.

Usage:
    python get_chat_token.py
"""

import json
import os
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

REDIRECT_URI = "http://localhost:3000"
SCOPE = "chat:read"
AUTH_URL = "https://id.twitch.tv/oauth2/authorize"
TOKEN_URL = "https://id.twitch.tv/oauth2/token"

_auth_code: str | None = None


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        global _auth_code
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        code = params.get("code", [None])[0]
        error = params.get("error", [None])[0]

        if error:
            body = f"<h2>Error: {error}</h2><p>Check your app settings and try again.</p>"
            _auth_code = None
        elif code:
            _auth_code = code
            body = "<h2>Authorized! You can close this tab.</h2>"
        else:
            body = "<h2>No code received. Something went wrong.</h2>"

        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass  # suppress request log noise


def main() -> None:
    client_id = os.environ.get("TWITCH_CLIENT_ID") or input("Twitch app Client ID: ").strip()
    client_secret = os.environ.get("TWITCH_CLIENT_SECRET") or input(
        "Twitch app Client Secret: "
    ).strip()

    params = urllib.parse.urlencode({
        "client_id": client_id,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
    })
    auth_page = f"{AUTH_URL}?{params}"

    print("\nOpening Twitch authorization in your browser...")
    print("(If it doesn't open, paste this URL manually:)")
    print(auth_page)
    webbrowser.open(auth_page)

    print("\nWaiting for authorization callback on http://localhost:3000 ...")
    server = HTTPServer(("localhost", 3000), _Handler)
    server.handle_request()  # one request is all we need

    if _auth_code is None:
        print("Authorization failed or was denied.")
        return

    # Exchange the code for a token.
    data = urllib.parse.urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "code": _auth_code,
        "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI,
    }).encode()
    req = urllib.request.Request(TOKEN_URL, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode())

    token = payload.get("access_token")
    if not token:
        print(f"Token exchange failed: {payload}")
        return

    print("\n" + "=" * 60)
    print(f"Your chat OAuth token:\n\noauth:{token}")
    print("=" * 60)
    print('\nUse this as your answer when main.py asks for "Twitch chat OAuth token".')


if __name__ == "__main__":
    main()
