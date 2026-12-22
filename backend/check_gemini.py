"""Checks the Gemini key and model. Run: python check_gemini.py"""
import os

import httpx
from dotenv import load_dotenv

load_dotenv()
API = "https://generativelanguage.googleapis.com/v1beta"
headers = {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}
model = os.environ["GEMINI_MODEL"]

email = "Sorry, no chicken tomorrow. We can still deliver the beef."
prompt = f"Which item is unavailable in this supplier email? Reply with one word.\n\n{email}"

response = httpx.post(
    f"{API}/models/{model}:generateContent",
    headers=headers,
    json={"contents": [{"parts": [{"text": prompt}]}]},
    timeout=30,
)

if response.status_code == 404:
    print(f"Model '{model}' was not found. Available Flash Lite models:")
    models = httpx.get(f"{API}/models", headers=headers, params={"pageSize": 1000}, timeout=30)
    for item in models.json().get("models", []):
        if "flash-lite" in item["name"]:
            print(" ", item["name"].removeprefix("models/"))
elif response.is_error:
    print("Error", response.status_code, response.text)
else:
    print("Gemini says:", response.json()["candidates"][0]["content"]["parts"][0]["text"])