import json
from datetime import datetime, timezone

from fastapi import HTTPException


def admin_only(require_user):
    def check(request):
        user = require_user(request)
        if not user["is_admin"]:
            raise HTTPException(403, "สำหรับผู้ดูแลระบบเท่านั้น")
        return user

    return check


def record(c, actor, action, entity, entity_id, before=None, after=None):
    private = {
        "password",
        "password_hash",
        "token",
        "token_hash",
        "code_hash",
        "salt",
        "otp",
        "phone",
        "line_id",
        "email",
        "seller_email",
    }

    def redact(value):
        if hasattr(value, "keys"):
            return {key: redact(value[key]) for key in value.keys() if key not in private}
        if isinstance(value, (list, tuple)):
            return [redact(item) for item in value]
        return value

    def safe(value):
        return json.dumps(redact(value), ensure_ascii=False, default=str)

    c.execute(
        "INSERT INTO audit_log(actor_id,actor_email,action,entity,entity_id,before_json,after_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (
            actor["id"],
            actor["email"],
            action,
            entity,
            str(entity_id),
            safe(before),
            safe(after),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
