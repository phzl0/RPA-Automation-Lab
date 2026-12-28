import re

import pytest

from erp import acesso
from erp.app import create_app

SENHA = "senha-de-teste-1"
PRODUTO = {"sku": "A-1", "produto": "Cabo", "quantidade": "1", "preco": "10"}


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.delenv("ERP_RPA_TOKEN", raising=False)
    monkeypatch.delenv("FLASK_SECRET_KEY", raising=False)
    banco = str(tmp_path / "erp.sqlite3")
    return create_app({"TESTING": True, "DATABASE": banco}), banco


def entrar(cliente, senha=SENHA, repetir=SENHA):
    return cliente.post("/entrar", data={"senha": senha, "repetir": repetir})


def test_todas_as_rotas_pedem_login(ambiente):
    app, _ = ambiente
    cliente = app.test_client()
    conferidas = 0
    for regra in app.url_map.iter_rules():
        if regra.endpoint == "static" or regra.endpoint.startswith("acesso."):
            continue
        endereco = re.sub(r"<[^>]+>", "x", regra.rule)
        for metodo in regra.methods - {"HEAD", "OPTIONS"}:
            r = cliente.open(endereco, method=metodo)
            negado = r.status_code == 401 or (r.status_code == 302 and r.location == "/entrar")
            assert negado, (metodo, endereco, r.status_code)
            conferidas += 1
    assert conferidas > 20


def test_primeiro_acesso_cria_a_senha_uma_vez(ambiente):
    app, banco = ambiente
    dono = app.test_client()
    assert "Crie a senha" in dono.get("/entrar").get_data(as_text=True)
    assert "caracteres" in entrar(dono, "curta", "curta").get_data(as_text=True)
    assert "não são iguais" in entrar(dono, SENHA, "outra-senha-1").get_data(as_text=True)
    assert entrar(dono).status_code == 302
    assert dono.get("/adm").status_code == 200
    assert SENHA not in acesso.ler(banco, "senha")

    outro = app.test_client()
    assert "Senha incorreta" in entrar(outro, "senha-do-invasor").get_data(as_text=True)
    assert outro.get("/adm").status_code == 302
    assert acesso.criar_senha(banco, "senha-do-invasor") is False


def test_sair_e_redefinir_encerram_a_sessao(ambiente):
    app, banco = ambiente
    cliente = app.test_client()
    entrar(cliente)
    cliente.post("/sair")
    assert cliente.get("/adm").status_code == 302
    entrar(cliente)
    assert cliente.get("/adm").status_code == 200
    acesso.redefinir(banco)
    assert cliente.get("/adm").status_code == 302
    entrar(app.test_client(), "senha-nova-123", "senha-nova-123")
    assert cliente.get("/adm").status_code == 302, "a sessão antiga não volta a valer com a senha nova"


def test_muitas_senhas_erradas_bloqueiam_por_um_minuto(ambiente, monkeypatch):
    app, _ = ambiente
    entrar(app.test_client())
    cliente = app.test_client()
    for _ in range(acesso.TENTATIVAS_POR_MINUTO):
        entrar(cliente, "errada-errada")
    assert "Aguarde um minuto" in entrar(cliente).get_data(as_text=True)
    real = acesso.time.monotonic
    monkeypatch.setattr(acesso.time, "monotonic", lambda: real() + 61)
    assert entrar(cliente).status_code == 302


@pytest.mark.parametrize("cabecalhos", [
    {"Origin": "https://site-malicioso.example"},
    {"Origin": "http://localhost:9999"},
    {"Origin": "null"},
    {"Sec-Fetch-Site": "cross-site"},
    {"Sec-Fetch-Site": "same-site"},
])
def test_envio_de_outro_site_e_recusado_mesmo_com_login(ambiente, cabecalhos):
    app, _ = ambiente
    cliente = app.test_client()
    entrar(cliente)
    assert cliente.post("/estoque", data=PRODUTO, headers=cabecalhos).status_code == 403
    assert "A-1" not in cliente.get("/produtos").get_data(as_text=True)
    assert cliente.post("/estoque", data=PRODUTO, headers={"Origin": "http://localhost"}).status_code == 302
    assert "A-1" in cliente.get("/produtos").get_data(as_text=True)


def test_credencial_do_robo(ambiente, monkeypatch):
    app, banco = ambiente
    cliente = app.test_client()
    monkeypatch.setenv("ERP_DB_PATH", banco)
    assert cliente.get("/produtos", headers=acesso.cabecalhos_robo()).status_code == 200
    assert cliente.get("/produtos", headers={acesso.CABECALHO_ROBO: "chute"}).status_code == 302
    assert cliente.get("/produtos", headers={"X-RPA-Origin": "1"}).status_code == 302
    monkeypatch.setenv("ERP_RPA_TOKEN", "definida-no-ambiente")
    assert cliente.get("/produtos", headers=acesso.cabecalhos_robo()).status_code == 200


def test_chave_da_sessao_e_unica_por_instalacao(ambiente, tmp_path):
    app, banco = ambiente
    outro = create_app({"TESTING": True, "DATABASE": str(tmp_path / "outro.sqlite3")})
    assert app.config["SECRET_KEY"] != outro.config["SECRET_KEY"]
    assert create_app({"DATABASE": banco}).config["SECRET_KEY"] == app.config["SECRET_KEY"]
