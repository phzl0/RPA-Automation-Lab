"""Gemini responde conversas e propõe ações; nunca executa RPA."""
import json
import os
import time
from pathlib import Path
from dotenv import load_dotenv
from rpa.commands import FIELDS

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
# Formato obrigatório da resposta. Os campos são opcionais: o validador confere o que falta.
CAMPOS = sorted({campo for campos in FIELDS.values() for campo in campos})
SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "kind": {"type": "STRING", "enum": ["chat", "rpa"]},
        "reply": {"type": "STRING"},
        "action": {"type": "STRING", "enum": list(FIELDS), "nullable": True},
        "data": {"type": "OBJECT", "properties": {campo: {"type": "STRING", "nullable": True} for campo in CAMPOS}},
    },
    "required": ["kind", "reply", "action", "data"],
}
SYSTEM = """Você é um assistente conversacional amigável em português brasileiro.
Responda perguntas gerais normalmente. Quando o usuário desejar uma ação no ERP, retorne uma proposta estruturada.
Responda SEMPRE JSON com as chaves kind, reply, action, data.
Para conversa normal: {"kind":"chat","reply":"sua resposta natural","action":null,"data":{}}.
Para operações ERP: {"kind":"rpa","reply":"mensagem breve e acolhedora","action":"criar_pedido","data":{}}.
Ações permitidas: criar_pedido, atualizar_pedido, excluir_pedido, criar_produto, atualizar_produto, excluir_produto, definir_estoque, consultar_estoque, listar_pedidos, listar_produtos, resumo_erp.
criar_pedido: pedido_id, cliente, produto, quantidade, valor_unitario, status, cep.
atualizar_pedido: pedido_id e APENAS os campos que o usuário quer alterar; cep vazio significa limpar para NULL.
criar_produto: sku, produto, quantidade, preco.\natualizar_produto: sku e apenas os campos a alterar: produto, quantidade, preco.\nexcluir_pedido: referência fornecida pelo usuário no campo referencia (ex.: "teste 10" pode ser nome do cliente); use pedido_id SOMENTE quando o usuário indicar explicitamente um ID. Não transforme nome de cliente em ID. O sistema pesquisará registros no banco e solicitará seleção/confirmação.\nexcluir_produto: sku, somente um registro explícito.\nlistar_pedidos/listar_produtos/resumo_erp: data vazio.
definir_estoque: sku, quantidade ABSOLUTA.
consultar_estoque: sku.
Nunca invente IDs, clientes, produtos, preços, quantidades ou CEPs. Não afirme que encontrou registros sem resultado de ferramenta de consulta. Omita dados não informados.\nSe faltar dado obrigatório para criar, peça apenas o que falta. Nunca crie valores fictícios para contornar validação.\nQuando pedido for amplo (como apagar todos), responda como chat e explique que exclusão em massa não é autorizada.
Não trate saudações ou perguntas comuns como comandos ERP. Não inclua markdown, ações executadas ou confirmação falsa.
"""
def configured_model():
    return os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"

def interpret(message, *, history=None, client=None, sleep=time.sleep):
    if not isinstance(message, str) or not message.strip():
        raise ValueError("Digite uma mensagem.")
    if len(message) > 4000:
        raise ValueError("Mensagem muito longa.")
    normalized = " ".join(message.casefold().strip().strip("!?.").split())
    if normalized in ("oi", "olá", "ola", "bom dia", "boa tarde", "boa noite", "opa", "e aí", "e ai"):
        return {"kind": "chat", "reply": "Olá! Como posso ajudar? Posso conversar normalmente ou ajudar com pedidos e estoque do ERP.", "action": None, "data": {}}
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if client is None and (not key or key == "coloque_sua_chave_aqui"):
        raise ValueError("Configure GEMINI_API_KEY no .env.")
    from google import genai
    from google.genai import types
    if client is None:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=15000, retry_options=types.HttpRetryOptions(attempts=1)))
    contents = []
    for entry in (history or [])[-10:]:
        if entry.get("role") in ("user", "model") and isinstance(entry.get("text"), str):
            contents.append(types.Content(role=entry["role"], parts=[types.Part.from_text(text=entry["text"][:2000])]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
    try:
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=configured_model(), contents=contents,
                    config=types.GenerateContentConfig(system_instruction=SYSTEM, response_mime_type="application/json", response_schema=SCHEMA, temperature=0.2),
                )
                break
            except Exception as exc:
                status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                try: status = int(status)
                except (ValueError, TypeError): status = None
                if status in (429, 500, 502, 503, 504) and attempt == 0:
                    sleep(1)
                    continue
                if status == 404:
                    raise RuntimeError(f"Modelo {configured_model()} indisponível. Execute python -m rpa.diagnostico.") from exc
                if status in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"Gemini indisponível (HTTP {status}); tente novamente depois.") from exc
                if status in (401, 403):
                    raise RuntimeError(f"Gemini recusou chave ou permissão (HTTP {status}).") from exc
                if "timeout" in type(exc).__name__.lower():
                    raise RuntimeError("Tempo limite de conexão com Gemini.") from exc
                raise
    finally:
        if hasattr(client, "close"):
            client.close()
    try:
        result = json.loads(response.text)
    except (TypeError, ValueError) as exc:
        raise ValueError("Resposta do Gemini não é JSON válido.") from exc
    if not isinstance(result, dict):
        raise ValueError("Resposta inválida do Gemini.")
    # Compatibilidade com respostas de testes/versões anteriores.
    if "kind" not in result:
        result["kind"] = "rpa" if result.get("action") in FIELDS else "chat"
    if result["kind"] == "chat":
        result["action"] = None
        result["data"] = {}
    if result["kind"] == "rpa" and result.get("action") not in FIELDS:
        raise ValueError("Ação de ERP não permitida.")
    if result["kind"] not in ("chat", "rpa"):
        raise ValueError("Tipo de resposta inválido.")
    result.setdefault("reply", "")
    if not isinstance(result.get("data") or {}, dict):
        raise ValueError("Dados inválidos na resposta do Gemini.")
    # Só o CEP vazio tem significado (limpar o campo); nos outros, vazio é "não informado".
    result["data"] = {campo: valor for campo, valor in (result.get("data") or {}).items()
                      if valor is not None and (valor != "" or (campo, result["action"]) == ("cep", "atualizar_pedido"))}
    return result
