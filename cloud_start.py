"""Run the public, single-process AutoValue demo on Render."""

import os

import uvicorn

from main import app

if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "10000")),
        access_log=False,
        proxy_headers=False,
    )
