"""Start a single-instance persistent FastAPI service."""

import os

import uvicorn

from main import app

if os.environ.get("SEED_DEMO") == "1":
    from seed_demo import seed

    seed()
if __name__ == "__main__":
    uvicorn.run(
        app,
        access_log=False,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
    )
