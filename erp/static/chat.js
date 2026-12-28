// Chat do painel: a IA propõe, a pessoa confere e o robô executa.
let active = null;
const $ = id => document.getElementById(id);
const chat = $('chat'), conversations = $('conversations'), input = $('input'), send = $('send');
const ACOES = {
  criar_pedido: 'Criar pedido', atualizar_pedido: 'Atualizar pedido', excluir_pedido: 'Excluir pedido',
  criar_produto: 'Criar produto', atualizar_produto: 'Atualizar produto', excluir_produto: 'Excluir produto',
  definir_estoque: 'Definir estoque', consultar_estoque: 'Consultar estoque'
};
const CAMPOS = {
  pedido_id: 'ID do pedido', cliente: 'Cliente', produto: 'Produto', quantidade: 'Quantidade', valor_unitario: 'Valor unitário',
  status: 'Status', cep: 'CEP', sku: 'SKU', preco: 'Preço', referencia: 'Busca', limpar_cep: 'Limpar CEP',
  pedidos: 'Pedidos', produtos: 'Produtos', valor_pedidos: 'Valor dos pedidos'
};
const STATUS = {pendente: 'Pendente', processando: 'Processando', concluido: 'Concluído'};
const SUGESTOES = ['Resuma o ERP', 'Liste os pedidos', 'Liste os produtos'];
const reais = new Intl.NumberFormat('pt-BR', {style: 'currency', currency: 'BRL'});

function el(tag, classe, ...filhos) {
  const no = document.createElement(tag);
  if (classe) no.className = classe;
  no.append(...filhos);
  return no;
}
function valor(campo, v) {
  if (v === null || v === undefined || v === '') return '—';
  if (['valor_unitario', 'preco', 'valor_pedidos'].includes(campo) && !isNaN(v)) return reais.format(v);
  if (campo === 'status') return STATUS[v] || v;
  return typeof v === 'boolean' ? (v ? 'Sim' : 'Não') : String(v);
}
const nome = campo => CAMPOS[campo] || campo;
// O servidor manda os campos em ordem alfabética; aqui valem a ordem de CAMPOS e, depois, os desconhecidos.
const emOrdem = objeto => [...Object.keys(CAMPOS).filter(c => c in objeto), ...Object.keys(objeto).filter(c => !(c in CAMPOS))];
function dados(objeto) {
  const lista = el('dl', 'dados');
  for (const campo of emOrdem(objeto)) lista.append(el('dt', '', nome(campo)), el('dd', '', valor(campo, objeto[campo])));
  return lista;
}
function tabela(linhas) {
  if (!linhas.length) return el('p', 'muted', 'Nenhum registro encontrado.');
  const campos = emOrdem(linhas[0]), corpo = el('tbody');
  for (const linha of linhas) {
    const tr = el('tr');
    for (const c of campos) { const td = el('td', '', valor(c, linha[c])); td.dataset.l = nome(c); tr.append(td); }
    corpo.append(tr);
  }
  return el('div', 'table-wrap', el('table', 'cartoes', el('thead', '', el('tr', '', ...campos.map(c => el('th', '', nome(c))))), corpo));
}
function mostrar(no) { chat.append(no); chat.scrollTop = chat.scrollHeight; }

async function api(url, options) {
  const r = await fetch(url, options);
  if (r.status === 401) { location.href = '/entrar'; throw Error('Entre novamente.'); }
  const d = await r.json();
  if (!r.ok) throw Error(d.error || 'Erro HTTP ' + r.status);
  return d;
}
const post = (url, corpo) => api(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(corpo)});

function bubble(quem, texto) {
  const tipo = {'Você': 'user', RPA: 'rpa', Sistema: 'erro'}[quem] || '';
  const corpo = el('div', 'texto', texto);
  mostrar(el('div', 'bubble ' + tipo, el('div', 'meta', quem === 'RPA' ? 'Robô' : quem), corpo));
  return corpo;
}
function boasVindas() {
  bubble('IA', 'Como posso ajudar na administração do ERP?');
  mostrar(el('div', 'sugestoes', ...SUGESTOES.map(t => {
    const b = el('button', '', t); b.type = 'button';
    b.onclick = () => { if (send.disabled) return; input.value = t; $('form').requestSubmit(); };
    return b;
  })));
}
async function refresh() {
  const list = await api('/api/conversations');
  conversations.replaceChildren(...list.map(c => {
    const b = el('button', 'conv' + (c.id === active ? ' active' : ''), c.title);
    b.title = c.title;
    if (c.id === active) b.setAttribute('aria-current', 'true');
    b.onclick = () => { if (!send.disabled) load(c.id).catch(falha); };
    return b;
  }));
}
async function load(id) {
  const messages = await api('/api/conversations/' + encodeURIComponent(id) + '/messages');
  active = id;
  chat.replaceChildren();
  messages.forEach(m => bubble({user: 'Você', system: 'RPA'}[m.role] || 'IA', m.role === 'system' ? m.text.replace(/^RPA: /, '') : m.text));
  if (!messages.length) boasVindas();
  await refresh();
}
const create = async () => load((await api('/api/conversations', {method: 'POST'})).id);
const falha = erro => bubble('Sistema', erro.message);

const modal = $('modal'), confirmar = $('modal-confirm');
$('modal-cancel').onclick = () => modal.close();
modal.addEventListener('click', e => { if (e.target === modal) modal.close(); });
function openModal({title, description, orders, details, confirmText, perigo, onConfirm}) {
  $('modal-title').textContent = title;
  $('modal-description').textContent = description;
  let chosen = orders?.length === 1 ? orders[0] : null;
  const conteudo = $('modal-content');
  conteudo.replaceChildren();
  if (orders) {
    conteudo.append(el('div', 'orders', ...orders.map(order => {
      const radio = el('input'); radio.type = 'radio'; radio.name = 'selectedOrder'; radio.checked = order === chosen;
      radio.onchange = () => { chosen = order; confirmar.disabled = false; };
      return el('label', 'order', radio, dados(order));
    })));
  } else if (details) conteudo.append(dados(details));
  confirmar.textContent = confirmText;
  confirmar.className = 'btn' + (perigo ? ' danger' : ' robo');
  confirmar.disabled = Boolean(orders && !chosen);
  confirmar.onclick = () => { modal.close(); onConfirm(chosen); };
  modal.showModal();
  $('modal-cancel').focus();
}

async function executeCommand(command, id, selectedOrder = null) {
  const andamento = bubble('IA', 'O robô está trabalhando no ERP…');
  try {
    const r = await post('/api/rpa/execute', {conversation_id: id, command, selected_order: selectedOrder,
      confirm: command.action === 'consultar_estoque' ? null : 'SIM'});
    if (active === id) bubble('RPA', r.result);
    await refresh();
  } catch (err) { bubble('Sistema', 'Execução não realizada: ' + err.message); }
  finally { andamento.parentElement.remove(); }
}
async function reviewCommand(command, id) {
  if (command.action === 'excluir_pedido') {
    try {
      const found = await post('/api/orders/resolve', {command});
      const options = found.status === 'resolved' ? [found.order] : found.candidates || [];
      if (!options.length) return void bubble('IA', found.status === 'missing' ? 'Informe o ID ou nome do cliente para pesquisar o pedido.' : 'Nenhum pedido encontrado para a referência informada. Nada foi excluído.');
      const um = options.length === 1;
      openModal({title: um ? 'Excluir este pedido?' : 'Qual pedido deseja excluir?', perigo: true, orders: options, confirmText: 'Excluir pedido',
        description: um ? 'Confira os dados. A exclusão não pode ser desfeita.' : 'Encontrei ' + options.length + ' pedidos. Escolha um; a exclusão não pode ser desfeita.',
        onConfirm: selected => executeCommand(command, id, selected)});
    } catch (err) { bubble('Sistema', 'Falha ao localizar pedido: ' + err.message); }
    return;
  }
  if (command.action === 'consultar_estoque') return executeCommand(command, id);
  openModal({title: ACOES[command.action] + '?', description: 'Confira o que a IA entendeu. O robô vai gravar estes dados no ERP.', perigo: command.action.startsWith('excluir'),
    details: command.data, confirmText: ACOES[command.action], onConfirm: () => executeCommand(command, id)});
}
function actionCard(command, id) {
  const box = el('div', 'action', el('h3', '', ACOES[command.action] || command.action), dados(command.data));
  const botao = (texto) => { const b = el('button', 'btn robo', texto); b.type = 'button'; b.onclick = () => reviewCommand(command, id); return b; };
  if (command.ready) {
    box.append(botao(command.action === 'excluir_pedido' ? 'Localizar e conferir' : command.action === 'consultar_estoque' ? 'Consultar estoque' : 'Conferir e executar'));
  } else {
    box.append(el('p', '', 'Falta informar: ' + command.missing.map(nome).join(', ') + '. Escreva na conversa para completar.'));
    if (command.action === 'excluir_pedido') {
      const campo = el('input'); campo.placeholder = 'ID ou nome do cliente'; campo.setAttribute('aria-label', 'ID ou nome do cliente');
      campo.oninput = () => { command.data.referencia = campo.value; };
      box.append(campo, botao('Pesquisar pedido'));
    }
  }
  mostrar(box);
}

$('new').onclick = () => { if (!send.disabled) create().catch(falha); };
$('del').onclick = () => {
  if (!active || send.disabled) return;
  openModal({title: 'Excluir esta conversa?', description: 'O histórico será apagado. Os pedidos do ERP continuam como estão.', confirmText: 'Excluir conversa', perigo: true,
    onConfirm: async () => { try { await api('/api/conversations/' + encodeURIComponent(active), {method: 'DELETE'}); active = null; await create(); } catch (e) { falha(e); } }});
};
input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!send.disabled) $('form').requestSubmit(); } });
$('form').onsubmit = async e => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text || send.disabled) return;
  send.disabled = true;
  input.value = '';
  chat.querySelector('.sugestoes')?.remove();
  bubble('Você', text);
  const pending = bubble('IA', 'Interpretando o pedido…');
  try {
    const d = await post('/api/chat', {message: text, conversation_id: active});
    active = d.conversation_id;
    pending.textContent = d.reply || 'Pedido interpretado.';
    if (d.result !== undefined) mostrar(Array.isArray(d.result) ? tabela(d.result) : dados(d.result));
    if (d.command && ACOES[d.command.action]) actionCard(d.command, active);
    await refresh();
  } catch (err) {
    pending.parentElement.remove();
    bubble('Sistema', err.message);
    input.value = text;
  } finally { send.disabled = false; input.focus(); }
};
(async () => {
  try {
    const all = await api('/api/conversations');
    await (all.length ? load(all[0].id) : create());
  } catch (err) { bubble('Sistema', 'Não foi possível carregar o histórico: ' + err.message); }
})();
