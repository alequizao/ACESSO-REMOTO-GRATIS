/* Alequizão Remoto · acesso pelo navegador (1.5.0) — desenvolvido por Alequizão (instagram.com/alequizao)
 * Mesmo protocolo dos PCs: código → scrypt → chave; id do grupo = HMAC(chave,"grupo"); sessão HKDF + AES-GCM.
 * O navegador fala com a ponte do alequizao.com por WebSocket; a ponte só repassa bytes cifrados. */
(function () {
  'use strict';
  var VERSAO = '1.5.4';
  var SAL = new TextEncoder().encode('alequizao-mouse');
  var WS_URL = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/remoto/ws';
  var API = '/remoto/api/encontro.php';
  var $ = function (id) { return document.getElementById(id); };
  var te = new TextEncoder(), td = new TextDecoder();

  // ------------------------------------------------------------------ utilidades
  function hex(b) { return Array.prototype.map.call(b, function (x) { return ('0' + x.toString(16)).slice(-2); }).join(''); }
  function deHex(s) { var o = new Uint8Array(s.length / 2); for (var i = 0; i < o.length; i++) o[i] = parseInt(s.substr(i * 2, 2), 16); return o; }
  function juntar() { var n = 0, i; for (i = 0; i < arguments.length; i++) n += arguments[i].length; var o = new Uint8Array(n), k = 0; for (i = 0; i < arguments.length; i++) { o.set(arguments[i], k); k += arguments[i].length; } return o; }
  function aleatorio(n) { var b = new Uint8Array(n); crypto.getRandomValues(b); return b; }
  function guardar(k, v) { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) {} }
  function ler(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function versaoMaiorIgual(a, b) { a = String(a || '0').split('.').map(Number); b = b.split('.').map(Number); for (var i = 0; i < 3; i++) { if ((a[i] || 0) !== b[i]) return (a[i] || 0) > b[i]; } return true; }
  var tToast;
  function toast(t, ms) { var e = $('toast'); e.textContent = t; e.hidden = false; clearTimeout(tToast); tToast = setTimeout(function () { e.hidden = true; }, ms || 2600); }
  function mostrar(id) { ['t-codigo', 't-pcs', 't-remoto'].forEach(function (t) { $(t).hidden = t !== id; }); }

  var meuId = ler('remoto.id');
  if (!meuId || !/^[0-9a-f]{12}$/.test(meuId)) { meuId = hex(aleatorio(6)); guardar('remoto.id', meuId); }
  var nomeAparelho = /Android/i.test(navigator.userAgent) ? 'Celular Android' : /iPhone|iPad/i.test(navigator.userAgent) ? 'iPhone' : 'Navegador';

  // ------------------------------------------------------------------ chave do grupo
  var chave = null, grupo = null;
  async function derivar(codigo) {
    var senha = te.encode(codigo.trim().toLowerCase());
    var k = await scrypt.scrypt(senha, SAL, 32768, 8, 2, 32);
    k = new Uint8Array(k);
    var hk = await crypto.subtle.importKey('raw', k, { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    var g = new Uint8Array(await crypto.subtle.sign('HMAC', hk, te.encode('grupo')));
    return { chave: k, grupo: hex(g).slice(0, 32) };
  }

  // ------------------------------------------------------------------ sessão cifrada (igual agente/cripto.py)
  function Sessao() {}
  Sessao.prototype.iniciar = async function (chaveGrupo, nonceMeu, nonceDele) {
    var base = await crypto.subtle.importKey('raw', chaveGrupo, 'HKDF', false, ['deriveKey']);
    this.k = await crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: new Uint8Array(0), info: juntar(te.encode('sessao'), nonceMeu, nonceDele) },
      base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
    this.cont = 0; this.visto = -1;
  };
  Sessao.prototype.cifrar = async function (dados) {
    var c = ++this.cont, n = new Uint8Array(12); n[0] = 1;  // navegador é sempre quem disca (direção 1)
    for (var i = 11; i > 0 && c > 0; i--) { n[i] = c % 256; c = Math.floor(c / 256); }
    var ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv: n }, this.k, dados));
    return juntar(n, ct);
  };
  Sessao.prototype.decifrar = async function (dados) {
    if (dados.length < 28 || dados[0] !== 2) throw new Error('quadro inválido');
    var c = 0; for (var i = 1; i < 12; i++) c = c * 256 + dados[i];
    if (c <= this.visto) throw new Error('quadro fora de ordem');
    var claro = new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: dados.subarray(0, 12) }, this.k, dados.subarray(12)));
    this.visto = c;
    return claro;
  };

  // ------------------------------------------------------------------ tela 1: código
  var cod = $('codigo');
  $('ver-codigo').onclick = function () { cod.type = cod.type === 'password' ? 'text' : 'password'; cod.focus(); };
  $('f-codigo').onsubmit = async function (ev) {
    ev.preventDefault();
    var c = cod.value;
    if (!c.trim()) return;
    var b = $('entrar'), m = $('msg-codigo');
    b.disabled = true; b.textContent = 'Gerando a chave…'; m.className = 'msg'; m.textContent = '';
    try {
      var d = await derivar(c);
      chave = d.chave; grupo = d.grupo;
      if ($('lembrar').checked) { guardar('remoto.chave', hex(chave)); guardar('remoto.grupo', grupo); }
      cod.value = '';
      abrirLista();
    } catch (e) {
      m.className = 'msg erro'; m.textContent = 'Não consegui gerar a chave neste navegador (' + e.message + ').';
    } finally { b.disabled = false; b.textContent = 'Entrar'; }
  };
  $('sair').onclick = function () {
    guardar('remoto.chave', null); guardar('remoto.grupo', null);
    chave = grupo = null; pararLista(); mostrar('t-codigo'); cod.focus();
  };

  // ------------------------------------------------------------------ tela 2: lista de PCs
  var tLista = null, pcs = [];
  function abrirLista() { mostrar('t-pcs'); atualizarLista(); clearInterval(tLista); tLista = setInterval(atualizarLista, 5000); }
  function pararLista() { clearInterval(tLista); tLista = null; }
  async function atualizarLista() {
    if (!grupo) return;
    var m = $('msg-pcs');
    try {
      var r = await fetch(API, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ver: 1, grupo: grupo }), cache: 'no-store' });
      var d = await r.json();
      pcs = (d.pares || []).filter(function (p) { return p.id !== meuId; });
      var ul = $('lista'); ul.textContent = '';
      pcs.forEach(function (p) {
        var li = document.createElement('li'), b = document.createElement('button');
        b.innerHTML = '<span class="pc">🖥️</span><span class="n"></span><span class="on">online</span>';
        b.querySelector('.n').textContent = p.nome || p.id;
        b.onclick = function () { conectar(p); };
        li.appendChild(b); ul.appendChild(li);
      });
      m.className = 'msg';
      m.textContent = pcs.length ? '' : 'Nenhum PC deste código está online agora. Confira se o código é o mesmo dos PCs e se eles estão ligados com o Alequizão Remoto aberto.';
    } catch (e) {
      m.className = 'msg erro'; m.textContent = 'Sem conexão com a internet. Tentando de novo…';
    }
  }

  // ------------------------------------------------------------------ tela 3: controle remoto
  var cv = $('cv'), ctx = cv.getContext('2d'), palco = $('palco');
  var con = null;             // conexão atual
  var imgW = 0, imgH = 0, temBase = false;
  var esc = 1, tx = 0, ty = 0, ajustado = true;

  function situacao(t) { $('r-sit').textContent = t; }
  function aviso(t) { var a = $('aviso-r'); if (t) { a.textContent = t; a.hidden = false; } else a.hidden = true; }

  function ajustar() {
    if (!imgW) return;
    var W = palco.clientWidth, H = palco.clientHeight, fit = Math.min(W / imgW, H / imgH);
    if (ajustado) { esc = fit; }
    esc = Math.max(fit, Math.min(esc, 4));
    var w = imgW * esc, h = imgH * esc;
    tx = w <= W ? (W - w) / 2 : Math.min(0, Math.max(W - w, tx));
    ty = h <= H ? (H - h) / 2 : Math.min(0, Math.max(H - h, ty));
    cv.style.width = imgW + 'px'; cv.style.height = imgH + 'px';
    cv.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + esc + ')';
    $('b-zoom').classList.toggle('ativo', !ajustado);
  }
  window.addEventListener('resize', function () { setTimeout(ajustar, 50); });

  function paraImagem(cx, cy) {
    var r = palco.getBoundingClientRect();
    var x = (cx - r.left - tx) / esc / imgW, y = (cy - r.top - ty) / esc / imgH;
    return { x: Math.min(1, Math.max(0, x)), y: Math.min(1, Math.max(0, y)) };
  }

  function Conexao(pc) {
    this.pc = pc; this.ws = null; this.sessao = null; this.fila = []; this.esperando = null;
    this.envio = Promise.resolve(); this.receb = Promise.resolve(); this.vivo = true; this.pronto = false;
    this.versaoPC = ''; this.tBate = null; this.tentativas = 0;
  }
  Conexao.prototype.abrir = function () {
    var self = this;
    return new Promise(function (ok, falha) {
      var ws = new WebSocket(WS_URL); ws.binaryType = 'arraybuffer'; self.ws = ws;
      var ligado = false;
      ws.onopen = function () { ws.send(JSON.stringify({ ponte: 'discar', grupo: grupo, para: self.pc.id, canal: 'remoto' })); };
      ws.onmessage = function (ev) {
        if (typeof ev.data === 'string') {
          var d = {}; try { d = JSON.parse(ev.data); } catch (e) {}
          if (d.t === 'ligado') { ligado = true; ok(); }
          else falha(new Error(d.t === 'devagar' ? 'muitas tentativas, aguarde um minuto' : 'o PC não está disponível pela internet agora'));
          return;
        }
        var b = new Uint8Array(ev.data);
        if (self.esperando) { var f = self.esperando; self.esperando = null; f(b); } else self.fila.push(b);
      };
      ws.onerror = function () { if (!ligado) falha(new Error('sem conexão com o servidor')); };
      // espera decifrar o que já chegou: um "fim" (outro assumiu) tem de valer antes de reconectar
      ws.onclose = function () { if (!ligado) falha(new Error('conexão recusada')); else self.receb.then(function () { self.caiu(); }); };
    });
  };
  Conexao.prototype.proximo = function (ms) {
    var self = this;
    if (this.fila.length) return Promise.resolve(this.fila.shift());
    return new Promise(function (ok, falha) {
      var t = setTimeout(function () { self.esperando = null; falha(new Error('o PC não respondeu')); }, ms || 5000);
      self.esperando = function (b) { clearTimeout(t); ok(b); };
    });
  };
  Conexao.prototype.apertar = async function () {
    var nonce = aleatorio(16);
    this.ws.send(te.encode(JSON.stringify({ t: 'oi', grupo: grupo, nonce: hex(nonce) })));
    var oi = JSON.parse(td.decode(await this.proximo(5000)));
    if (oi.t !== 'oi' || oi.grupo !== grupo) throw new Error('código diferente do PC');
    this.sessao = new Sessao();
    await this.sessao.iniciar(chave, nonce, deHex(oi.nonce));
    this.ws.send(await this.sessao.cifrar(te.encode(JSON.stringify({ t: 'ola', id: meuId, nome: nomeAparelho, versao: VERSAO, tela: null, remoto: true, navegador: true }))));
    var ola;
    try { ola = JSON.parse(td.decode(await this.sessao.decifrar(await this.proximo(5000)))); }
    catch (e) { throw new Error('o PC recusou: o código não confere'); }
    if (ola.t !== 'ola') throw new Error('resposta inválida do PC');
    this.versaoPC = ola.versao || '';
    // daqui em diante tudo é cifrado; decifra em ordem
    var self = this, pend = this.fila; this.fila = [];
    this.ws.onmessage = function (ev) { if (typeof ev.data !== 'string') self.chegou(new Uint8Array(ev.data)); };
    pend.forEach(function (b) { self.chegou(b); });
    this.pronto = true;
    this.tBate = setInterval(function () { self.mandar({ t: 'bate' }); }, 4000);
  };
  Conexao.prototype.mandar = function (msg) {
    var self = this;
    if (!this.pronto || !this.vivo) return;
    this.envio = this.envio.then(async function () {
      if (!self.vivo || self.ws.readyState !== 1) return;
      self.ws.send(await self.sessao.cifrar(te.encode(JSON.stringify(msg))));
    }).catch(function () {});
  };
  Conexao.prototype.chegou = function (b) {
    var self = this;
    this.receb = this.receb.then(async function () {
      if (!self.vivo) return;
      var c = await self.sessao.decifrar(b);
      var tipo = c[0];
      if (tipo === 81 || tipo === 82) { await desenhar(self, c); return; }  // "Q" / "R"
      var m = JSON.parse(td.decode(c));
      if (m.t === 'tela') { situacao('conectado · ' + (m.w + '×' + m.h)); aviso(''); }
      else if (m.t === 'aviso') { aviso(m.txt || ''); setTimeout(function () { aviso(''); }, 5000); }
      else if (m.t === 'bate') { self.mandar({ t: 'bate' }); }
      else if (m.t === 'fim') {  // 1.5.4: outra pessoa assumiu → fecha a tela remota, volta à lista e avisa
        var txt = m.txt || 'O PC encerrou a conexão.';
        self.fechar(true); if (con === self) con = null;
        if (document.fullscreenElement) document.exitFullscreen().catch(function () {});
        $('entrada').blur(); aviso(''); abrirLista();
        toast(txt, 8000);
        setTimeout(function () { alert(txt); }, 100);
      }
    }).catch(function (e) { console.warn('remoto:', e); });
  };
  Conexao.prototype.caiu = function () {
    if (!this.vivo) return;
    this.fechar(true);
    if (this.tentativas < 3 && !$('t-remoto').hidden) {
      var pc = this.pc, n = this.tentativas + 1;
      situacao('reconectando… (' + n + ' de 3)');
      setTimeout(function () { if (!$('t-remoto').hidden) conectar(pc, n); }, 1500 * n);
    } else { situacao('desconectado'); aviso('A conexão caiu. Toque em ← e escolha o PC de novo.'); }
  };
  Conexao.prototype.fechar = function (semFim) {
    if (!this.vivo) return;
    if (!semFim) this.mandar({ t: 'fim' });
    this.vivo = false; clearInterval(this.tBate);
    var ws = this.ws;
    setTimeout(function () { try { ws.close(); } catch (e) {} }, semFim ? 0 : 300);
  };

  async function desenhar(c, b) {
    var dv = new DataView(b.buffer, b.byteOffset, b.byteLength), seq = dv.getUint32(1), img, x = 0, y = 0, w, h, ini;
    if (b[0] === 81) { w = dv.getUint16(5); h = dv.getUint16(7); ini = 9; }
    else { x = dv.getUint16(5); y = dv.getUint16(7); w = dv.getUint16(9); h = dv.getUint16(11); ini = 13; }
    var blob = new Blob([b.subarray(ini)], { type: 'image/jpeg' });
    try { img = await createImageBitmap(blob); }
    catch (e) { img = await new Promise(function (ok, falha) { var i = new Image(); i.onload = function () { ok(i); }; i.onerror = falha; i.src = URL.createObjectURL(blob); }); }
    if (b[0] === 81) {
      if (w !== imgW || h !== imgH) { imgW = w; imgH = h; cv.width = w; cv.height = h; ajustar(); }
      ctx.drawImage(img, 0, 0, w, h); temBase = true;
    } else if (temBase) {
      ctx.drawImage(img, x, y, w, h);
    } else { c.mandar({ t: 'pede' }); }
    if (img.close) img.close();
    c.mandar({ t: 'ok', seq: seq });
    if (c.tentativas) c.tentativas = 0;
  }

  async function conectar(pc, tentativa) {
    if (con) con.fechar();
    pararLista(); mostrar('t-remoto');
    $('r-nome').textContent = pc.nome || pc.id; situacao('conectando…'); aviso('Conectando ao ' + (pc.nome || 'PC') + '…');
    if (!tentativa) { temBase = false; imgW = imgH = 0; ajustado = true; ctx.clearRect(0, 0, cv.width, cv.height); }
    var c = new Conexao(pc); c.tentativas = tentativa || 0; con = c;
    try {
      await c.abrir();
      situacao('verificando o código…');
      await c.apertar();
      situacao('conectado'); aviso('');
      if (!tentativa) toast('Toque = clique · segure = botão direito · arraste = arrastar · 2 dedos = rolar/zoom', 4500);
    } catch (e) {
      c.vivo = false; try { c.ws.close(); } catch (x) {}
      if (con === c) { situacao('não conectou'); aviso('Não conectei: ' + e.message + '.'); }
    }
  }

  $('voltar').onclick = function () {
    if (con) { con.fechar(); con = null; }
    if (document.fullscreenElement) document.exitFullscreen().catch(function () {});
    $('entrada').blur(); abrirLista();
  };
  $('b-zoom').onclick = function () {
    if (!imgW) return;
    if (ajustado) { ajustado = false; esc = Math.min(4, Math.max(1, palco.clientWidth / imgW * 2.2)); var p = palco.getBoundingClientRect(); tx = -(imgW * esc - p.width) / 2; ty = -(imgH * esc - p.height) / 2; }
    else ajustado = true;
    ajustar();
  };
  $('b-cheia').onclick = function () {
    var el = document.documentElement;
    if (document.fullscreenElement) document.exitFullscreen().catch(function () {});
    else if (el.requestFullscreen) el.requestFullscreen().then(function () { try { screen.orientation.lock('landscape').catch(function () {}); } catch (e) {} }).catch(function () { toast('Este navegador não deixa usar tela cheia.'); });
    else toast('Este navegador não deixa usar tela cheia.');
    setTimeout(ajustar, 300);
  };

  // ------------------------------------------------------------------ envio de mouse
  var movPend = null, movRaf = 0;
  function mover(x, y) {
    movPend = { x: x, y: y };
    if (!movRaf) movRaf = requestAnimationFrame(function () { movRaf = 0; if (movPend && con) con.mandar({ t: 'mov_abs', x: +movPend.x.toFixed(5), y: +movPend.y.toFixed(5) }); movPend = null; });
  }
  function moverJa(x, y) { if (movRaf) { cancelAnimationFrame(movRaf); movRaf = 0; } movPend = null; if (con) con.mandar({ t: 'mov_abs', x: +x.toFixed(5), y: +y.toFixed(5) }); }
  function botao(b, baixo) { if (con) con.mandar({ t: 'bot', b: b, baixo: baixo }); }
  function clicar(b) { comMods(function () { botao(b, true); botao(b, false); }); }

  // toque: 1 dedo = toque/arrastar/segurar; 2 dedos = rolar ou zoom
  var toques = {}, gesto = null;
  function nToques() { return Object.keys(toques).length; }
  palco.addEventListener('pointerdown', function (e) {
    if (!con || !imgW) return;
    palco.setPointerCapture(e.pointerId);
    if (e.pointerType === 'mouse') {
      var p = paraImagem(e.clientX, e.clientY); moverJa(p.x, p.y);
      var bm = ['e', 'm', 'd', 'x1', 'x2'][e.button] || 'e';
      comModsBaixo(); botao(bm, true); e.preventDefault(); return;
    }
    toques[e.pointerId] = { x: e.clientX, y: e.clientY };
    if (nToques() === 1) {
      var q = paraImagem(e.clientX, e.clientY);
      gesto = { tipo: 'um', x0: e.clientX, y0: e.clientY, t0: Date.now(), arrastando: false, pt: q };
      gesto.longo = setTimeout(function () {
        if (gesto && gesto.tipo === 'um' && !gesto.arrastando) { gesto.tipo = 'feito'; moverJa(q.x, q.y); clicar('d'); if (navigator.vibrate) navigator.vibrate(30); toast('Botão direito'); }
      }, 550);
    } else if (nToques() === 2) {
      if (gesto) { clearTimeout(gesto.longo); if (gesto.arrastando) botao('e', false); }
      var ids = Object.keys(toques), a = toques[ids[0]], b = toques[ids[1]];
      gesto = { tipo: 'dois', d0: Math.hypot(a.x - b.x, a.y - b.y), cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, esc0: esc, rola: 0, zoom: false };
    }
    e.preventDefault();
  });
  palco.addEventListener('pointermove', function (e) {
    if (!con || !imgW) return;
    if (e.pointerType === 'mouse') { var p = paraImagem(e.clientX, e.clientY); mover(p.x, p.y); return; }
    if (!toques[e.pointerId]) return;
    toques[e.pointerId] = { x: e.clientX, y: e.clientY };
    if (!gesto) return;
    if (gesto.tipo === 'um') {
      var dx = e.clientX - gesto.x0, dy = e.clientY - gesto.y0;
      if (!gesto.arrastando && Math.hypot(dx, dy) > 10) {
        clearTimeout(gesto.longo); gesto.arrastando = true;
        moverJa(gesto.pt.x, gesto.pt.y); botao('e', true);
      }
      if (gesto.arrastando) { var q = paraImagem(e.clientX, e.clientY); mover(q.x, q.y); }
    } else if (gesto.tipo === 'dois') {
      var ids = Object.keys(toques); if (ids.length < 2) return;
      var a = toques[ids[0]], b = toques[ids[1]];
      var d = Math.hypot(a.x - b.x, a.y - b.y), cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2;
      if (!gesto.zoom && Math.abs(d - gesto.d0) > 30) gesto.zoom = true;
      if (gesto.zoom) {
        var r = palco.getBoundingClientRect(), nova = Math.min(4, gesto.esc0 * d / gesto.d0);
        var fit = Math.min(palco.clientWidth / imgW, palco.clientHeight / imgH);
        ajustado = nova <= fit * 1.02;
        var ix = (gesto.cx - r.left - tx) / esc, iy = (gesto.cy - r.top - ty) / esc;
        esc = Math.max(fit, nova); tx = cx - r.left - ix * esc; ty = cy - r.top - iy * esc;
        gesto.cx = cx; gesto.cy = cy; ajustar();
      } else if (!ajustado) {
        tx += cx - gesto.cx; ty += cy - gesto.cy; gesto.cx = cx; gesto.cy = cy; ajustar();
      } else {
        gesto.rola += cy - gesto.cy; gesto.cy = cy;
        var passos = Math.trunc(gesto.rola / 25);
        if (passos && con) { con.mandar({ t: 'roda', d: passos * 120, h: false }); gesto.rola -= passos * 25; }
      }
    }
    e.preventDefault();
  });
  function soltar(e) {
    if (e.pointerType === 'mouse') {
      if (!con) return;
      var bm = ['e', 'm', 'd', 'x1', 'x2'][e.button] || 'e'; botao(bm, false); comModsCima(); return;
    }
    if (!toques[e.pointerId]) return;
    delete toques[e.pointerId];
    if (gesto && gesto.tipo === 'um') {
      clearTimeout(gesto.longo);
      if (gesto.arrastando) { var q = paraImagem(e.clientX, e.clientY); moverJa(q.x, q.y); botao('e', false); }
      else if (e.type === 'pointerup') { moverJa(gesto.pt.x, gesto.pt.y); clicar('e'); }
      gesto = null;
    } else if (gesto && gesto.tipo === 'dois' && nToques() === 0) gesto = null;
  }
  palco.addEventListener('pointerup', soltar);
  palco.addEventListener('pointercancel', soltar);
  palco.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  palco.addEventListener('wheel', function (e) {
    if (!con) return; e.preventDefault();
    if (e.ctrlKey) return;  // pinça do touchpad: deixa quieto
    var d = e.deltaMode === 1 ? e.deltaY * 40 : e.deltaY;
    con.mandar({ t: 'roda', d: Math.max(-1200, Math.min(1200, Math.round(-d / 100 * 120) || (d > 0 ? -120 : 120))), h: false });
  }, { passive: false });

  // ------------------------------------------------------------------ teclado
  var presos = {};   // modificadores fixados na barra (valem para a próxima tecla/clique)
  function tecla(code, baixo) {
    var t = TECLAS[code]; if (!t || !con) return false;
    var m = { t: 'tecla', vk: t[0], scan: t[1], ext: t[2], baixo: baixo }; if (t[3]) m.lay = true;
    con.mandar(m); return true;
  }
  function comModsBaixo() { Object.keys(presos).forEach(function (k) { tecla(k, true); }); }
  function comModsCima() {
    var ks = Object.keys(presos); if (!ks.length) return;
    ks.reverse().forEach(function (k) { tecla(k, false); });
    presos = {}; document.querySelectorAll('.teclas [data-mod]').forEach(function (b) { b.classList.remove('preso'); });
  }
  function comMods(f) { comModsBaixo(); f(); comModsCima(); }
  function apertar(code) { comMods(function () { tecla(code, true); tecla(code, false); }); }
  function temMods() { return Object.keys(presos).length > 0; }

  document.querySelectorAll('.teclas button').forEach(function (b) {
    b.addEventListener('pointerdown', function (e) { e.preventDefault(); });  // não tira o foco do teclado do celular
    b.addEventListener('click', function () {
      if (!con) return;
      if (b.dataset.mod) { var k = b.dataset.mod; if (presos[k]) delete presos[k]; else presos[k] = 1; b.classList.toggle('preso', !!presos[k]); }
      else if (b.dataset.k) apertar(b.dataset.k);
      else if (b.dataset.clique) clicar(b.dataset.clique);
      if (navigator.vibrate) navigator.vibrate(10);
    });
  });

  var ent = $('entrada');
  $('b-teclado').onclick = function () {
    if (document.activeElement === ent) { ent.blur(); return; }
    ent.style.pointerEvents = 'auto'; ent.value = ''; ent.focus(); ent.style.pointerEvents = 'none';
  };
  ent.addEventListener('focus', function () { $('b-teclado').classList.add('ativo'); });
  ent.addEventListener('blur', function () { $('b-teclado').classList.remove('ativo'); });

  var CODIGO_CARACTER = {' ': 'Space'};
  function codigoDe(ch) {
    if (/^[a-z]$/i.test(ch)) return 'Key' + ch.toUpperCase();
    if (/^[0-9]$/.test(ch)) return 'Digit' + ch;
    return CODIGO_CARACTER[ch] || null;
  }
  function digitar(txt) {
    if (!con || !txt) return;
    if (temMods()) {  // Ctrl+C, Alt+F4…: vira tecla
      var c = codigoDe(txt.slice(-1).toLowerCase()); if (c) apertar(c); else comModsCima(); return;
    }
    if (versaoMaiorIgual(con.versaoPC, '1.5.0')) { con.mandar({ t: 'texto', txt: txt.slice(0, 200) }); return; }
    var faltou = false;   // PC antigo: só letras, números e espaço
    Array.from(txt).forEach(function (ch) {
      var c = codigoDe(ch.toLowerCase()); if (!c) { faltou = true; return; }
      var maius = ch !== ch.toLowerCase();
      if (maius) tecla('ShiftLeft', true); tecla(c, true); tecla(c, false); if (maius) tecla('ShiftLeft', false);
    });
    if (faltou) toast('Atualize o Alequizão Remoto no PC para digitar acentos e símbolos.');
  }
  ent.addEventListener('beforeinput', function (e) {
    var t = e.inputType;
    if (t === 'insertText' || t === 'insertReplacementText') { if (e.data) digitar(e.data); }
    else if (t === 'insertLineBreak' || t === 'insertParagraph') apertar('Enter');
    else if (t === 'deleteContentBackward') apertar('Backspace');
    else if (t === 'deleteContentForward') apertar('Delete');
    else if (t === 'insertFromPaste' && e.dataTransfer) digitar(e.dataTransfer.getData('text'));
    else if (t === 'insertCompositionText') return;  // compõe e manda no fim
    e.preventDefault();
  });
  ent.addEventListener('compositionend', function (e) { if (e.data) digitar(e.data); setTimeout(function () { ent.value = ''; }, 0); });
  ent.addEventListener('input', function () { if (!ent.value) return; setTimeout(function () { ent.value = ''; }, 0); });
  ent.addEventListener('keydown', function (e) {
    if (e.isComposing || e.key === 'Unidentified' || e.keyCode === 229) return;
    var especial = e.key.length > 1 && e.key !== 'Dead';
    if (especial || e.ctrlKey || e.altKey || e.metaKey) {
      if (['Backspace', 'Enter', 'Delete'].indexOf(e.key) >= 0 && !(e.ctrlKey || e.altKey || e.metaKey)) return;  // beforeinput cuida
      if (TECLAS[e.code]) { e.preventDefault(); tecla(e.code, true); }
    }
  });
  ent.addEventListener('keyup', function (e) {
    if (e.isComposing || e.keyCode === 229) return;
    var especial = e.key.length > 1 && e.key !== 'Dead';
    if ((especial || e.ctrlKey || e.altKey || e.metaKey) && TECLAS[e.code]) {
      if (['Backspace', 'Enter', 'Delete'].indexOf(e.key) >= 0 && !(e.ctrlKey || e.altKey || e.metaKey)) return;
      tecla(e.code, false);
    }
  });
  // teclado físico (PC ou tablet com teclado), fora da caixa de texto: tecla por tecla, igual ao programa
  document.addEventListener('keydown', function (e) {
    if ($('t-remoto').hidden || document.activeElement === ent || !con) return;
    if (TECLAS[e.code]) { e.preventDefault(); tecla(e.code, true); }
  });
  document.addEventListener('keyup', function (e) {
    if ($('t-remoto').hidden || document.activeElement === ent || !con) return;
    if (TECLAS[e.code]) { e.preventDefault(); tecla(e.code, false); }
  });
  window.addEventListener('pagehide', function () { if (con) con.fechar(); });

  // ------------------------------------------------------------------ atualização forçada (fora de uma sessão)
  setInterval(async function () {
    if (con && con.vivo) return;
    try {
      var r = await fetch('versao.json?t=' + Date.now(), { cache: 'no-store' }); var d = await r.json();
      if (d.versao && d.versao !== VERSAO) location.reload();
    } catch (e) {}
  }, 60000);

  // ------------------------------------------------------------------ início
  var ck = ler('remoto.chave'), cg = ler('remoto.grupo');
  if (ck && cg && /^[0-9a-f]{64}$/.test(ck) && /^[0-9a-f]{32}$/.test(cg)) { chave = deHex(ck); grupo = cg; abrirLista(); }
  else { mostrar('t-codigo'); }
  if (!window.crypto || !crypto.subtle) { $('msg-codigo').className = 'msg erro'; $('msg-codigo').textContent = 'Este navegador é antigo demais para a criptografia. Use o Chrome, Safari ou Edge atualizado.'; }
})();
