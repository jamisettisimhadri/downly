"""Load a local backend/.env file when one is present.

Container deployments set environment variables directly, so this is a
convenience for local development only.
"""

from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name('.env'))
