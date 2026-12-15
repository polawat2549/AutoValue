"""Only mount customer features that operate on fictional listings."""

import sqlite3

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.config import ROOT
from app.core.exceptions import database_error
from app.core.pages import page
from app.core.security import redirect, require_csrf
from app.database.connection import db
from app.database.migrations import migrate
from app.modules.cars.router import car_detail
from app.modules.comparison import router as comparison
from app.modules.favorites import router as favorites
from app.modules.finance import router as finance
from app.modules.search.router import home
from app.modules.system import router as system
from app.modules.valuation import router as valuation
from seed_demo import seed

migrate()
seed()
app = FastAPI(title="AutoValue Demo", openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.add_exception_handler(sqlite3.OperationalError, database_error)
app.get("/")(home)
app.get("/cars/{car_id:int}")(car_detail)
for module in (finance, system, valuation, favorites):
    app.include_router(module.router)
comparison.install(app, db, page, require_csrf, redirect)
