"""Notificações do usuário e eventos do Socket.IO."""
from datetime import datetime

from flask import Blueprint, jsonify, request, session
from flask_socketio import emit, join_room

from sheets import get_ws_forecast, ws_get_all_records, ws_get_all_values

from forecast_sst.auth.decorators import login_required
from forecast_sst.extensions import logger, socketio
from forecast_sst.services.comum import _col_letter
from forecast_sst.services.notificacoes import active_connections, room_for_email, room_for_role

bp = Blueprint("notificacoes", __name__)


# ==========================================
# SOCKET.IO -- HANDLERS
# ==========================================
@socketio.on("connect")
def handle_connect():
    if "user" not in session:
        logger.warning(f"O Socket sem sessão: {getattr(request, 'sid', '?')}")
        return False
    user = session["user"]
    logger.info(f" Socket conectado: {user.get('email')} (sid={request.sid})")


@socketio.on("disconnect")
def handle_disconnect():
    sid = request.sid
    info = active_connections.pop(sid, None)
    if info:
        logger.info(f" Socket desconectado: {info.get('email')} (sid={sid}, role={info.get('role')})")


@socketio.on("join_tunnel")
def handle_join_tunnel(data):
    if "user" not in session:
        emit("tunnel_rejected", {"reason": "Não autenticado"})
        return

    user = session["user"]
    real_email = str(user.get("email", "")).strip().lower()
    real_role = user.get("nivel", "")

    claimed_email = str((data or {}).get("email", "")).strip().lower()
    claimed_role = (data or {}).get("role", "")

    if claimed_email != real_email or claimed_role != real_role:
        logger.warning(f"join_tunnel falso: sessão={real_email}/{real_role} vs cliente={claimed_email}/{claimed_role}")
        emit("tunnel_rejected", {"reason": "Identidade não confere."})
        return

    user_room = room_for_email(real_email)
    role_room = room_for_role(real_role)
    join_room(user_room)
    join_room(role_room)

    active_connections[request.sid] = {"email": real_email, "role": real_role, "connected_at": datetime.now()}
    emit("tunnel_joined", {"email": real_email, "role": real_role, "rooms": [user_room, role_room]})
    logger.info(f"o. Tunnel pronto: {real_email} ({real_role}) | sid={request.sid} | rooms=[{user_room}, {role_room}]")


@socketio.on("ping_check")
def handle_ping_check():
    emit("pong_check", {"timestamp": datetime.now().isoformat()})

@bp.route("/api/notifications", methods=["GET"])
@login_required
def get_user_notifications():
    try:
        ws = get_ws_forecast("Notificacoes")
        rows = ws_get_all_records(ws)
        email_user = session["user"]["email"].strip().lower()
        rows = [r for r in rows if str(r.get("Destinatario", "")).strip().lower() == email_user]
        return jsonify(rows)
    except Exception as e:
        logger.warning(f"Falha ao ler notificações: {e}")
        return jsonify([])


@bp.route("/api/notifications/read", methods=["POST"])
@login_required
def mark_notifications_as_read():
    try:
        email_user = session["user"]["email"].strip().lower()
        ws = get_ws_forecast("Notificacoes")
        values = ws_get_all_values(ws)
        if not values:
            return jsonify({"success": True})

        header = values[0]
        hup = [h.strip().upper() for h in header]
        try:
            idx_dest = hup.index("DESTINATARIO")
            idx_status = hup.index("STATUS")
        except ValueError:
            return jsonify({"success": False, "message": "Cabeçalho inválido."}), 500

        updates = []
        for i, r in enumerate(values[1:], start=2):
            dest = str(r[idx_dest]).strip().lower() if idx_dest < len(r) else ""
            status = str(r[idx_status]).strip() if idx_status < len(r) else ""
            if dest == email_user and status == "Nao_Lida":
                col_letter = _col_letter(idx_status + 1)
                updates.append((f"{col_letter}{i}", "Lida"))

        if updates:
            ws.batch_update(
                [{"range": cell, "values": [[val]]} for cell, val in updates],
                value_input_option="USER_ENTERED"
            )

        return jsonify({"success": True})
    except Exception as e:
        logger.error(f"Erro ao marcar notificações: {e}")
        return jsonify({"success": False, "message": str(e)}), 500
