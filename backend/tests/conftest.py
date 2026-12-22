import os

# Tests never start background jobs or touch real Google accounts.
os.environ["SCHEDULER"] = "off"
os.environ["DEMO_INBOX"] = ""  # set (even empty) so backend/.env cannot fill it in
