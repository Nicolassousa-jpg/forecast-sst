"""Login, logout, sessão, troca de senha e "esqueci minha senha"."""
import time

from flask import Blueprint, jsonify, request, session

import auth_sheet
from auth_sheet import ALLOWED_EMAIL_DOMAIN, listar_todos_cads, solicitar_reset_senha
from captcha import generate_captcha, verify_captcha
from rate_limit import check_rate_limit, register_attempt

from forecast_sst.extensions import logger
from forecast_sst.services.comum import _get_client_ip
from forecast_sst.services.usuarios import _usuarios_por_email

bp = Blueprint("auth", __name__)


# ==========================================
# APIs DE LOGIN E SESSAO
# ==========================================
@bp.route("/api/login", methods=["POST"])
def api_login():
    """
    Login com bcrypt via auth_sheet.
    Lookup de usuário por dict indexado (O(1)) em vez de scan linear.
    """
    data = request.json or {}
    email = (data.get("email") or "").strip().lower()
    senha = (data.get("senha") or "").strip()

    if not email or not senha:
        return jsonify({"success": False, "message": "E-mail e senha obrigatórios."}), 400

    # ?? O(1) lookup via dict indexado por e-mail ???????????????????????????????
    user_info = _usuarios_por_email().get(email)
    if not user_info:
        return jsonify({"success": False, "message": "E-mail ou senha incorretos."}), 401

    # Verifica bloqueio temporário
    try:
        if auth_sheet.is_blocked(email):
            seg = auth_sheet.get_block_remaining_seconds(email)
            minutos = max(1, seg // 60)
            logger.warning(f"Login bloqueado: {email} ({seg}s restantes)")
            return jsonify({
                "success": False,
                "blocked": True,
                "message": f"Conta temporariamente bloqueada. Tente novamente em {minutos} minuto(s).",
                "remaining_seconds": seg,
            }), 423
    except Exception as e:
        logger.error(f"Erro ao checar bloqueio de {email}: {e}")

    # Verifica senha
    try:
        senha_ok = auth_sheet.verify_password(email, senha)
    except Exception as e:
        logger.error(f"Erro ao verificar senha de {email}: {e}")
        return jsonify({
            "success": False,
            "message": "Erro ao verificar credenciais. Tente novamente."
        }), 500

    if not senha_ok:
        try:
            result = auth_sheet.register_failed_attempt(email)
            if result.get("bloqueado"):
                logger.warning(f"Conta bloqueada por excesso de tentativas: {email}")
                return jsonify({
                    "success": False,
                    "blocked": True,
                    "message": "Muitas tentativas. Conta bloqueada por 15 minutos.",
                }), 423
            tentativas_restantes = max(0, auth_sheet.MAX_TENTATIVAS - result.get("tentativas", 0))
        except Exception as e:
            logger.error(f"Erro ao registrar tentativa falha de {email}: {e}")
            tentativas_restantes = None

        msg = "E-mail ou senha incorretos."
        if tentativas_restantes is not None and tentativas_restantes <= 2:
            msg += f" ({tentativas_restantes} tentativa(s) restante(s) antes do bloqueio)"

        return jsonify({"success": False, "message": msg}), 401

    # Login OK -- reseta tentativas
    try:
        auth_sheet.reset_failed_attempts(email)
    except Exception as e:
        logger.error(f"Erro ao resetar tentativas de {email}: {e}")

    # Verifica se precisa trocar senha
    try:
        force_change = auth_sheet.must_change_password(email)
    except Exception as e:
        logger.error(f"Erro ao checar FORCAR_TROCA de {email}: {e}")
        force_change = False

    # Cria sessão
    session["user"] = user_info
    session["force_change_password"] = force_change

    logger.info(f"Login OK: {email} ({user_info.get('nivel')}) -- force_change={force_change}")

    return jsonify({
        "success": True,
        "user": user_info,
        "force_change_password": force_change,
    })

@bp.route("/api/auth/me", methods=["GET"])
def api_auth_me():
    user = session.get("user")
    if not user:
        return jsonify({"logged": False}), 401

    email = (user.get("email") or "").strip().lower()
    
    try:
        force_change = auth_sheet.must_change_password(email)
    except Exception as e:
        logger.error(f"Erro ao checar force_change de {email}: {e}")
        force_change = session.get("force_change_password", False)

    return jsonify({
        "logged": True,
        "user": user,
        "force_change_password": force_change,
    })


@bp.route("/api/auth/change-password", methods=["POST"])
def api_change_password():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "message": "Sessão expirada. Faça login novamente."}), 401

    email = (user.get("email") or "").strip().lower()
    if not email:
        return jsonify({"success": False, "message": "Sessão inválida."}), 401

    data = request.json or {}
    senha_atual = (data.get("senha_atual") or "").strip()
    senha_nova = (data.get("senha_nova") or "").strip()
    senha_confirmacao = (data.get("senha_confirmacao") or "").strip()

    if not senha_atual or not senha_nova or not senha_confirmacao:
        return jsonify({"success": False, "message": "Preencha todos os campos."}), 400

    if senha_nova != senha_confirmacao:
        return jsonify({"success": False, "message": "A confirmação não bate com a nova senha."}), 400

    if senha_atual == senha_nova:
        return jsonify({"success": False, "message": "A nova senha deve ser diferente da atual."}), 400

    try:
        if not auth_sheet.verify_password(email, senha_atual):
            logger.warning(f"Tentativa de troca de senha com senha atual errada: {email}")
            return jsonify({"success": False, "message": "Senha atual incorreta."}), 401
    except Exception as e:
        logger.error(f"Erro ao verificar senha atual de {email}: {e}")
        return jsonify({"success": False, "message": "Erro ao verificar senha atual."}), 500

    erros = auth_sheet.validar_senha_forte(senha_nova)
    if erros:
        return jsonify({"success": False, "message": erros[0], "errors": erros}), 400

    try:
        if auth_sheet.is_password_in_history(email, senha_nova):
            return jsonify({
                "success": False,
                "message": "Não use uma das suas últimas 3 senhas. Escolha uma nova."
            }), 400
    except Exception as e:
        logger.error(f"Erro ao checar histórico de {email}: {e}")

    try:
        ok = auth_sheet.update_password(email, senha_nova)
        if not ok:
            return jsonify({"success": False, "message": "Não foi possível atualizar a senha. Tente novamente."}), 500
    except Exception as e:
        logger.error(f"Erro ao atualizar senha de {email}: {e}")
        return jsonify({"success": False, "message": "Erro ao salvar nova senha. Tente novamente."}), 500

    session["force_change_password"] = False
    logger.info(f"Senha alterada com sucesso: {email}")

    return jsonify({"success": True, "message": "Senha alterada com sucesso!"})

@bp.route("/api/session", methods=["GET"])
def api_session():
    if "user" in session:
        return jsonify({"logged_in": True, "user": session["user"]})
    return jsonify({"logged_in": False})


@bp.route("/api/logout", methods=["POST"])
def api_logout():
    user_email = session.get("user", {}).get("email", "desconhecido")
    session.pop("user", None)
    logger.info(f"Logout: {user_email}")
    return jsonify({"success": True})

# ============================================================================
# Y?. ESQUECI MINHA SENHA -- Endpoint 1: lista CADs
# ============================================================================

@bp.route("/api/auth/cads-list", methods=["GET"])
def api_auth_cads_list():
    try:
        cads = listar_todos_cads()
        return jsonify({"success": True, "cads": cads, "total": len(cads)}), 200
    except Exception as e:
        print(f"[api_auth_cads_list] erro: {e}")
        return jsonify({"success": False, "message": "Não foi possível carregar a lista de CADs.", "cads": []}), 500


# ============================================================================
# Y?. ESQUECI MINHA SENHA -- Endpoint 2: gera CAPTCHA matemático
# ============================================================================

@bp.route("/api/auth/captcha", methods=["GET"])
def api_auth_captcha():
    ip = _get_client_ip()

    ok, info = check_rate_limit(key=f"captcha_gen:{ip}", max_attempts=20, window_seconds=300)
    if not ok:
        return jsonify({"success": False, "message": "Muitas requisições. Aguarde um instante."}), 429

    register_attempt(f"captcha_gen:{ip}")

    try:
        captcha = generate_captcha()
        return jsonify({"success": True, "id": captcha["id"], "question": captcha["question"]}), 200
    except Exception as e:
        print(f"[api_auth_captcha] erro: {e}")
        return jsonify({"success": False, "message": "Não foi possível gerar o desafio."}), 500


# ============================================================================
# Y?. ESQUECI MINHA SENHA -- Endpoint 3: processa solicitação de reset
# ============================================================================

@bp.route("/api/auth/forgot-password", methods=["POST"])
def api_auth_forgot_password():
    t_inicio = time.time()
    DELAY_TOTAL = 0.8

    ip = _get_client_ip()
    user_agent = request.headers.get("User-Agent", "")[:300]

    MSG_GENERICA = (
        "Sua solicitação foi processada. Entre com a senha padrão e, "
        "em seguida, você criará sua nova senha pessoal de forma segura."
    )

    def _responder_generico(http_code=200, extra=None):
        elapsed = time.time() - t_inicio
        if elapsed < DELAY_TOTAL:
            time.sleep(DELAY_TOTAL - elapsed)
        body = {"success": True, "message": MSG_GENERICA}
        if extra:
            body.update(extra)
        return jsonify(body), http_code

    try:
        data = request.get_json(silent=True) or {}
    except Exception:
        data = {}

    email = (data.get("email") or "").strip().lower()
    captcha_id = (data.get("captcha_id") or "").strip()
    captcha_answer = data.get("captcha_answer", "")
    nome_digitado = (data.get("nome") or "").strip()
    cads_marcados = data.get("cads") or []
    if not isinstance(cads_marcados, list):
        cads_marcados = []

    ok_ip, info_ip = check_rate_limit(key=f"forgot_pwd_ip:{ip}", max_attempts=5, window_seconds=900)
    if not ok_ip:
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email or "(não informado)", ip, user_agent,
                                 resultado="BLOQUEADO_RATE_LIMIT_IP",
                                 detalhes=f"retry_in={info_ip['retry_in']}s")
        except Exception:
            pass
        return _responder_generico()

    register_attempt(f"forgot_pwd_ip:{ip}")

    if not email or not captcha_id or captcha_answer == "":
        return _responder_generico()

    if not email.endswith(ALLOWED_EMAIL_DOMAIN):
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="BLOQUEADO_DOMINIO",
                                 detalhes=f"domínio fora de {ALLOWED_EMAIL_DOMAIN}")
        except Exception:
            pass
        return _responder_generico()

    captcha_ok = verify_captcha(captcha_id, captcha_answer)
    if not captcha_ok:
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="BLOQUEADO_CAPTCHA",
                                 detalhes="CAPTCHA inválido ou expirado")
        except Exception:
            pass
        return _responder_generico()

    ok_email, info_email = check_rate_limit(key=f"forgot_pwd_email:{email}", max_attempts=1, window_seconds=900)
    if not ok_email:
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="BLOQUEADO_RATE_LIMIT_EMAIL",
                                 detalhes=f"retry_in={info_email['retry_in']}s")
        except Exception:
            pass
        return _responder_generico()

    register_attempt(f"forgot_pwd_email:{email}")

    try:
        sucesso, codigo = solicitar_reset_senha(
            email=email,
            nome_digitado=nome_digitado,
            cads_marcados=cads_marcados,
            ip=ip,
            user_agent=user_agent,
        )
        return _responder_generico()
    except Exception as e:
        print(f"[api_auth_forgot_password] erro inesperado: {e}")
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="ERRO_INTERNO",
                                 detalhes=f"exceção: {str(e)[:200]}")
        except Exception:
            pass
        return _responder_generico()
