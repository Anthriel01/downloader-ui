"""``python -m app`` - run the server on 127.0.0.1:MG_PORT (default 8787). Loopback only, by design."""
import uvicorn

from .config import Config

if __name__ == "__main__":
    cfg = Config.from_env()
    uvicorn.run("app.main:app", host="127.0.0.1", port=cfg.port, log_level=cfg.log_level.lower())
