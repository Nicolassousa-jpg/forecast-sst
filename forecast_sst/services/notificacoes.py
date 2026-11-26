"""Envio de notificações em tempo real (Socket.IO) por usuário e por perfil."""
from datetime import datetime

from sheets import get_ws_forecast

from forecast_sst.extensions import logger, socketio
from forecast_sst.services.comum import gerar_id_unico


active_connections = {}


def room_for_email(email: str) -> str:
    return f"user:{str(email).strip().lower()}"


def room_for_role(role: str) -> str:
    return f"role:{role}"


def emit_notification_to_user(email: str, mensagem: str, tipo: str = "info", extra=None):
    if not email:
        return
    payload = {
        "email": str(email).strip().lower(),
        "msg": mensagem,
        "tipo": tipo,
        "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }
    if extra:
        payload.update(extra)
    room = room_for_email(email)
    socketio.emit("notification_stream", payload, room=room)
    logger.debug(f" Notificação enviada para {email} (room={room}): {mensagem}")


def emit_notification_to_role(role: str, mensagem: str, tipo: str = "info", extra=None):
    payload = {
        "role": role,
        "msg": mensagem,
        "tipo": tipo,
        "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    }
    if extra:
        payload.update(extra)
    room = room_for_role(role)
    socketio.emit("notification_stream", payload, room=room)
    logger.debug(f" Notificação enviada para role={role} (room={room}): {mensagem}")


def emit_pending_queue_update():
    payload = {"timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S")}
    socketio.emit("pending_queue_changed", payload, room=room_for_role("Validador"))
    socketio.emit("pending_queue_changed", payload, room=room_for_role("Desenvolvedor"))

# ==========================================
# NOTIFICACOES
# ==========================================
def enviar_notificacao_operador(destinatario, mensagem, tipo="info"):
    """Envia notificação via Socket.IO + persiste na aba 'Notificacoes'."""
    if not destinatario:
        return

    emit_notification_to_user(destinatario, mensagem, tipo=tipo)

    try:
        ws = get_ws_forecast("Notificacoes")
        ws.append_row([
            gerar_id_unico(),
            datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            str(destinatario).strip().lower(),
            mensagem,
            "Nao_Lida",
        ], value_input_option="USER_ENTERED")
    except Exception as e:
        logger.error(f"Falha ao persistir notificação para {destinatario}: {e}")
