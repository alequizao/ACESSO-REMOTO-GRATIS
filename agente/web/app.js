// Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao)
'use strict';
var VERSAO = '1.5.4';
var $ = function (id) { return document.getElementById(id); };
var estado = null, arrastando = null, arrastandoArq = 0, enviandoArq = {}, falhas = 0, codigoEditado = false, recarregando = false, avisouAtualizando = '';

function toast(txt, tipo) {
  var t = document.createElement('div');
  t.className = 'toast ' + (tipo || '');
  t.textContent = txt;
  $('toasts').appendChild(t);
  setTimeout(function () { t.remove(); }, 2600);
}

function marcar(btn, ok) {
  btn.classList.remove('feito', 'falhou');
  btn.classList.add(ok ? 'feito' : 'falhou');
  setTimeout(function () { btn.classList.remove('feito', 'falhou'); }, 1600);
}

function api(caminho, corpo) {
  var op = corpo === undefined ? { cache: 'no-store' }
    : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(corpo) };
  return fetch('/api/' + caminho, op).then(function (r) {
    return r.json().then(function (d) {
      if (!r.ok) throw new Error(d.erro || ('erro ' + r.status));
      return d;
    });
  });
}

function acao(btn, caminho, corpo, msgOk) {
  btn.disabled = true;
  return api(caminho, corpo).then(function (d) {
    marcar(btn, true); toast(msgOk, 'ok'); desenhar(d); return d;
  }).catch(function (e) {
    marcar(btn, false); toast('Não deu: ' + e.message, 'erro');
  }).finally(function () { btn.disabled = false; });
}

function nomeDe(id) {
  if (!estado) return id;
  if (id === estado.meu.id) return estado.meu.nome;
  for (var i = 0; i < estado.pcs.length; i++) if (estado.pcs[i].id === id) return estado.pcs[i].nome;
  return id;
}
function online(id) {
  if (id === estado.meu.id) return true;
  return estado.pcs.some(function (p) { return p.id === id && p.online; });
}

function desenhar(e) {
  if (!e || !e.meu) return;
  if (e.versao && e.versao !== VERSAO) { // agente atualizou: avisa e recarrega a tela sozinha
    if (!recarregando) {
      recarregando = true;
      toast('Atualizado para a versão ' + e.versao + ' ✓ Recarregando…', 'ok');
      setTimeout(function () { location.reload(); }, 1500);
    }
    return;
  }
  if (e.atualizando && avisouAtualizando !== e.atualizando) {
    avisouAtualizando = e.atualizando;
    toast('Baixando a versão ' + e.atualizando + '… o programa reinicia sozinho.', 'ok');
  }
  desenharProgresso(e);
  estado = e;
  $('meu-nome').textContent = 'Este PC: ' + e.meu.nome + (e.meu.ip ? ' · ' + e.meu.ip : '') + ' ';
  var ed = document.createElement('button'); ed.type = 'button'; ed.className = 'btn mini lapis';
  ed.textContent = '✎ Renomear'; ed.title = 'Trocar o nome deste PC (todos os PCs passam a ver o nome novo)';
  ed.onclick = function () { renomear(e.meu, ed, true); };
  $('meu-nome').appendChild(ed);
  $('versao').textContent = e.versao;
  $('estado-codigo').textContent = e.tem_codigo ? 'Código gravado neste PC.' : 'Nenhum código ainda: escolha um e salve.';
  $('estado-codigo').className = 'estado-codigo' + (e.tem_codigo ? ' ok' : '');
  $('aviso-curto').hidden = !e.aviso_curto;
  var lig = $('ligar');
  lig.textContent = e.ligado ? 'Ligado' : 'Desligado';
  lig.className = 'btn' + (e.ligado ? ' ligado' : '');
  lig.setAttribute('aria-pressed', e.ligado ? 'true' : 'false');
  var tm = $('tg-mouse'), me = !!e.mouse_entre;
  tm.textContent = me ? 'Desativar mouse entre máquinas' : 'Ativar mouse entre máquinas';
  tm.className = 'btn mini' + (me ? ' ligado' : '');
  tm.setAttribute('aria-pressed', me ? 'true' : 'false');
  $('sit-mouse').textContent = me ? 'Mouse entre máquinas ativado: leve o ponteiro até a borda da tela para passar ao PC do lado.'
    : 'Mouse entre máquinas desativado: o mouse e o teclado ficam só neste PC.';
  var on = e.pcs.filter(function (p) { return p.online; }).length;
  var sit;
  if (!e.tem_codigo) sit = 'Salve um código para começar.';
  else if (!e.ligado) sit = 'Desligado pela bandeja: o mouse fica só neste PC.';
  else if (e.remoto_por) sit = 'Controlado à distância por ' + e.remoto_por + '.';
  else if (e.vendo && e.vendo.length) sit = 'Controlando à distância: ' + e.vendo.join(', ') + '.';
  else if (e.controlado_por) sit = 'Sendo controlado por ' + nomeDe(e.controlado_por) + '.';
  else if (e.controlando) sit = 'Controlando ' + nomeDe(e.controlando) + '.';
  else sit = on ? ('Pronto: ' + on + (on === 1 ? ' PC conectado.' : ' PCs conectados.')) : 'Procurando os outros PCs…';
  $('sit').textContent = sit;
  $('aviso').hidden = !e.aviso; $('aviso').textContent = e.aviso || '';
  $('publica').hidden = !e.rede_publica;

  var ul = $('pcs'); ul.innerHTML = '';
  e.pcs.forEach(function (p) {
    var li = document.createElement('li');
    var b = document.createElement('span'); b.className = 'bola' + (p.online ? ' on' : '');
    var n = document.createElement('span'); n.className = 'nome'; n.textContent = p.nome;
    var onde = p.online && p.via === 'ponte' ? 'pela internet' : p.ip;
    if (onde) { var ip = document.createElement('small'); ip.className = 'ip'; ip.textContent = onde;
      if (p.via === 'ponte') ip.title = 'Em outra rede: ligado pela ponte em alequizao.com (cifrado de PC a PC)';
      n.appendChild(ip); }
    var ed = document.createElement('button'); ed.type = 'button'; ed.className = 'btn mini lapis';
    ed.textContent = '✎'; ed.title = 'Renomear ' + p.nome; ed.setAttribute('aria-label', 'Renomear ' + p.nome);
    ed.onclick = function () { renomear(p, ed, false); };
    var l = document.createElement('span'); l.className = 'lat';
    l.textContent = p.online ? (p.latencia_ms != null ? p.latencia_ms.toFixed(1).replace('.', ',') + ' ms' : 'online') : 'offline';
    li.append(b, n, ed, l);
    if (p.online && p.compartilha) {
      var pa = document.createElement('button'); pa.type = 'button'; pa.className = 'btn mini';
      pa.textContent = '📁 Pasta'; pa.setAttribute('aria-label', 'Abrir a pasta compartilhada com ' + p.nome);
      pa.title = 'Abrir a pasta "' + (p.pasta || p.nome) + '": o que você puser nela aparece sozinho em ' + p.nome +
        '. Dica: arraste arquivos aqui em cima para mandar.';
      pa.onclick = function () { acao(pa, 'abrir_pasta', { id: p.id }, 'Abrindo a pasta de ' + p.nome + '…'); };
      li.appendChild(pa);
      soltarArquivos(li, p);
    } else if (p.online) {
      li.title = p.nome + ' ainda não tem a versão que troca arquivos (atualiza sozinho em instantes).';
    }
    if (p.online) {
      var c = document.createElement('button');
      c.type = 'button'; c.className = 'btn mini' + (p.vendo ? ' ligado' : '');
      c.textContent = p.vendo ? 'Controlando' : 'Controlar';
      c.title = 'Ver a tela de ' + p.nome + ' e usar o mouse e o teclado nela';
      c.setAttribute('aria-label', 'Controlar ' + p.nome);
      c.onclick = function () { controlar(p, c); };
      li.appendChild(c);
    }
    ul.appendChild(li);
  });
  $('sem-pcs').hidden = e.pcs.length > 0;
  if (!arrastando) desenharFileira();
  desenharCompartilha(e);
}

// ---------------------------------------------------------------- arquivos e área de transferência (1.4.0)
function tamanho(n) {
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(0) + ' KB';
  if (n < 1073741824) return (n / 1048576).toFixed(1).replace('.', ',') + ' MB';
  return (n / 1073741824).toFixed(2).replace('.', ',') + ' GB';
}

function soltarArquivos(li, p) {
  li.addEventListener('dragenter', function (ev) {
    if (!temArquivos(ev)) return; ev.preventDefault(); arrastandoArq++; li.classList.add('soltar');
  });
  li.addEventListener('dragover', function (ev) {
    if (!temArquivos(ev)) return; ev.preventDefault(); ev.dataTransfer.dropEffect = 'copy'; li.classList.add('soltar');
  });
  li.addEventListener('dragleave', function () { li.classList.remove('soltar'); arrastandoArq = Math.max(0, arrastandoArq - 1); });
  li.addEventListener('drop', function (ev) {
    if (!temArquivos(ev)) return;
    ev.preventDefault(); li.classList.remove('soltar'); arrastandoArq = 0;
    var fs = ev.dataTransfer.files;
    if (!fs || !fs.length) { toast('Arraste arquivos (pastas inteiras: use o botão 📁 Pasta).', 'erro'); return; }
    for (var i = 0; i < fs.length; i++) enviarArquivo(p, fs[i]);
  });
}
function temArquivos(ev) {
  var t = ev.dataTransfer && ev.dataTransfer.types;
  return !!t && Array.prototype.indexOf.call(t, 'Files') >= 0;
}

function enviarArquivo(p, f) {
  var chave = p.id + ':' + f.name + ':' + Date.now();
  enviandoArq[chave] = { pc: p.nome, arquivo: f.name, feito: 0, tam: f.size, dir: 'env' };
  var x = new XMLHttpRequest();
  x.open('POST', '/api/enviar?id=' + encodeURIComponent(p.id) + '&nome=' + encodeURIComponent(f.name));
  x.setRequestHeader('Content-Type', 'application/octet-stream');
  x.upload.onprogress = function (ev) { if (enviandoArq[chave]) enviandoArq[chave].feito = ev.loaded; desenharCompartilha(estado); };
  x.onload = function () {
    delete enviandoArq[chave];
    var d = {}; try { d = JSON.parse(x.responseText); } catch (e) {}
    if (x.status === 200) toast('Mandando ' + (d.arquivo || f.name) + ' para ' + p.nome + '…', 'ok');
    else toast('Não deu para mandar ' + f.name + ': ' + (d.erro || ('erro ' + x.status)), 'erro');
    desenharCompartilha(estado);
  };
  x.onerror = function () { delete enviandoArq[chave]; toast('Não deu para mandar ' + f.name + '.', 'erro'); desenharCompartilha(estado); };
  x.send(f);
  desenharCompartilha(estado);
}

var ultimoRecente = null;
function textoRecente(r) {
  if (r.dir === 'apaga') return '🗑 Apagado em ' + r.pc + ' (foi para a Lixeira): ' + r.arquivo;
  if (r.dir === 'move') return '↪ Movido/renomeado em ' + r.pc + ': ' + r.arquivo;
  return (r.dir === 'rec' ? '✓ Chegou de ' + r.pc : '✓ Enviado para ' + r.pc) + ': ' + r.arquivo + ' (' + tamanho(r.tam) + ')';
}
function desenharCompartilha(e) {
  if (!e || !e.compartilha) return;
  var c = e.compartilha;
  var rc = c.recentes || [];
  if (rc.length) {  // aviso na hora de cada coisa nova que aconteceu nas pastas
    if (ultimoRecente !== null) {
      for (var i = 0; i < rc.length && rc[i].quando > ultimoRecente; i++) { if (i < 3) toast(textoRecente(rc[i]), 'ok'); }
    }
    ultimoRecente = rc[0].quando;
  } else if (ultimoRecente === null) ultimoRecente = 0;
  var ba = $('tg-area'), bp = $('tg-pastas');
  ba.textContent = 'Copiar e colar: ' + (c.area ? 'Ligado' : 'Desligado'); ba.className = 'btn mini' + (c.area ? ' ligado' : '');
  ba.setAttribute('aria-pressed', c.area ? 'true' : 'false');
  bp.textContent = 'Pastas: ' + (c.pastas ? 'Ligado' : 'Desligado'); bp.className = 'btn mini' + (c.pastas ? ' ligado' : '');
  bp.setAttribute('aria-pressed', c.pastas ? 'true' : 'false');
  $('base-pasta').textContent = c.base || '';
  var lista = (c.transf || []).slice();
  Object.keys(enviandoArq).forEach(function (k) { lista.push(enviandoArq[k]); });
  var ul = $('transf'); ul.innerHTML = '';
  lista.forEach(function (t) {
    var li = document.createElement('li');
    var pct = t.tam ? Math.min(100, Math.round(t.feito * 100 / t.tam)) : 100;
    var tx = document.createElement('span'); tx.className = 'tx';
    tx.textContent = (t.dir === 'rec' ? '⬇ ' + t.pc + ' → este PC' : '⬆ este PC → ' + t.pc) + ': ' + t.arquivo;
    var pc = document.createElement('span'); pc.className = 'pct'; pc.textContent = pct + '% de ' + tamanho(t.tam);
    var bar = document.createElement('span'); bar.className = 'barra'; var fill = document.createElement('i'); fill.style.width = pct + '%'; bar.appendChild(fill);
    li.append(tx, pc, bar); ul.appendChild(li);
  });
  var ur = $('recentes'); ur.innerHTML = '';
  (c.recentes || []).slice(0, 5).forEach(function (r) {
    var li = document.createElement('li');
    li.textContent = textoRecente(r);
    ur.appendChild(li);
  });
  $('sem-transf').hidden = lista.length > 0 || (c.recentes || []).length > 0;
}

function desenharProgresso(e) {
  var b = $('buscar-atualizacao'), pr = e.progresso;
  if (!pr) { if (b.dataset.prog) { delete b.dataset.prog; b.textContent = '⟳ Buscar atualização'; b.disabled = false; } return; }
  b.dataset.prog = '1'; b.disabled = true;
  var v = e.atualizando || '';
  if (pr.fase === 'baixando') b.textContent = 'Baixando ' + v + '… ' + pr.pct + '%';
  else if (pr.fase === 'esperando') b.textContent = 'Download 100% · esperando soltar o controle…';
  else if (pr.fase === 'instalando') b.textContent = 'Download 100% · instalando ' + pr.pct + '%';
  else b.textContent = 'Instalado 100% · reiniciando…';
  b.style.setProperty('--pct', (pr.fase === 'baixando' ? pr.pct : 100) + '%');
}

function renomear(p, btn, meu) {
  var novo = window.prompt(meu ? 'Novo nome deste PC (os outros PCs também vão ver):' : 'Novo nome para ' + p.nome + ' (todos os PCs vão ver; vazio volta ao nome original):', p.nome);
  if (novo === null) return;
  btn.disabled = true;
  api('nome', { id: p.id, nome: novo }).then(function (d) {
    btn.disabled = false; desenhar(d); toast('Nome salvo ✓', 'ok');
  }).catch(function (err) { btn.disabled = false; marcar(btn, false); toast('Não deu para renomear: ' + err.message, 'erro'); });
}

function controlar(p, btn) {
  var w = window.open('/remoto/' + p.id, 'remoto-' + p.id, 'popup=yes,left=0,top=0,width=' + screen.availWidth + ',height=' + screen.availHeight);
  if (w) { marcar(btn, true); toast('Abrindo a tela de ' + p.nome + '…', 'ok'); try { w.focus(); } catch (e) {} }
  else { marcar(btn, false); toast('O navegador bloqueou a janela nova.', 'erro'); }
}

function desenharFileira() {
  var ol = $('fileira'); ol.innerHTML = '';
  estado.arranjo.forEach(function (id, i) {
    var li = document.createElement('li');
    var eu = id === estado.meu.id;
    li.className = (eu ? 'eu' : '') + (online(id) ? '' : ' off');
    li.draggable = true; li.dataset.id = id;
    var t = document.createElement('span'); t.className = 'tela';
    var n = document.createElement('span'); n.className = 'nome'; n.textContent = nomeDe(id); n.title = nomeDe(id);
    var r = document.createElement('span'); r.className = 'rot'; r.textContent = eu ? 'este PC' : (online(id) ? 'online' : 'offline');
    li.append(t, n, r);
    if (!eu && !online(id)) {
      var x = document.createElement('button'); x.className = 'tirar'; x.type = 'button'; x.textContent = '×';
      x.title = 'Tirar da fileira'; x.setAttribute('aria-label', 'Tirar ' + nomeDe(id) + ' da fileira');
      x.onclick = function () { mudarOrdem(estado.arranjo.filter(function (k) { return k !== id; }), 'PC tirado da fileira'); };
      li.appendChild(x);
    }
    var s = document.createElement('span'); s.className = 'setas';
    var esq = document.createElement('button'); esq.type = 'button'; esq.textContent = '◀'; esq.setAttribute('aria-label', 'Mover para a esquerda');
    var dir = document.createElement('button'); dir.type = 'button'; dir.textContent = '▶'; dir.setAttribute('aria-label', 'Mover para a direita');
    esq.disabled = i === 0; dir.disabled = i === estado.arranjo.length - 1;
    esq.onclick = function () { trocar(i, i - 1); };
    dir.onclick = function () { trocar(i, i + 1); };
    s.append(esq, dir); li.appendChild(s);

    li.addEventListener('dragstart', function (ev) { arrastando = id; li.classList.add('arrastando'); ev.dataTransfer.effectAllowed = 'move'; ev.dataTransfer.setData('text/plain', id); });
    li.addEventListener('dragend', function () { arrastando = null; desenharFileira(); });
    li.addEventListener('dragover', function (ev) { ev.preventDefault(); li.classList.add('sobre'); });
    li.addEventListener('dragleave', function () { li.classList.remove('sobre'); });
    li.addEventListener('drop', function (ev) {
      ev.preventDefault(); li.classList.remove('sobre');
      var de = arrastando; arrastando = null;
      if (!de || de === id) { desenharFileira(); return; }
      var ordem = estado.arranjo.filter(function (k) { return k !== de; });
      var alvo = ordem.indexOf(id);
      var rect = li.getBoundingClientRect();
      ordem.splice(ev.clientX > rect.left + rect.width / 2 ? alvo + 1 : alvo, 0, de);
      mudarOrdem(ordem, 'Posição salva');
    });
    ol.appendChild(li);
  });
}

function trocar(i, j) {
  var o = estado.arranjo.slice(); var t = o[i]; o[i] = o[j]; o[j] = t;
  mudarOrdem(o, 'Posição salva');
}

function mudarOrdem(ordem, msg) {
  estado.arranjo = ordem; desenharFileira();
  api('arranjo', { ordem: ordem }).then(function (d) { toast(msg + ' ✓', 'ok'); desenhar(d); })
    .catch(function (e) { toast('Não deu: ' + e.message, 'erro'); atualizar(); });
}

function atualizar() {
  return api('estado').then(function (d) {
    falhas = 0; $('vivo').textContent = '● ao vivo'; $('vivo').className = 'badge'; desenhar(d);
  }).catch(function () {
    if (++falhas >= 2) { $('vivo').textContent = '● sem agente'; $('vivo').className = 'badge off'; }
  });
}

$('olho').onclick = function () {
  var c = $('codigo'), ver = c.type === 'password';
  c.type = ver ? 'text' : 'password';
  this.classList.toggle('ativo', ver);
  this.setAttribute('aria-label', ver ? 'Esconder o código' : 'Mostrar o código');
};
$('codigo').addEventListener('input', function () { codigoEditado = true; });
$('f-codigo').onsubmit = function (ev) {
  ev.preventDefault();
  var c = $('codigo').value;
  if (!c.trim()) { toast('Digite um código.', 'erro'); $('codigo').focus(); return; }
  acao($('salvar'), 'codigo', { codigo: c }, 'Código salvo ✓').then(function (d) {
    if (d) { $('codigo').value = ''; codigoEditado = false; }
  });
};
$('tg-area').onclick = function () {
  if (!estado) return; var novo = !estado.compartilha.area;
  acao(this, 'compartilhar', { area: novo }, novo ? 'Copiar e colar entre os PCs ligado ✓' : 'Copiar e colar desligado ✓');
};
$('tg-pastas').onclick = function () {
  if (!estado) return; var novo = !estado.compartilha.pastas;
  acao(this, 'compartilhar', { pastas: novo }, novo ? 'Pastas compartilhadas ligadas ✓' : 'Pastas compartilhadas desligadas ✓');
};
$('abrir-base').onclick = function () { acao(this, 'abrir_pasta', {}, 'Abrindo a pasta Alequizão Remoto…'); };
$('tg-mouse').onclick = function () {
  if (!estado) return; var novo = !estado.mouse_entre;
  acao(this, 'mouse_entre', { ativo: novo }, novo ? 'Mouse entre máquinas ativado ✓' : 'Mouse entre máquinas desativado ✓ — o mouse fica só neste PC');
};
$('ligar').onclick = function () {
  if (!estado) return;
  if (!estado.tem_codigo) { toast('Salve um código primeiro.', 'erro'); $('codigo').focus(); return; }
  var novo = !estado.ligado;
  acao(this, 'ligar', { ligado: novo }, novo ? 'Ligado ✓' : 'Desligado ✓');
};

var timer = null;
function laco() {
  clearTimeout(timer);
  if (document.hidden) return;
  if (arrastandoArq) { timer = setTimeout(laco, 1000); return; } // não redesenha embaixo do arquivo arrastado
  atualizar().finally(function () { timer = setTimeout(laco, 1000); });
}
document.addEventListener('visibilitychange', function () { if (!document.hidden) laco(); });
laco();

// botão "Buscar atualização": confere agora; se houver versão nova, o agente instala e a tela recarrega sozinha
$('buscar-atualizacao').onclick = function () {
  var b = this, txt = b.textContent;
  b.disabled = true; b.textContent = 'Procurando…';
  api('atualizar', {}).then(function (d) {
    if (d.nova) { b.textContent = 'Baixando ' + d.nova + '… 0%'; b.dataset.prog = '1'; toast('Versão ' + d.nova + ' encontrada. Instalando, a tela recarrega sozinha.', 'ok'); }
    else { b.textContent = '✓ Em dia'; toast('Você já está na versão mais nova (' + d.versao + ') ✓', 'ok'); setTimeout(function () { b.textContent = txt; b.disabled = false; }, 3000); }
  }).catch(function (e) {
    b.textContent = txt; b.disabled = false; toast('Não deu para buscar: ' + e.message, 'erro');
  });
};
