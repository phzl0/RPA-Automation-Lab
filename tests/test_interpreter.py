import json
import pytest
from rpa.interpreter import interpret

class Models:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = 0
    def generate_content(self, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return type("Response", (), {"text": json.dumps(self.response)})()

class Client:
    def __init__(self, models):
        self.models = models
    def close(self):
        pass

def test_valid_command():
    models = Models({"action": "criar_pedido", "data": {}})
    assert interpret("cadastrar pedido", client=Client(models))["action"] == "criar_pedido"

def test_greeting_not_executed():
    models = Models({"action": "consultar_estoque", "data": {}})
    reply = interpret("bom dia", client=Client(models))
    assert reply["kind"] == "chat"
    assert reply["action"] is None
    assert models.calls == 0  # saudação simples não vai à API

def test_malformed_json_shape():
    models = Models(["criar_pedido"])
    with pytest.raises(ValueError, match="Resposta inválida"):
        interpret("cadastrar pedido", client=Client(models))

def test_no_network_for_empty_command():
    with pytest.raises(ValueError, match="Digite"):
        interpret(" ")

def test_response_schema_and_empty_fields():
    enviado = {}
    class Espiao(Models):
        def generate_content(self, **kwargs):
            enviado.update(kwargs)
            return super().generate_content(**kwargs)
    resposta = {"kind": "rpa", "reply": "Ok", "action": "atualizar_pedido",
                "data": {"pedido_id": "P-1", "cliente": "", "produto": None, "cep": ""}}
    dados = interpret("limpe o CEP do P-1", client=Client(Espiao(resposta)))["data"]
    assert dados == {"pedido_id": "P-1", "cep": ""}  # vazio só apaga o CEP
    schema = enviado["config"].response_schema
    acoes = schema["properties"]["action"]["enum"] if isinstance(schema, dict) else schema.properties["action"].enum
    assert "excluir_pedido" in acoes and "limpar_banco" not in acoes

def test_empty_cep_is_ignored_when_creating():
    resposta = {"kind": "rpa", "reply": "Ok", "action": "criar_pedido", "data": {"cliente": "Ana", "cep": ""}}
    assert interpret("crie um pedido da Ana", client=Client(Models(resposta)))["data"] == {"cliente": "Ana"}
