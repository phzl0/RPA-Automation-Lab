"""Login do administrador, credencial do robô e bloqueio de envios vindos de outros sites.

A senha é criada no primeiro acesso. O banco guarda só o hash dela, a chave que assina
as sessões e a credencial do robô, para que nada disso precise estar no código.
Esqueceu a senha? python -m erp.acesso redefinir
"""
import hmac
import os
import secrets
import sqlite3
import sys
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

acesso = Blueprint("acesso", __name__)
CABECALHO_ROBO = "X-RPA-Token"
SENHA_MINIMA = 10
SENHA_MAXIMA = 128
TENTATIVAS_POR_MINUTO = 10


def caminho_banco():
    return os.getenv("ERP_DB_PATH", str(Path(__file__).resolve().parent.parent / "erp.sqlite3"))


def _conectar(db_path):
    db = sqlite3.connect(db_path, timeout=15)
    db.execute("CREATE TABLE IF NOT EXISTS acesso (nome TEXT PRIMARY KEY, valor TEXT NOT NULL)")
    return db


def ler(db_path, nome):
    with _conectar(db_path) as db:
        linha = db.execute("SELECT valor FROM acesso WHERE nome=?", (nome,)).fetchone()
    return linha[0] if linha else None


def segredo(db_path, nome):
    """Segredo aleatório criado na primeira vez e reaproveitado depois."""
    with _conectar(db_path) as db:
        db.execute("INSERT OR IGNORE INTO acesso VALUES (?,?)", (nome, secrets.token_urlsafe(32)))
    return ler(db_path, nome)


def criar_senha(db_path, senha):
    """Grava a primeira senha. Devolve False se outra pessoa já tiver criado."""
    with _conectar(db_path) as db:
        criada = db.execute("INSERT OR IGNORE INTO acesso VALUES ('senha',?)", (generate_password_hash(senha),))
        return criada.rowcount == 1


def redefinir(db_path):
    """Apaga a senha e derruba as sessões abertas; o próximo acesso cria outra."""
    with _conectar(db_path) as db:
        db.execute("DELETE FROM acesso WHERE nome IN ('senha','sessao')")


def cabecalhos_robo():
    """Identificação do robô. Em outro computador, defina ERP_RPA_TOKEN com o mesmo valor do ERP."""
    return {CABECALHO_ROBO: os.getenv("ERP_RPA_TOKEN") or segredo(caminho_banco(), "robo")}


def _credencial_robo_valida(db_path):
    recebida = request.headers.get(CABECALHO_ROBO, "")
    esperada = os.getenv("ERP_RPA_TOKEN") or segredo(db_path, "robo")
    return bool(recebida) and hmac.compare_digest(recebida.encode(), esperada.encode())


def _veio_de_outro_site():
    """Navegadores informam a origem em todo envio; ferramentas de terminal não têm sessão a proteger."""
    origem = request.headers.get("Origin")
    if origem is not None:
        return urlsplit(origem).netloc != request.host
    return request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none")


def _sessao_valida(db_path):
    atual = ler(db_path, "sessao")
    return bool(atual) and hmac.compare_digest(str(session.get("adm", "")).encode(), atual.encode())


def proteger(app):
    db_path = app.config["DATABASE"]
    app.config.update(SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or segredo(db_path, "chave_sessao"),
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=12))
    app.config.setdefault("EXIGIR_LOGIN", True)
    app.extensions["tentativas_login"] = []
    app.register_blueprint(acesso)

    @app.before_request
    def conferir_acesso():
        g.robo = _credencial_robo_valida(db_path)
        if request.method not in ("GET", "HEAD", "OPTIONS") and not g.robo and _veio_de_outro_site():
            abort(403, "Envio bloqueado: o pedido veio de outro site.")
        g.logado = _sessao_valida(db_path)
        livre = request.endpoint == "static" or request.blueprint == "acesso"
        if livre or g.robo or g.logado or not app.config["EXIGIR_LOGIN"]:
            return None
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({"error": "Sessão encerrada. Entre novamente em /entrar."}), 401
        return redirect(url_for("acesso.entrar"))


@acesso.route("/entrar", methods=["GET", "POST"])
def entrar():
    db_path = current_app.config["DATABASE"]
    if g.logado:
        return redirect(url_for("adm.dashboard"))
    primeira = ler(db_path, "senha") is None
    if request.method == "POST":
        erro = _primeira_senha(db_path) if primeira else _conferir_senha(db_path)
        if erro is None:
            session.clear()
            session.permanent = True
            session["adm"] = segredo(db_path, "sessao")
            return redirect(url_for("adm.dashboard"))
        flash(erro, "error")
    return render_template("entrar.html", primeira=primeira, minimo=SENHA_MINIMA, maximo=SENHA_MAXIMA)


def _primeira_senha(db_path):
    senha = request.form.get("senha", "")
    if not SENHA_MINIMA <= len(senha) <= SENHA_MAXIMA:
        return f"Use uma senha de {SENHA_MINIMA} a {SENHA_MAXIMA} caracteres."
    if senha != request.form.get("repetir", ""):
        return "As duas senhas não são iguais."
    return None if criar_senha(db_path, senha) else "A senha já foi criada. Entre com ela."


def _conferir_senha(db_path):
    tentativas, agora = current_app.extensions["tentativas_login"], time.monotonic()
    tentativas[:] = [t for t in tentativas if t > agora - 60]
    if len(tentativas) >= TENTATIVAS_POR_MINUTO:
        return "Muitas tentativas. Aguarde um minuto."
    if check_password_hash(ler(db_path, "senha"), request.form.get("senha", "")[:SENHA_MAXIMA + 1]):
        tentativas.clear()
        return None
    tentativas.append(agora)
    return "Senha incorreta."


@acesso.post("/sair")
def sair():
    session.clear()
    return redirect(url_for("acesso.entrar"))


if __name__ == "__main__":
    if sys.argv[1:] != ["redefinir"]:
        sys.exit("Uso: python -m erp.acesso redefinir")
    redefinir(caminho_banco())
    print("Senha apagada. Abra o painel para criar outra.")
