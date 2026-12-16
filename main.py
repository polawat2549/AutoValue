"""Compatibility entry point for existing launchers, CLI scripts and tests."""

import marketplace as marketplace
from app.config import DATA as DATA
from app.config import DB as DB
from app.config import MODELS as MODELS
from app.config import ROOT as ROOT
from app.config import UPLOAD as UPLOAD
from app.config import logger as logger
from app.core.security import password_hash as password_hash
from app.core.security import verify_password as verify_password
from app.database.connection import db as db
from app.main import app as app
from app.modules.valuation.router import estimate as estimate
from app.services.storage_service import media_file as media_file
