"""
Quick smoke test -- confirms GROQ_API_KEY is set correctly and the model
responds, before wiring anything into the real retrieval/generation pipeline.

Setup:
    uv add groq python-dotenv
    Create a file named ".env" in this same folder, containing:
        GROQ_API_KEY=your-key-here

Run with:
    uv run python tests.py
"""

import os

from dotenv import load_dotenv
from groq import Groq

load_dotenv()  # reads .env in the current working directory into os.environ

assert os.environ.get("GROQ_API_KEY"), "GROQ_API_KEY is not set -- check your .env file"

client = Groq()

response = client.chat.completions.create(
    model="openai/gpt-oss-120b",
    messages=[{"role": "user", "content": "Reply with exactly: connection ok"}],
)

print(response.choices[0].message.content)