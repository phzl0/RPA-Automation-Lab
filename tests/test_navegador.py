"""Login e robô em um navegador real. Pulado quando o Chromium do Playwright não está instalado."""
import threading
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from erp.adm import rows
from erp.app import create_app
from rpa import interactive, robot
from rpa.commands import validate_command


@pytest.fixture
def erp(tmp_path, monkeypatch):
    with sync_playwright() as p:
        if not Path(p.chromium.executable_path).exists():
            pytest.skip("Chromium do Playwright não instalado.")
    banco = str(tmp_path / "erp.sqlite3")
    monkeypatch.setenv("ERP_DB_PATH", banco)
    monkeypatch.delenv("ERP_RPA_TOKEN", raising=False)
    servidor = make_server("127.0.0.1", 0, create_app({"DATABASE": banco}), threaded=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    endereco = f"http://127.0.0.1:{servidor.server_port}"
    monkeypatch.setattr(interactive, "URL", endereco)
    monkeypatch.setattr(interactive, "ROOT", tmp_path)
    monkeypatch.setattr(robot, "ROOT", tmp_path)
    yield endereco, banco
    servidor.shutdown()
    servidor.server_close()


def test_pessoa_cria_senha_grava_e_sai(erp):
    endereco, banco = erp
    with sync_playwright() as p:
        navegador = p.chromium.launch()
        pagina = navegador.new_page()
        pagina.goto(endereco)
        pagina.get_by_label("Senha", exact=True).fill("senha-de-teste-1")
        pagina.get_by_label("Repita a senha").fill("senha-de-teste-1")
        pagina.get_by_role("button", name="Criar senha e entrar").click()
        pagina.wait_for_url("**/adm")
        pagina.goto(endereco + "/estoque")
        formulario = pagina.locator('form[action="/estoque"]')
        for campo, valor in {"sku": "A-1", "produto": "Cabo", "quantidade": "2", "preco": "10"}.items():
            formulario.locator(f'[name="{campo}"]').fill(valor)
        formulario.locator('button[type="submit"]').click()
        pagina.locator('tr[data-sku="A-1"]').wait_for()
        pagina.get_by_role("button", name="Sair").click()
        pagina.get_by_text("Entrar no painel").wait_for()
        navegador.close()
    assert [r["sku"] for r in rows(banco, "estoque")] == ["A-1"]


def test_robo_executa_com_login_ligado(erp, tmp_path):
    endereco, banco = erp
    for acao, dados in [
        ("criar_produto", {"sku": "R-1", "produto": "Mouse", "quantidade": "3", "preco": "50"}),
        ("definir_estoque", {"sku": "R-1", "quantidade": "7"}),
        ("excluir_produto", {"sku": "R-1"}),
    ]:
        interactive.run_command(validate_command({"action": acao, "data": dados}), headless=True)
        quantidades = [r["quantidade"] for r in rows(banco, "estoque")]
        assert quantidades == {"criar_produto": [3], "definir_estoque": [7], "excluir_produto": []}[acao]

    arquivo = tmp_path / "pedidos.csv"
    arquivo.write_text("pedido_id,cliente,produto,quantidade,valor_unitario,status\nP-1,Ana,Mouse,1,50,pendente\n", encoding="utf-8")
    assert robot.execute(arquivo, endereco, headless=True) == [("P-1", "sucesso", "Conferido na interface")]
