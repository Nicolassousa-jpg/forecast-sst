"""Decorators de permissão: exige login e, opcionalmente, um perfil."""
from functools import wraps

from flask import jsonify, session


# ==========================================
# DECORATORS
# ==========================================
def login_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if "user" not in session:
            return jsonify({"error": "Não autorizado"}), 401
        return f(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if "user" not in session:
                return jsonify({"error": "Não autorizado"}), 401
            if session["user"].get("nivel") not in roles:
                return jsonify({"error": "Acesso negado"}), 403
            return f(*args, **kwargs)
        return wrapper
    return decorator
