"""One-time Google login. Run from the backend folder:  python -m app.google_login

A browser opens. Choose the Gmail you added as a test user, click "Continue" on
"Google hasn't verified this app" (it is your own app), and allow access.
"""
from .google_api import GoogleNotConnected, login

if __name__ == "__main__":
    try:
        login()
    except GoogleNotConnected as error:
        raise SystemExit(str(error)) from error
    print("Google connected. token.json saved; StockPilot can now use Gmail and Calendar.")
