import sqlite3

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

import marketplace
from app.config import (
    DB,
    MODELS,
    ROOT,
    UPLOAD,
)
from app.core.exceptions import database_error
from app.core.pages import page
from app.core.security import (
    redirect,
    require_csrf,
    require_user,
)
from app.database.connection import db
from app.database.migrations import migrate
from app.modules.admin import management, transfer
from app.modules.admin import router as admin
from app.modules.auth import account
from app.modules.auth import router as auth
from app.modules.cars import media
from app.modules.cars import router as cars
from app.modules.comparison import router as comparison
from app.modules.favorites import router as favorites
from app.modules.finance import router as finance
from app.modules.search import router as search
from app.modules.system import router as system
from app.modules.valuation import router as valuation
from curated_prices import install as install_price_references
from database_backup import backup_lifespan

migrate()
app = FastAPI(title="AutoValue", lifespan=backup_lifespan)
app.mount("/static/uploads", StaticFiles(directory=UPLOAD), name="uploads")
app.mount("/static/models", StaticFiles(directory=MODELS), name="models")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

app.add_exception_handler(sqlite3.OperationalError, database_error)
for module in (auth, account, search, cars, media, valuation, finance, system):
    app.include_router(module.router)

for installer in (management, transfer, favorites, comparison):
    installer.install(app, db, page, require_user, require_csrf, redirect, DB)
admin.install(app, db, page, require_user, require_csrf, redirect)
marketplace.install(app, db, require_user, require_csrf, redirect, DB)
install_price_references(app, db, page, DB)
