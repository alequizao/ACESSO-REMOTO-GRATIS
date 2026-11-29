// Alequizão Remoto — janela de controle remoto. Desenvolvido por Alequizão (instagram.com/alequizao)
'use strict';
var VERSAO = '1.5.4';
var $ = function (id) { return document.getElementById(id); };
var id = location.pathname.split('/').pop();
var cv = $('tela'), cx = cv.getContext('2d');
var ws = null, telaW = 0, telaH = 0, quadros = 0, tQps = performance.now();
var encerrado = false, ligado = false, descidas = {}, botoesDescidos = {};
var BOTOES = ['e', 'm', 'd', 'x1', 'x2'];

function toast(txt, tipo) {
  var t = document.createElement('div');
  t.className = 'toast ' + (tipo || '');
  t.textContent = txt;
  $('toasts').appendChild(t);
  setTimeout(function () { t.remove(); }, 3000);
}
function sit(txt, ok) { $('sit').textContent = '● ' + txt; $('sit').className = 'badge' + (ok ? '' : ' off'); }
function msg(txt) { $('msg').hidden = !txt; $('msg').textContent = txt || ''; }
function manda(m) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); }

// ---------------------------------------------------------------- desenho (letterbox)
function ajustar() {
  var pal = $('palco'), W = pal.clientWidth, H = pal.clientHeight;
  var w = cv.width > 16 ? cv.width : (telaW || 16), h = cv.height > 16 ? cv.height : (telaH || 9);
  var e = Math.min(W / w, H / h);
  cv.style.width = Math.floor(w * e) + 'px';
  cv.style.height = Math.floor(h * e) + 'px';
}
window.addEventListener('resize', ajustar);

function quadro(buf) {
  var dv = new DataView(buf), tipo = dv.getUint8(0), seq = dv.getUint32(1), x = 0, y = 0, w, h, ini;
  if (tipo === 81) { w = dv.getUint16(5); h = dv.getUint16(7); ini = 9; }            // 'Q' tela inteira
  else if (tipo === 82) { x = dv.getUint16(5); y = dv.getUint16(7); w = dv.getUint16(9); h = dv.getUint16(11); ini = 13; } // 'R' só o que mudou
  else return;
  var blob = new Blob([new Uint8Array(buf, ini)], { type: 'image/jpeg' });
  createImageBitmap(blob).then(function (bm) {
    if (tipo === 81 && (cv.width !== w || cv.height !== h)) { cv.width = w; cv.height = h; ajustar(); }
    if (tipo === 82 && cv.width <= 16) { manda({ t: 'pede' }); manda({ t: 'ok', seq: seq }); return; }
    cx.drawImage(bm, x, y, w, h);
    bm.close && bm.close();
    manda({ t: 'ok', seq: seq });
    quadros++;
    msg('');
  }).catch(function () { manda({ t: 'ok', seq: seq }); });
}
setInterval(function () {
  var agora = performance.now(), q = quadros * 1000 / (agora - tQps);
  quadros = 0; tQps = agora;
  if (ligado) $('qps').textContent = q.toFixed(0) + ' qps';
}, 1000);

// ---------------------------------------------------------------- conexão
function conectar() {
  ws = new WebSocket('ws://' + location.host + '/ws/remoto/' + id);
  ws.binaryType = 'arraybuffer';
  ws.onmessage = function (ev) {
    if (typeof ev.data !== 'string') { quadro(ev.data); return; }
    var m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (m.t === 'conectando') { $('nome').textContent = m.nome; document.title = 'Conectando a ' + m.nome + '…'; }
    else if (m.t === 'conectado') {
      ligado = true; tentativas = 0; sit('conectado', true); $('nome').textContent = m.nome;
      document.title = m.nome + ' · Alequizão Remoto'; msg('Esperando a tela…'); toast('Conectado a ' + m.nome + ' ✓', 'ok');
      cv.focus();
    } else if (m.t === 'tela') { telaW = m.w; telaH = m.h; ajustar(); }
    else if (m.t === 'reconectando') {
      soltarTudo(); ligado = false; sit('reconectando', false); $('qps').textContent = '';
      reconectando(m.txt || 'Reconectando…');
    }
    else if (m.t === 'aviso') toast(m.txt);
    else if (m.t === 'erro') { encerrado = true; sit('erro', false); msg(m.txt); toast(m.txt, 'erro'); }
    else if (m.t === 'fim') {
      encerrado = true; terminou(m.txt);
      if (m.assumido) {  // 1.5.4: outra pessoa assumiu este PC → avisa e fecha a janela
        sit('desconectado', false); msg(m.txt);
        setTimeout(function () { alert(m.txt + '\n\nEsta janela será fechada.'); try { ws.close(); } catch (e) {} window.close(); }, 50);
      }
    }
  };
  ws.onclose = function () {
    if (encerrado) return;
    // o agente deste PC reiniciou (ex.: atualização): reconecta sozinho
    soltarTudo(); ligado = false; sit('reconectando', false); reconectando('Reconectando…');
    tentativas++;
    setTimeout(conectar, Math.min(1000 * tentativas, 3000));
  };
}
// mantém a última imagem e escreve "Reconectando…" por cima, sem fechar a janela
function reconectando(txt) {
  msg(txt);
  if (cv.width > 16) {
    cx.save(); cx.fillStyle = 'rgba(0,0,0,.55)'; cx.fillRect(0, 0, cv.width, cv.height); cx.restore();
  }
}
var tentativas = 0;
function terminou(txt) {
  if (!ligado && !txt) { sit('sem conexão', false); if (!$('msg').textContent || $('msg').textContent === 'Conectando…') msg('Não consegui conectar.'); return; }
  soltarTudo(); ligado = false; sit('desconectado', false); $('qps').textContent = '';
  if (txt) msg(txt + ' Feche esta janela ou recarregue para tentar de novo.');
}

// ---------------------------------------------------------------- mouse
function pos(ev) {
  var r = cv.getBoundingClientRect();
  return { x: Math.min(Math.max((ev.clientX - r.left) / r.width, 0), 1), y: Math.min(Math.max((ev.clientY - r.top) / r.height, 0), 1) };
}
function mover(ev) {
  if (!ligado) return;
  var p = pos(ev);
  manda({ t: 'mov_abs', x: p.x, y: p.y });
}
cv.addEventListener('pointermove', mover);
cv.addEventListener('pointerdown', function (ev) {
  ev.preventDefault(); cv.focus();
  if (!ligado) return;
  var b = BOTOES[ev.button]; if (!b) return;
  try { cv.setPointerCapture(ev.pointerId); } catch (e) {}
  mover(ev); botoesDescidos[b] = true; manda({ t: 'bot', b: b, baixo: true });
});
cv.addEventListener('pointerup', function (ev) {
  ev.preventDefault();
  var b = BOTOES[ev.button]; if (!b || !botoesDescidos[b]) return;
  mover(ev); delete botoesDescidos[b]; manda({ t: 'bot', b: b, baixo: false });
});
cv.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
cv.addEventListener('auxclick', function (ev) { ev.preventDefault(); });
cv.addEventListener('wheel', function (ev) {
  ev.preventDefault();
  if (!ligado) return;
  var f = ev.deltaMode === 1 ? 40 : ev.deltaMode === 2 ? 800 : 1;
  if (ev.deltaY) manda({ t: 'roda', d: Math.round(-ev.deltaY * f * 1.2), h: false });
  if (ev.deltaX) manda({ t: 'roda', d: Math.round(ev.deltaX * f * 1.2), h: true });
}, { passive: false });

// ---------------------------------------------------------------- teclado
function tecla(ev, baixo) {
  if (!ligado || !ev.code) return;
  ev.preventDefault();
  if (baixo) descidas[ev.code] = true;
  else if (!descidas[ev.code]) return;
  else delete descidas[ev.code];
  manda({ t: 'tecla', code: ev.code, baixo: baixo });
}
cv.addEventListener('keydown', function (ev) { tecla(ev, true); });
cv.addEventListener('keyup', function (ev) { tecla(ev, false); });

function soltarTudo() {
  Object.keys(descidas).forEach(function (c) { manda({ t: 'tecla', code: c, baixo: false }); });
  Object.keys(botoesDescidos).forEach(function (b) { manda({ t: 'bot', b: b, baixo: false }); });
  descidas = {}; botoesDescidos = {};
}
window.addEventListener('blur', soltarTudo);
document.addEventListener('visibilitychange', function () { if (document.hidden) soltarTudo(); else manda({ t: 'pede' }); });

// ---------------------------------------------------------------- botões da barra
$('cheia').onclick = function () {
  var el = document.documentElement;
  if (document.fullscreenElement) { document.exitFullscreen(); return; }
  el.requestFullscreen().then(function () {
    if (navigator.keyboard && navigator.keyboard.lock) navigator.keyboard.lock().catch(function () {});
    toast('Tela cheia: segure Esc para sair.', 'ok'); cv.focus();
  }).catch(function () { toast('Não deu para entrar em tela cheia.', 'erro'); });
};
document.addEventListener('fullscreenchange', function () { setTimeout(ajustar, 50); });
$('sair').onclick = function () {
  soltarTudo(); manda({ t: 'fim' });
  encerrado = true; ligado = false; sit('encerrado', false); msg('Controle encerrado.');
  setTimeout(function () { try { ws.close(); } catch (e) {} window.close(); }, 200);
};
window.addEventListener('beforeunload', function () { soltarTudo(); manda({ t: 'fim' }); });

ajustar();
conectar();

// abre maximizada: ocupa a tela toda (a janela popup nasce pequena em alguns Edge)
(function maximizar(){try{window.moveTo(0,0);window.resizeTo(screen.availWidth,screen.availHeight);}catch(e){}setTimeout(ajustar,100);})();

// a imagem sempre ocupa o espaço todo da janela (mesmo quando a janela muda de tamanho depois de abrir)
try { new ResizeObserver(ajustar).observe($('palco')); } catch (e) {}
setInterval(ajustar, 1000);

// atualização forçada: se o programa deste PC foi atualizado, a janela do Controlar recarrega sozinha
var VERSAO = '1.5.4';
setInterval(function () {
  fetch('/api/estado', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (e) {
    if (e && e.versao && e.versao !== VERSAO) { toast('Atualizado para a versão ' + e.versao + ' ✓ Recarregando…', 'ok'); setTimeout(function () { location.reload(); }, 1200); }
  }).catch(function () {});
}, 5000);
