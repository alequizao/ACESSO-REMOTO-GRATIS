# Alequizão Remoto — desenvolvido por Alequizão (instagram.com/alequizao)
"""Agente do Alequizão Remoto: um mouse e um teclado para vários PCs, ligados por um código.

Uso:  pythonw.exe mouse.py           abre a tela (ou só a janela, se o agente já estiver rodando)
      pythonw.exe mouse.py --fundo   início com o Windows, sem janela

API local (só 127.0.0.1:47932):
  GET  /api/estado
  POST /api/codigo  {"codigo": "..."}   ("" apaga o código)
  POST /api/ligar   {"ligado": true|false}
  POST /api/arranjo {"ordem": [ids da esquerda para a direita]}
  GET  /remoto/<id>                     janela de controle remoto do PC <id>
  GET  /ws/remoto/<id>                  WebSocket: quadros da tela de <id> e entrada para ele
"""
import asyncio
import hashlib
import json
import logging
import logging.handlers
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
if AQUI not in sys.path:
    sys.path.insert(0, AQUI)

from aiohttp import WSMsgType, web  # noqa: E402

import cripto  # noqa: E402
import win_entrada as we  # noqa: E402
from arranjo import Arranjo, y_abs  # noqa: E402
from controle import Alvo, Controle  # noqa: E402
from descoberta import Descoberta, ips_locais  # noqa: E402
from rede import Rede  # noqa: E402
from remoto import PORTA_REMOTO, ClienteRemoto, ServidorRemoto, traduzir  # noqa: E402
from ponte import PONTE  # noqa: E402
import area as area_mod  # noqa: E402
from compartilha import NOME_BASE, Compartilha, pasta_downloads, versao_ok  # noqa: E402

VERSAO = '1.5.4'
FUNDO = '--fundo' in sys.argv
SITE = 'https://alequizao.com/remoto'
URL_ENCONTRO = SITE + '/api/encontro.php'
PORTA_WEB = 47932
PORTA_UDP = 47930
PORTA_TCP = 47931
WEB = os.path.join(AQUI, 'web')
ORIGENS = {f'http://127.0.0.1:{PORTA_WEB}', f'http://localhost:{PORTA_WEB}'}
UA = {'User-Agent': f'AlequizaoMouse/{VERSAO} (Windows)'}  # a Cloudflare barra o User-Agent padrão do urllib
SEM_JANELA = 0x08000000  # CREATE_NO_WINDOW
REGRA_REMOTO = 'Alequizao Mouse (Remoto)'
CHECAR_ATUALIZACAO = 20    # s entre consultas ao manifesto (a 1ª é logo ao iniciar) — atualização forçada quase na hora
ESPERA_OCIOSO = 30         # s no máximo esperando soltar o controle antes de atualizar
RECONECTA_RAPIDO = 1.0     # "nunca desconectar": tenta a cada 1 s nos primeiros 10 s após cair…
RECONECTA_JANELA = 10.0
RECONECTA_LENTO = 3.0      # …e depois a cada 3 s, para sempre

log = logging.getLogger('mouse')


def pasta_padrao():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    return os.environ.get('ALEQUIZAO_MOUSE_PASTA') or os.path.join(base, 'AlequizaoMouse')


def baixar(url, dados=None, timeout=20, cabecalhos=None, ao_pedaco=None):
    h = dict(UA)
    h.update(cabecalhos or {})
    resp = urllib.request.urlopen(urllib.request.Request(url, dados, h), timeout=timeout)
    if ao_pedaco is None:
        return resp.read()
    partes = []
    while True:  # aos pedaços, para a tela mostrar a % do download
        b = resp.read(64 * 1024)
        if not b:
            return b''.join(partes)
        partes.append(b)
        ao_pedaco(len(b))


def versao_maior(a, b):
    return tuple(map(int, a.split('.'))) > tuple(map(int, b.split('.')))


def rede_publica_windows():
    """True se alguma conexão do Windows estiver no perfil 'Pública'."""
    if not we.EH_WINDOWS:
        return False
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command',
                            '(Get-NetConnectionProfile).NetworkCategory'],
                           capture_output=True, text=True, timeout=20, creationflags=SEM_JANELA)
        return 'Public' in r.stdout
    except Exception:
        return False


# ======================================================================== agente
class Agente:
    def __init__(self, pasta, *, porta_tcp=PORTA_TCP, porta_udp=PORTA_UDP, url_encontro=URL_ENCONTRO,
                 destinos=None, fabrica_ganchos=None, porta_remoto=PORTA_REMOTO, fabrica_captura=None,
                 injetor=None, ponte=PONTE, pasta_compartilha=None, area=None):
        self.pasta = pasta
        # ponte na VPS: liga PCs em redes diferentes (qualquer lugar do mundo). Sem VPS (testes) = sem ponte.
        self.ponte = ponte if url_encontro else None
        os.makedirs(pasta, exist_ok=True)
        self.arq_config = os.path.join(pasta, 'config.json')
        self.porta_tcp, self.porta_udp, self.porta_remoto = porta_tcp, porta_udp, porta_remoto
        self.fabrica_captura, self.injetor = fabrica_captura, injetor
        self.url_encontro, self.destinos = url_encontro, destinos
        self.fabrica_ganchos = fabrica_ganchos if fabrica_ganchos is not None else we.Ganchos
        self.cfg = self._ler()
        if not re.fullmatch(r'[0-9a-f]{12}', str(self.cfg.get('meu_id', ''))):
            self.cfg['meu_id'] = secrets.token_hex(6)
        self.cfg['ligado'] = True  # 1.4.1: botão "Compartilhar mouse" oculto; sempre volta ligado
        # 1.5.2: "mouse entre máquinas" começa SEMPRE desativado; o mouse fica só neste PC até ativar
        self.cfg['mouse_entre'] = False
        self.cfg.setdefault('nomes', {})
        self._trava_sinc = threading.Lock()
        # 1ª sincronia: nomes trocados na 1.1.8 (só locais) sobem para o grupo
        self._sinc_pendente = [] if self.cfg.get('sinc_ok') else [{'id': k, 'nome': v} for k, v in (self.cfg.get('apelidos') or {}).items()]
        self.cfg.setdefault('ips', {})  # id → {"ips": [...], "porta": n}: últimos endereços conhecidos
        self.meu_id = self.cfg['meu_id']
        self.nome = (self.cfg.get('meu_nome') or os.environ.get('COMPUTERNAME') or socket.gethostname() or 'PC')[:40]
        a = self.cfg.get('arranjo') or {}
        self.arranjo = Arranjo(a.get('ordem') or [self.meu_id], float(a.get('ts') or 0))
        if self.meu_id not in self.arranjo.ordem:
            self.arranjo.incluir(self.meu_id)
        self.ativo = Arranjo(list(self.arranjo.ordem))  # só os PCs online: é o que o mouse usa
        self.controle = Controle(self.meu_id, self.ativo)
        self.alvo = Alvo(self.meu_id, self.ativo)
        self.tela = self._tela()
        self.rede = None
        self.descoberta = None
        self.ganchos = None
        self.remoto = None        # ServidorRemoto (este PC pode ser controlado)
        self.vendo = {}           # id → nome dos PCs que ESTE PC está controlando pela janela
        self.atualizando = None   # versão que está sendo instalada
        self.aviso_tela = None
        self._caiu = {}           # id → monotonic de quando a conexão caiu
        self._tentou = {}         # id → monotonic da última tentativa de reconexão
        self.rede_publica = False
        self.aviso = ''
        self.loop = None
        self._tarefas = set()
        self._discando = set()
        self._injetadas = {}   # teclas/botões que injetei e ainda estão "descidos" (alvo)
        self._volta = None     # onde o ponteiro estava quando saiu para outro PC
        self._trava = asyncio.Lock()
        self.icone = None         # bandeja (avisos de arquivo recebido)
        self.progresso = None     # {"fase": "baixando"|"instalando"|"reiniciando", "pct": n} da atualização
        # 1.4.0: Downloads\Alequizão Remoto\<PC>\ espelhada + área de transferência entre os PCs
        if pasta_compartilha is None:
            pasta_compartilha = (os.path.join(pasta_downloads(), NOME_BASE) if url_encontro
                                 else os.path.join(pasta, 'compartilhado'))  # testes: nada no Downloads de verdade
        self.compartilha = Compartilha(pasta_compartilha, pasta, self._pares_compartilha, self._discar_arquivo,
                                       area=area if area is not None else area_mod.criar(),
                                       avisar=self._avisar, cfg=self.cfg, gravar_cfg=self._gravar)
        self._gravar()

    # ---------------------------------------------------------------- config
    def _ler(self):
        try:
            with open(self.arq_config, encoding='utf-8') as f:
                c = json.load(f)
            return c if isinstance(c, dict) else {}
        except Exception:
            return {}

    def _gravar(self):
        self.cfg['arranjo'] = {'ordem': self.arranjo.ordem, 'ts': self.arranjo.ts}
        tmp = self.arq_config + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.cfg, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.arq_config)

    @property
    def tem_codigo(self):
        return bool(self.cfg.get('chave') and self.cfg.get('id_grupo'))

    @staticmethod
    def _tela():
        try:
            return list(we.tela_virtual())
        except Exception:
            return [0, 0, 1920, 1080]

    # ---------------------------------------------------------------- ciclo de vida
    async def iniciar(self):
        self.loop = asyncio.get_running_loop()
        if self.tem_codigo and self.cfg['ligado']:
            await self._ligar_rede()
        self._criar(self._laco_reconexao())
        self._criar(self._laco_perfil())
        self._criar(self._laco_vigia())
        try:
            await asyncio.to_thread(os.makedirs, self.compartilha.base, exist_ok=True)
        except OSError as e:
            log.warning('pasta %s: %s', self.compartilha.base, e)
        self.compartilha.iniciar()

    async def parar(self):
        await self.compartilha.parar()
        await self._desligar_rede()
        for t in list(self._tarefas):
            t.cancel()

    def _criar(self, coro):
        t = asyncio.ensure_future(coro)
        self._tarefas.add(t)
        t.add_done_callback(self._tarefas.discard)
        return t

    async def _ligar_rede(self):
        async with self._trava:
            if self.rede is not None:
                return
            chave = bytes.fromhex(self.cfg['chave'])
            grupo = self.cfg['id_grupo']
            self.tela = self._tela()
            rede = Rede(chave, grupo, self.meu_id, self.nome, self.tela, self.porta_tcp, versao=VERSAO,
                        ponte=self.ponte)
            rede.ao_receber, rede.ao_entrar, rede.ao_sair = self._recebeu, self._entrou, self._saiu
            rede.ao_mudo = self._mudo
            try:
                await rede.iniciar()
            except OSError as e:
                self.aviso = f'Não consegui abrir a porta {self.porta_tcp}: {e}'
                log.error(self.aviso)
                return
            porta_real = rede._servidor.sockets[0].getsockname()[1] if rede._servidor else self.porta_tcp
            desc = Descoberta(grupo, self.meu_id, self.nome, porta_real, self.url_encontro, self.porta_udp,
                              destinos=self.destinos)
            desc.ao_achar = lambda id, info: self._discar(id, info)
            try:
                await desc.iniciar()
            except OSError as e:
                self.aviso = f'Descoberta na rede local indisponível: {e}'
                log.warning(self.aviso)
                desc = None
            self.rede, self.descoberta = rede, desc
            await self._ligar_remoto(chave, grupo)
            if self.remoto:
                self.remoto.ao_arquivo = self.compartilha.receber
            self._ligar_ganchos()
            self.aviso = '' if desc else self.aviso
            log.info('rede ligada (grupo %s…, porta %s)', grupo[:6], porta_real)

    async def _ligar_remoto(self, chave, grupo):
        srv = ServidorRemoto(chave, grupo, self.meu_id, self.nome, VERSAO, self.porta_remoto,
                             fabrica_captura=self.fabrica_captura, injetor=self.injetor, ponte=self.ponte)
        srv.ao_inicio, srv.ao_fim = self._remoto_inicio, self._remoto_fim
        try:
            await srv.iniciar()
        except OSError as e:
            log.warning('controle remoto indisponível (porta %s): %s', self.porta_remoto, e)
            return
        self.remoto = srv

    def _remoto_inicio(self, id, nome):
        # sem faixa "Controlado por …" na tela do PC controlado (pedido do usuário: são todos PCs dele)
        log.info('controle remoto iniciado por %s', nome)
        self._atualizar_ativo()

    def _remoto_fim(self, id):
        if self.aviso_tela is not None:  # quem veio de versão antiga com a faixa aberta: some
            threading.Thread(target=self.aviso_tela.esconder, daemon=True).start()
        self._atualizar_ativo()

    async def _desligar_rede(self):
        async with self._trava:
            if self.remoto:
                await self.remoto.parar()
                self.remoto = None
            self._desligar_ganchos()
            self._local({'mostrar': True})
            self.controle.alvo = None
            self._soltar_injetadas()
            self.alvo.controlador = None
            if self.descoberta:
                self.descoberta.parar()
            if self.rede:
                await self.rede.parar()
            self.rede = self.descoberta = None
            self._atualizar_ativo()

    def _ligar_ganchos(self):
        if self.ganchos is not None:
            return
        cs = self.loop.call_soon_threadsafe
        try:
            g = self.fabrica_ganchos(
                lambda pos, d: cs(self._ev_mov, pos, d),
                lambda b, baixo: cs(self._ev_botao, b, baixo),
                lambda d, h: cs(self._ev_roda, d, h),
                lambda vk, sc, ext, baixo: cs(self._ev_tecla, vk, sc, ext, baixo),
                lambda: cs(self._ev_emergencia),
                lambda: cs(self._ev_fisico))
            g.iniciar()
            self.ganchos = g
        except (RuntimeError, OSError) as e:
            log.warning('ganchos indisponíveis: %s', e)
            if we.EH_WINDOWS:
                self.aviso = 'Não consegui capturar o mouse neste PC.'

    def _desligar_ganchos(self):
        if self.ganchos is not None:
            try:
                self.ganchos.parar()
            except Exception:
                pass
            self.ganchos = None

    # ---------------------------------------------------------------- descoberta e conexão
    def _discar(self, id, info):
        if id == self.meu_id or self.rede is None or id in self._discando or id in self.rede.conectados():
            return
        self._discando.add(id)
        self._tentou[id] = time.monotonic()
        rede = self.rede

        async def disca():
            try:
                if await rede.conectar(id, info.get('ips', []), int(info.get('porta', PORTA_TCP))):
                    ip = (rede.conectados().get(id) or {}).get('ip')
                    ips = [ip] if ip else []
                    ips += [i for i in info.get('ips', []) if i not in ips]
                    novo = {'ips': ips[:6], 'porta': int(info.get('porta', PORTA_TCP))}
                    if self.cfg['ips'].get(id) != novo:  # lembra para reconectar mesmo sem descoberta
                        self.cfg['ips'][id] = novo
                        self._gravar()
            except Exception as e:
                log.info('discar %s: %s', id, e)
            finally:
                self._discando.discard(id)
        self._criar(disca())

    def _enderecos(self):
        """Todos os PCs que sei alcançar: os achados agora (UDP/VPS) e os lembrados de antes."""
        todos = {}
        for id, info in (self.cfg.get('ips') or {}).items():
            todos[id] = {'ips': list(info.get('ips') or []), 'porta': info.get('porta', PORTA_TCP)}
        if self.descoberta:
            for id, info in self.descoberta.pares().items():
                velho = todos.get(id, {}).get('ips', [])
                todos[id] = {'ips': list(info.get('ips', [])) + [i for i in velho if i not in info.get('ips', [])],
                             'porta': info.get('porta', PORTA_TCP)}
        for id, c in self._conectados().items():  # IP da conexão de pé vai na frente
            if c.get('ip') and id in todos:
                todos[id]['ips'] = [c['ip']] + [i for i in todos[id]['ips'] if i != c['ip']]
        todos.pop(self.meu_id, None)
        return todos

    def _lembrar_enderecos(self):
        novos = {id: {'ips': i['ips'][:6], 'porta': i['porta']} for id, i in self._enderecos().items() if i['ips']}
        if novos != self.cfg.get('ips'):
            self.cfg['ips'] = novos
            self._gravar()

    async def _laco_reconexao(self):
        """Nunca desconectar: PC do grupo que caiu é discado de novo (1 s nos primeiros 10 s, depois 3 s)."""
        ultimo_lembrar = 0.0
        while True:
            await asyncio.sleep(RECONECTA_RAPIDO / 2)
            if not self.rede:
                continue
            agora = time.monotonic()
            on = self._conectados()
            for id, info in self._enderecos().items():
                if id in on or (not info['ips'] and not self.ponte):
                    continue
                caiu = self._caiu.setdefault(id, agora)
                passo = RECONECTA_RAPIDO if agora - caiu < RECONECTA_JANELA else RECONECTA_LENTO
                if agora - self._tentou.get(id, 0) >= passo:
                    self._discar(id, info)
            if agora - ultimo_lembrar > 30:
                ultimo_lembrar = agora
                try:
                    self._lembrar_enderecos()
                except Exception as e:
                    log.info('lembrar endereços: %s', e)

    async def _laco_vigia(self):
        """Vigia: religa a rede se ela parar, segura o Windows acordado e redescobre ao voltar
        da suspensão ou ao trocar de rede."""
        ultimo_rel, ultimo_mono = time.time(), time.monotonic()
        meus = None
        acordado = None
        while True:
            await asyncio.sleep(2)
            try:
                rel, mono = time.time(), time.monotonic()
                pulou = (rel - ultimo_rel) - (mono - ultimo_mono) > 5 or mono - ultimo_mono > 10
                ultimo_rel, ultimo_mono = rel, mono
                querer = bool(self.tem_codigo and self.cfg['ligado'])
                if querer and not self._rede_viva():
                    log.warning('rede parada: religando')
                    await self._desligar_rede()
                    await self._ligar_rede()
                if acordado != querer:
                    acordado = querer
                    manter_acordado(querer)
                agora_ips = await asyncio.to_thread(_ips_seguro)
                if pulou or (meus is not None and agora_ips != meus):
                    log.info('voltou da suspensão ou trocou de rede: redescobrindo')
                    self._tentou.clear()
                    self._caiu = {i: mono for i in self._caiu}
                    if self.descoberta:
                        self.descoberta.agora()
                meus = agora_ips
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception('vigia')

    def _rede_viva(self):
        r = self.rede
        if r is None:
            return False
        srv = getattr(r, '_servidor', None)
        if srv is None or not srv.is_serving():
            return False
        return any(not t.done() for t in getattr(r, '_tarefas', ()))

    async def _laco_perfil(self):
        while True:
            self.rede_publica = await asyncio.to_thread(rede_publica_windows)
            await asyncio.sleep(60)

    def _entrou(self, id, ola):
        self.cfg['nomes'][id] = str(ola.get('nome', ''))[:40]
        if id not in self.arranjo.ordem:
            self.arranjo.incluir(id)
            self.arranjo.ts = time.time()
        self._gravar()
        self._atualizar_ativo()
        self.rede.enviar(id, self._msg_arranjo())
        self._espalhar_arranjo()

    def _mudo(self, id):
        """Sem batimento há 3 s: por segurança o mouse volta para casa (a conexão segue tentando)."""
        self._executar(self.controle.perdeu(id))
        if self.alvo.controlador == id:
            self.alvo.liberado(id)
            self._soltar_injetadas()
        self._atualizar_ativo()

    def _saiu(self, id):
        self._caiu[id] = time.monotonic()
        self._tentou.pop(id, None)
        self._executar(self.controle.perdeu(id))
        if self.alvo.controlador == id:
            self.alvo.liberado(id)
            self._soltar_injetadas()
        self._atualizar_ativo()

    def _conectados(self):
        return self.rede.conectados() if self.rede else {}

    # ---------------------------------------------------------------- pastas e área de transferência (1.4.0)
    def nome_de(self, i, on=None, pares=None):
        on = self._conectados() if on is None else on
        pares = (self.descoberta.pares() if self.descoberta else {}) if pares is None else pares
        nome = (on.get(i) or {}).get('nome') or (pares.get(i) or {}).get('nome') or self.cfg['nomes'].get(i) or i
        return (self.cfg.get('apelidos') or {}).get(i) or nome

    def _pares_compartilha(self):
        """PCs online que já entendem pastas/área de transferência (1.4.0+); os antigos ficam de fora."""
        on = self._conectados()
        return {i: {'nome': self.nome_de(i, on), 'versao': c.get('versao')} for i, c in on.items()
                if versao_ok(c.get('versao'))}

    async def _discar_arquivo(self, id):
        if not self.tem_codigo:
            return None
        cli = ClienteRemoto(bytes.fromhex(self.cfg['chave']), self.cfg['id_grupo'], self.meu_id, self.nome,
                            VERSAO, extra={'arquivo': True})
        if not await cli.conectar(self.ips_de(id), self.porta_remoto, para=id, ponte=self.ponte):
            return None
        return cli.r, cli.w, cli.sessao

    def _avisar(self, titulo, txt):
        if self.icone is not None:
            try:
                self.icone.notify(txt, titulo)
            except Exception as e:
                log.info('aviso na bandeja: %s', e)

    def _atualizar_ativo(self):
        on = self._conectados()
        self.ativo.ordem[:] = [i for i in self.arranjo.ordem if i == self.meu_id or i in on]
        if self.ganchos is not None:
            self.ganchos.capturando = self.controle.alvo is not None
            self.ganchos.sendo_controlado = (self.alvo.controlador is not None
                                             or bool(self.remoto and self.remoto.ativo))

    # ---------------------------------------------------------------- arranjo
    def _msg_arranjo(self):
        return {'t': 'arranjo', 'ordem': list(self.arranjo.ordem), 'ts': self.arranjo.ts}

    def _espalhar_arranjo(self):
        for id in self._conectados():
            self.rede.enviar(id, self._msg_arranjo())

    def _completar_arranjo(self):
        """Garante que eu e todos os conectados estejam na fileira; True se mudou."""
        faltam = [i for i in [self.meu_id, *self._conectados()] if i not in self.arranjo.ordem]
        for i in faltam:
            self.arranjo.incluir(i)
        if faltam:
            self.arranjo.ts = time.time()
        return bool(faltam)

    def definir_arranjo(self, ordem):
        if (not isinstance(ordem, list) or not ordem or len(ordem) > 32 or len(set(ordem)) != len(ordem)
                or not all(isinstance(i, str) and re.fullmatch(r'[0-9a-f]{12}', i) for i in ordem)):
            raise ValueError('ordem inválida')
        self.arranjo.mesclar(ordem, max(time.time(), self.arranjo.ts + 0.001))
        self._completar_arranjo()
        self._gravar()
        self._atualizar_ativo()
        if self.rede:
            self._espalhar_arranjo()

    # ---------------------------------------------------------------- mensagens recebidas
    def _recebeu(self, id, msg):
        try:
            self._tratar(id, msg)
        except Exception:
            log.exception('mensagem de %s: %r', id, msg)

    def _tratar(self, id, msg):
        t = msg.get('t')
        if t == 'arranjo':
            ordem, ts = msg.get('ordem'), msg.get('ts')
            if isinstance(ordem, list) and all(isinstance(i, str) for i in ordem) and isinstance(ts, (int, float)):
                mudou = self.arranjo.mesclar(ordem[:32], float(ts))
                if self._completar_arranjo():
                    self._espalhar_arranjo()
                if mudou:
                    log.info('arranjo novo: %s', self.arranjo.ordem)
                self._gravar()
                self._atualizar_ativo()
        elif t == 'entra':
            lado, y = msg.get('lado'), msg.get('y')
            if lado not in ('esq', 'dir') or not isinstance(y, (int, float)):
                return
            if self.controle.alvo is not None:  # eu estava controlando outro: largo
                self._executar(self.controle.emergencia())
            self._soltar_injetadas()
            x, yy = self.alvo.entrou(id, lado, float(y), self.tela)
            log.info('entra de %s pela %s', id, lado)
            self._local({'por': (x, yy)})
        elif t == 'saiu':
            lado, y = msg.get('lado'), msg.get('y')
            if lado in ('esq', 'dir') and isinstance(y, (int, float)):
                self._executar(self.controle.saiu(id, lado, float(y)))
        elif t == 'solta':
            self._executar(self.controle.solta(id))
            if self.alvo.controlador == id:
                self.alvo.liberado(id)
                self._soltar_injetadas()
        elif id == self.alvo.controlador and we.EH_WINDOWS:
            self._injetar(id, t, msg)
        self._atualizar_ativo()

    def _injetar(self, id, t, msg):
        if t == 'mov':
            dx, dy = int(msg.get('dx', 0)), int(msg.get('dy', 0))
            x, y = we.pos_cursor()
            we.injetar_mov(dx, dy)
            saiu = self.alvo.apos_mov((x + dx, y + dy), (dx, dy), self.tela)
            if saiu:
                self._soltar_injetadas()
                self.rede.enviar(id, saiu)
        elif t == 'bot':
            b, baixo = msg.get('b'), bool(msg.get('baixo'))
            if b in ('e', 'd', 'm', 'x1', 'x2'):
                we.injetar_botao(b, baixo)
                self._marcar(('b', b), baixo, None)
        elif t == 'roda':
            we.injetar_roda(int(msg.get('d', 0)), bool(msg.get('h')))
        elif t == 'tecla':
            vk, scan, ext, baixo = int(msg['vk']), int(msg.get('scan', 0)), bool(msg.get('ext')), bool(msg.get('baixo'))
            we.injetar_tecla(vk, scan, ext, baixo)
            self._marcar(('t', vk), baixo, (scan, ext))

    def _marcar(self, chave, baixo, extra):
        if baixo:
            self._injetadas[chave] = extra
        else:
            self._injetadas.pop(chave, None)

    def _soltar_injetadas(self):
        """Solta teclas/botões que o outro PC deixou apertados aqui."""
        pend, self._injetadas = self._injetadas, {}
        if not we.EH_WINDOWS:
            return
        for (tipo, k), extra in pend.items():
            try:
                if tipo == 'b':
                    we.injetar_botao(k, False)
                else:
                    we.injetar_tecla(k, extra[0], extra[1], False)
            except Exception:
                pass

    # ---------------------------------------------------------------- entrada física (thread do gancho → loop)
    def _ev_mov(self, pos, delta):
        if self.controle.alvo is None:
            if not self.cfg.get('mouse_entre'):
                return  # mouse entre máquinas desativado: a borda não leva o mouse a outro PC
            if self.vendo:
                return  # janela de controle remoto aberta: a borda não leva o mouse a outro PC
            self.tela = self._tela()
        self._executar(self.controle.mov_local(pos, delta, self.tela), pos=pos)

    def _ev_botao(self, b, baixo):
        self._executar(self.controle.botao_local(b, baixo))

    def _ev_roda(self, d, h):
        self._executar(self.controle.roda_local(d, h))

    def _ev_tecla(self, vk, scan, ext, baixo):
        self._executar(self.controle.tecla_local(vk, scan, ext, baixo))

    def _ev_emergencia(self):
        log.info('emergência: Ctrl+Alt+Home')
        self._executar(self.controle.emergencia())
        self._local({'mostrar': True})
        self._ev_fisico()

    def definir_mouse_entre(self, ativo):
        """Liga/desliga a passagem do mouse pela borda. Desligar devolve o ponteiro para este PC na hora."""
        self.cfg['mouse_entre'] = bool(ativo)
        if not ativo and self.controle.alvo is not None:
            self._executar(self.controle.emergencia())
        log.info('mouse entre máquinas: %s', 'ativado' if ativo else 'desativado')
        self._atualizar_ativo()

    def _ev_fisico(self):
        if self.remoto:
            self.remoto.fisico()
        ctl = self.alvo.controlador
        msg = self.alvo.local_fisico()
        if msg:
            log.info('entrada física local: retomando o ponteiro')
            if self.rede:
                self.rede.enviar(ctl, msg)
            self._soltar_injetadas()
        self._atualizar_ativo()

    # ---------------------------------------------------------------- execução das ações
    def _executar(self, acoes, pos=None):
        for dest, msg in acoes:
            if dest == 'local':
                if msg.get('ocultar') and pos is not None:
                    tx, ty, w, h = self.tela
                    px = min(max(pos[0], tx + 20), tx + w - 21)
                    self._volta = (px, min(max(pos[1], ty), ty + h - 1))
                self._local(msg)
            elif self.rede:
                self._enviar(dest, msg)
        if acoes:
            self._atualizar_ativo()

    def _enviar(self, dest, msg):
        # 1.1: cada movimento sai na hora (sem juntar), com TCP_NODELAY na conexão
        if not self.rede.enviar(dest, msg):
            log.info('envio para %s falhou (%s)', dest, msg.get('t'))

    def _local(self, msg):
        try:
            if msg.get('ocultar'):
                tx, ty, w, h = self.tela
                we.ocultar_cursor(estacionar=(tx + w // 2, ty + h // 2))
            elif msg.get('mostrar'):
                we.mostrar_cursor()
                if 'lado' in msg:
                    tx, _, w, _ = self.tela
                    x = tx + 1 if msg['lado'] == 'esq' else tx + w - 2
                    we.por_cursor(x, y_abs(msg.get('y', 0.5), self.tela))
                elif self._volta is not None:
                    we.por_cursor(*self._volta)
                self._volta = None
            elif 'por' in msg:
                we.por_cursor(*msg['por'])
        except RuntimeError:
            pass  # fora do Windows (testes)
        except Exception:
            log.exception('ação local %r', msg)

    # ---------------------------------------------------------------- API
    def estado(self):
        on = self._conectados()
        pares = self.descoberta.pares() if self.descoberta else {}
        ids = [i for i in self.arranjo.ordem if i != self.meu_id]
        ids += [i for i in list(on) + list(pares) if i not in ids and i != self.meu_id]
        pcs = []
        for i in ids:
            nome = self.nome_de(i, on, pares)
            pcs.append({'id': i, 'nome': nome, 'online': i in on, 'ip': _ip_rede(self.ips_de(i)),
                        'latencia_ms': (on.get(i) or {}).get('latencia_ms'),
                        'via': (on.get(i) or {}).get('via'),
                        'vendo': i in self.vendo,
                        'compartilha': i in on and versao_ok((on.get(i) or {}).get('versao')),
                        'pasta': self.compartilha.pastas.get(i)})
        return {
            'versao': VERSAO,
            'ligado': bool(self.cfg['ligado']),
            'mouse_entre': bool(self.cfg.get('mouse_entre')),
            'tem_codigo': self.tem_codigo,
            'aviso_curto': bool(self.tem_codigo and self.cfg.get('curto')),
            'meu': {'id': self.meu_id, 'nome': self.nome, 'tela': self.tela, 'ip': _ip_rede(_ips_seguro())},
            'pcs': pcs,
            'arranjo': list(self.arranjo.ordem),
            'rede_publica': bool(self.rede_publica),
            'controlando': self.controle.alvo,
            'controlado_por': self.alvo.controlador,
            'remoto_por': self.remoto.ativo if self.remoto else None,
            'vendo': list(self.vendo.values()),
            'atualizando': self.atualizando,
            'progresso': self.progresso,
            'compartilha': self.compartilha.estado(),
            'aviso': self.aviso,
        }

    def ocioso(self):
        """Nada em uso agora (pode reiniciar para atualizar sem atrapalhar ninguém)."""
        return (self.controle.alvo is None and self.alvo.controlador is None and not self.vendo
                and not (self.remoto and self.remoto.ativo))

    def ips_de(self, id):
        """IPs para chegar ao PC `id`: o da conexão que já está de pé primeiro, depois os da descoberta."""
        ips = []
        ip = (self._conectados().get(id) or {}).get('ip')
        if ip:
            ips.append(ip)
        if self.descoberta:
            ips += [i for i in (self.descoberta.pares().get(id) or {}).get('ips', []) if i not in ips]
        return ips

    async def definir_codigo(self, codigo):
        codigo = str(codigo or '')
        await self._desligar_rede()
        if not codigo.strip():
            for k in ('chave', 'id_grupo', 'curto'):
                self.cfg.pop(k, None)
            self._gravar()
            log.info('código apagado')
            return
        if len(codigo) > 200:
            raise ValueError('código grande demais')
        chave, grupo = await asyncio.to_thread(cripto.derivar, codigo)
        self.cfg.update(chave=chave.hex(), id_grupo=grupo, curto=cripto.codigo_curto(codigo), ligado=True)
        self.cfg['nomes'] = {}
        self.arranjo.ordem[:] = [self.meu_id]
        self.arranjo.ts = 0.0
        self._gravar()
        log.info('código novo gravado (grupo %s…)', grupo[:6])
        await self._ligar_rede()

    async def renomear(self, id, nome):
        """Renomeia qualquer PC do grupo: vale na hora aqui e, pela sincronia (3 s), em todos os PCs."""
        self.mudar_nome(id, nome)
        with self._trava_sinc:
            self._sinc_pendente.append({'id': id, 'nome': re.sub(r'\s+', ' ', str(nome or '')).strip()[:40]})
        ACORDAR_SINC.set()
        log.info('nome de %s: %r', id, nome)

    def mudar_nome(self, id, nome):
        """Aplica um nome sem religar nada (nunca derruba conexão). Vazio volta ao nome original."""
        nome = re.sub(r'\s+', ' ', str(nome or '')).strip()[:40]
        ap = self.cfg.setdefault('apelidos', {})
        if ap.get(id, '') == nome:
            return False
        if nome:
            ap[id] = nome
        else:
            ap.pop(id, None)
        if id == self.meu_id:
            self.cfg['meu_nome'] = nome
            self.nome = (nome or os.environ.get('COMPUTERNAME') or socket.gethostname() or 'PC')[:40]
        self._gravar()
        return True

    def aplicar_sinc(self, resp):
        """Resposta do sinc.php: nomes do grupo (iguais em todos os PCs) e versão publicada."""
        nomes = resp.get('nomes') if isinstance(resp.get('nomes'), dict) else {}
        with self._trava_sinc:
            if self._sinc_pendente:
                return  # ainda mandando uma troca nossa: não desfaz
        for id in list((self.cfg.get('apelidos') or {}).keys()):
            if id not in nomes:
                self.mudar_nome(id, '')
        for id, nome in nomes.items():
            if re.fullmatch(r'[0-9a-f]{12}', str(id)):
                self.mudar_nome(id, nome)
        v = str(resp.get('versao') or '')
        if re.fullmatch(r'\d+\.\d+\.\d+', v) and versao_maior(v, VERSAO):
            ACORDAR_ATUALIZACAO.set()

    async def ligar(self, ligado):
        self.cfg['ligado'] = bool(ligado)
        self._gravar()
        if ligado and self.tem_codigo:
            await self._ligar_rede()
        elif not ligado:
            await self._desligar_rede()
        log.info('ligado=%s', ligado)


# ======================================================================== ponte janela ↔ PC controlado
async def _fechar_cliente(cli, tarefas):
    await asyncio.gather(*tarefas, return_exceptions=True)
    await cli.fechar()


async def ponte_remota(agente, id, ws):
    """Liga a janela /remoto/<id> (WebSocket local) ao PC <id> pela porta 47933.

    Nunca desconecta sozinha: se a conexão com o PC cair, avisa "Reconectando…" e tenta de novo
    (1 s nos primeiros 10 s, depois 3 s) até conseguir ou até a janela ser fechada.
    """
    async def diz(msg):
        try:
            await ws.send_json(msg)
        except Exception:
            pass

    if not agente.tem_codigo or agente.rede is None:
        await diz({'t': 'erro', 'txt': 'O Alequizão Remoto está desligado neste PC.'})
        return
    nome = (agente._conectados().get(id) or {}).get('nome') or agente.cfg['nomes'].get(id) or id
    entrada = asyncio.Queue()
    fechou = asyncio.Event()

    async def da_janela():
        try:
            async for m in ws:
                if m.type == WSMsgType.TEXT:
                    try:
                        msg = traduzir(json.loads(m.data))
                    except ValueError:
                        continue
                    if msg is None:
                        continue
                    if msg['t'] == 'fim':
                        break
                    entrada.put_nowait(msg)
                elif m.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                    break
        finally:
            fechou.set()

    leitor = asyncio.ensure_future(da_janela())
    agente.vendo[id] = nome
    agente._atualizar_ativo()
    await diz({'t': 'conectando', 'nome': nome})
    caiu_em, conectou_antes = time.monotonic(), False
    motivo_fim = None  # 1.5.3: o PC encerrou (ex.: outro assumiu) → não reconecta
    try:
        while not fechou.is_set() and not ws.closed:
            cli = ClienteRemoto(bytes.fromhex(agente.cfg['chave']), agente.cfg['id_grupo'], agente.meu_id,
                                agente.nome, VERSAO)
            ips = agente.ips_de(id) if agente.cfg.get('chave') else []
            ok = (bool(ips) or bool(agente.ponte)) and await cli.conectar(ips, agente.porta_remoto, para=id,
                                                                        ponte=agente.ponte)
            if not ok:
                if time.monotonic() - caiu_em > 20 and not conectou_antes:
                    await diz({'t': 'aviso', 'txt': f'Ainda tentando {nome}: ele precisa estar ligado, na versão '
                                                    f'1.3 ou mais nova e com internet (ou na mesma rede).'})
                    caiu_em = time.monotonic()
                passo = RECONECTA_RAPIDO if time.monotonic() - caiu_em < RECONECTA_JANELA else RECONECTA_LENTO
                try:
                    await asyncio.wait_for(fechou.wait(), passo)
                except asyncio.TimeoutError:
                    pass
                continue
            conectou_antes = True
            while not entrada.empty():  # o que ficou da conexão anterior não vale mais
                entrada.get_nowait()
            await diz({'t': 'conectado', 'nome': cli.ola.get('nome') or nome})

            async def do_pc():
                while True:
                    tipo, dado = await cli.receber()
                    if tipo == 'msg' and dado.get('t') == 'fim':
                        nonlocal motivo_fim
                        motivo_fim = str(dado.get('txt') or 'O PC encerrou a conexão.')[:200]
                        return
                    if tipo == 'img':
                        await ws.send_bytes(dado)
                    else:
                        await ws.send_json(dado)

            async def para_pc():
                while True:
                    if not cli.enviar(await entrada.get()):
                        return

            tarefas = [asyncio.ensure_future(do_pc()), asyncio.ensure_future(para_pc()),
                       asyncio.ensure_future(fechou.wait())]
            try:
                await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
            finally:  # também se o aiohttp cancelar esta tarefa ao fechar a janela
                for t in tarefas:
                    t.cancel()
                await asyncio.shield(_fechar_cliente(cli, tarefas))
            erro = tarefas[0].exception() if not tarefas[0].cancelled() else None
            if ws.closed or motivo_fim:
                fechou.set()
            if fechou.is_set():
                break
            log.info('controle remoto de %s caiu (%s): reconectando', nome, erro)
            caiu_em = time.monotonic()
            await diz({'t': 'reconectando', 'txt': f'Reconectando a {nome}…'})
    finally:
        leitor.cancel()
        if agente.vendo.get(id) == nome:
            agente.vendo.pop(id, None)
        agente._atualizar_ativo()
        try:
            await diz({'t': 'fim', 'txt': motivo_fim or f'Conexão com {nome} encerrada.', 'assumido': bool(motivo_fim)})
            await ws.close()
        except Exception:
            pass


# ======================================================================== servidor web local
def criar_app(agente):
    @web.middleware
    async def guarda(req, handler):
        # só a própria tela (ou um cliente sem Origin, como curl) pode mandar comandos
        if req.method == 'POST':
            origem = req.headers.get('Origin')
            if origem and origem not in ORIGENS:
                return web.json_response({'erro': 'origem recusada'}, status=403)
            if req.path == '/api/enviar':  # arquivo arrastado na tela: corpo cru, só da própria tela
                if origem not in ORIGENS:
                    return web.json_response({'erro': 'origem recusada'}, status=403)
            elif req.content_type != 'application/json':
                return web.json_response({'erro': 'use JSON'}, status=415)
        resp = await handler(req)
        if req.path.startswith('/api/') or req.path in ('/', '/index.html') or req.path.startswith('/remoto/'):
            resp.headers['Cache-Control'] = 'no-store'
        return resp

    async def corpo(req):
        try:
            d = await req.json()
        except Exception:
            raise web.HTTPBadRequest(text='{"erro":"JSON inválido"}', content_type='application/json')
        if not isinstance(d, dict):
            raise web.HTTPBadRequest(text='{"erro":"JSON inválido"}', content_type='application/json')
        return d

    async def r_estado(req):
        return web.json_response(agente.estado())

    async def r_codigo(req):
        d = await corpo(req)
        try:
            await agente.definir_codigo(d.get('codigo', ''))
        except ValueError as e:
            return web.json_response({'erro': str(e)}, status=400)
        return web.json_response({'ok': True, **agente.estado()})

    async def r_mouse_entre(req):
        d = await corpo(req)
        agente.definir_mouse_entre(bool(d.get('ativo')))
        return web.json_response({'ok': True, **agente.estado()})

    async def r_ligar(req):
        d = await corpo(req)
        await agente.ligar(bool(d.get('ligado')))
        return web.json_response({'ok': True, **agente.estado()})

    async def r_nome(req):
        d = await corpo(req)
        id = str(d.get('id') or '')
        if not re.fullmatch(r'[0-9a-f]{12}', id):
            return web.json_response({'erro': 'PC inválido'}, status=400)
        await agente.renomear(id, d.get('nome'))
        return web.json_response({'ok': True, **agente.estado()})

    async def r_atualizar(req):
        """Botão "Buscar atualização": confere o manifesto agora; se houver versão nova, instala na hora."""
        try:
            man = json.loads((await asyncio.to_thread(
                baixar, f'{SITE}/manifesto.json?t={int(time.time())}')).decode())
        except Exception as e:
            return web.json_response({'erro': f'sem acesso ao site ({e})'}, status=502)
        nova = str(man.get('versao', ''))
        if nova and versao_maior(nova, VERSAO):
            ACORDAR_ATUALIZACAO.set()
            return web.json_response({'ok': True, 'nova': nova, 'versao': VERSAO})
        return web.json_response({'ok': True, 'nova': None, 'versao': VERSAO})

    async def r_abrir_pasta(req):
        """Abre no Explorer a pasta compartilhada de um PC (ou a pasta Alequizão Remoto inteira)."""
        d = await corpo(req)
        id = str(d.get('id') or '')
        if id and not re.fullmatch(r'[0-9a-f]{12}', id):
            return web.json_response({'erro': 'PC inválido'}, status=400)
        try:
            pasta = await asyncio.to_thread(agente.compartilha.pasta_de, id, agente.nome_de(id)) if id \
                else agente.compartilha.base
            await asyncio.to_thread(os.makedirs, pasta, exist_ok=True)
            if hasattr(os, 'startfile'):
                os.startfile(pasta)
        except OSError as e:
            return web.json_response({'erro': str(e)}, status=500)
        return web.json_response({'ok': True, 'pasta': pasta})

    async def r_compartilhar(req):
        d = await corpo(req)
        for chave, cfg in (('area', 'area_transf'), ('pastas', 'sinc_pastas')):
            if chave in d:
                agente.cfg[cfg] = bool(d[chave])
        agente._gravar()
        return web.json_response({'ok': True, **agente.estado()})

    async def r_enviar(req):
        """Arquivo arrastado em cima de um PC na tela: grava na pasta dele; a sincronia manda sozinha."""
        id = req.query.get('id', '')
        nome = os.path.basename(str(req.query.get('nome') or '').replace('\\', '/'))
        from compartilha import ignorar, parte_ok
        if not re.fullmatch(r'[0-9a-f]{12}', id) or not parte_ok(nome) or ignorar(nome):
            return web.json_response({'erro': 'arquivo ou PC inválido'}, status=400)
        pasta = await asyncio.to_thread(agente.compartilha.pasta_de, id, agente.nome_de(id))
        base, ext = os.path.splitext(nome)
        final, n = os.path.join(pasta, nome), 2
        while os.path.exists(final):  # não sobrescreve: "foto (2).jpg"
            final, n = os.path.join(pasta, f'{base} ({n}){ext}'), n + 1
        tmp = final + '.alqtmp'
        try:
            with open(tmp, 'wb') as f:
                async for pedaco in req.content.iter_chunked(256 * 1024):
                    await asyncio.to_thread(f.write, pedaco)
            os.replace(tmp, final)
        except Exception as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return web.json_response({'erro': str(e)}, status=500)
        return web.json_response({'ok': True, 'arquivo': os.path.basename(final)})

    async def r_arranjo(req):
        d = await corpo(req)
        try:
            agente.definir_arranjo(d.get('ordem'))
        except ValueError as e:
            return web.json_response({'erro': str(e)}, status=400)
        return web.json_response({'ok': True, **agente.estado()})

    async def r_inicio(req):
        return web.FileResponse(os.path.join(WEB, 'index.html'))

    async def r_remoto(req):
        if not re.fullmatch(r'[0-9a-f]{12}', req.match_info['id']):
            raise web.HTTPNotFound()
        return web.FileResponse(os.path.join(WEB, 'remoto.html'))

    async def r_ws_remoto(req):
        id = req.match_info['id']
        origem = req.headers.get('Origin')
        if (origem and origem not in ORIGENS) or not re.fullmatch(r'[0-9a-f]{12}', id):
            return web.json_response({'erro': 'origem recusada'}, status=403)
        ws = web.WebSocketResponse(heartbeat=10, max_msg_size=64 * 1024)
        await ws.prepare(req)
        await ponte_remota(agente, id, ws)
        return ws

    app = web.Application(middlewares=[guarda], client_max_size=64 * 1024)
    app.router.add_get('/', r_inicio)
    app.router.add_get('/api/estado', r_estado)
    app.router.add_post('/api/codigo', r_codigo)
    app.router.add_post('/api/ligar', r_ligar)
    app.router.add_post('/api/mouse_entre', r_mouse_entre)
    app.router.add_post('/api/arranjo', r_arranjo)
    app.router.add_post('/api/nome', r_nome)
    app.router.add_post('/api/atualizar', r_atualizar)
    app.router.add_post('/api/abrir_pasta', r_abrir_pasta)
    app.router.add_post('/api/compartilhar', r_compartilhar)
    app.router.add_post('/api/enviar', r_enviar)
    app.router.add_get('/remoto/{id}', r_remoto)
    app.router.add_get('/ws/remoto/{id}', r_ws_remoto)
    if os.path.isdir(WEB):
        app.router.add_static('/', WEB, show_index=False)
    return app


# ======================================================================== janela, bandeja, atualização
def ja_rodando():
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(('127.0.0.1', PORTA_WEB))
        return True
    except Exception:
        return False
    finally:
        s.close()


def abrir_janela(pasta):
    """Abre a tela numa janela própria (Edge/Chrome em modo app); sem eles, no navegador padrão."""
    url = f'http://127.0.0.1:{PORTA_WEB}/'
    cands = []
    for base in (os.environ.get('ProgramFiles(x86)', ''), os.environ.get('ProgramFiles', ''),
                 os.environ.get('LOCALAPPDATA', '')):
        if base:
            cands += [os.path.join(base, 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
                      os.path.join(base, 'Google', 'Chrome', 'Application', 'chrome.exe')]
    perfil = os.path.join(pasta, 'janela')
    for exe in cands:
        if os.path.exists(exe):
            try:
                subprocess.Popen([exe, f'--app={url}', f'--user-data-dir={perfil}', '--no-first-run',
                                  '--window-size=480,820'], close_fds=True)
                return True
            except Exception as e:
                log.warning('janela %s: %s', exe, e)
    try:
        import webbrowser
        webbrowser.open(url)
        return True
    except Exception:
        return False


def reiniciar():
    """Troca este processo por um novo (mesmo Python, elevado, em segundo plano)."""
    we.mostrar_cursor()
    args = [a for a in sys.argv if a not in ('--fundo', '--reinicio')] + ['--fundo', '--reinicio']
    logging.shutdown()
    os.execv(sys.executable, [sys.executable] + args)


def _ip_rede(ips):
    """O IP da rede local (192.168…/10…) para mostrar na tela; senão o primeiro."""
    import ipaddress
    for i in ips or []:
        try:
            if ipaddress.ip_address(i).is_private and not i.startswith('127.'):
                return i
        except ValueError:
            pass
    return (ips or [''])[0]


def _ips_seguro():
    try:
        return sorted(ips_locais())
    except Exception:
        return []


ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def manter_acordado(sim):
    """Impede o Windows de suspender enquanto o mouse está ligado num grupo (a tela pode apagar)."""
    if not we.EH_WINDOWS:
        return
    try:
        import ctypes
        f = ctypes.windll.kernel32.SetThreadExecutionState
        f.argtypes, f.restype = [ctypes.c_uint32], ctypes.c_uint32
        f(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if sim else 0))
    except Exception as e:
        log.info('SetThreadExecutionState: %s', e)


def _sha256(dados):
    return hashlib.sha256(dados).hexdigest()


def baixar_atualizacao(man, destino_base=None, progresso=None):
    """Baixa os arquivos do manifesto para uma pasta temporária e confere o sha256 de cada um.

    Devolve [(caminho_final, caminho_baixado)]; levanta ValueError se algum não conferir.
    Nada da instalação atual é tocado aqui.
    """
    base = destino_base or AQUI
    nova = man['versao']
    somas = man.get('sha256') or {}
    tmp = os.path.join(base, '_novo')
    os.makedirs(os.path.join(tmp, 'web'), exist_ok=True)
    pares = []
    lista = [a for a in man['arquivos'] if re.fullmatch(r'(web/)?[\w\-.]+', a)]
    tams = man.get('tam') or {}
    total = sum(int(tams.get(a) or 0) for a in lista) or len(lista)
    feito = [0]

    def andou(n):
        feito[0] += n
        if progresso:
            progresso(min(99, int(feito[0] * 100 / total)))
    for a in lista:
        antes = feito[0]
        dados = baixar(f'{SITE}/agente/{a}?v={nova}', None, 60, ao_pedaco=andou if tams else None)
        if not tams:
            andou(1)
        elif feito[0] - antes != int(tams.get(a) or 0):
            feito[0] = antes + int(tams.get(a) or 0)
        if not somas.get(a):
            raise ValueError(f'{a} sem sha256 no manifesto')
        if _sha256(dados) != somas[a]:
            raise ValueError(f'{a}: sha256 não confere')
        p = os.path.join(tmp, a.replace('/', os.sep))
        with open(p, 'wb') as f:
            f.write(dados)
        pares.append((os.path.join(base, a.replace('/', os.sep)), p))
    if not any(d.endswith('mouse.py') for d, _ in pares):
        raise ValueError('manifesto sem mouse.py')
    return pares


def aplicar_atualizacao(pares, progresso=None):
    for n, (dest, novo) in enumerate(pares, 1):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.replace(novo, dest)
        if progresso:
            progresso(int(n * 100 / len(pares)))


ACORDAR_SINC = threading.Event()
ACORDAR_ATUALIZACAO = threading.Event()
SINC = 3  # s entre sincronias (nomes do grupo + versão nova)


def laco_sinc(agente):
    """A cada 3 s (ou na hora, depois de renomear): manda trocas de nome e recebe nomes + versão."""
    while True:
        ACORDAR_SINC.wait(SINC)
        ACORDAR_SINC.clear()
        if not agente.tem_codigo:
            continue
        with agente._trava_sinc:
            pend = list(agente._sinc_pendente)
        try:
            corpo = json.dumps({'grupo': agente.cfg['id_grupo'], 'id': agente.meu_id, 'renomear': pend}).encode()
            resp = json.loads(baixar(SITE + '/api/sinc.php', corpo, 8, {'Content-Type': 'application/json'}))
            with agente._trava_sinc:
                del agente._sinc_pendente[:len(pend)]
            if not agente.cfg.get('sinc_ok'):
                agente.cfg['sinc_ok'] = True
                agente._gravar()
            agente.aplicar_sinc(resp)
        except Exception as e:
            log.debug('sinc: %s', e)


def laco_atualizacao(agente):
    """ATUALIZAÇÃO FORÇADA, sem perguntar: confere SITE/manifesto.json ao iniciar e a cada 2 min.

    Versão nova → baixa, confere sha256, espera soltar o controle (no máx. 30 s), aplica e reinicia.
    """
    time.sleep(5)
    while True:
        try:
            man = json.loads(baixar(f'{SITE}/manifesto.json?t={int(time.time())}').decode())
            nova = str(man.get('versao', ''))
            if nova and versao_maior(nova, VERSAO):
                log.info('atualizando para %s', nova)
                agente.atualizando = nova
                agente.progresso = {'fase': 'baixando', 'pct': 0}
                pares = baixar_atualizacao(man, progresso=lambda n: agente.progresso.update(pct=n))
                agente.progresso = {'fase': 'baixando', 'pct': 100}
                fim = time.monotonic() + ESPERA_OCIOSO
                while not agente.ocioso() and time.monotonic() < fim:
                    agente.progresso = {'fase': 'esperando', 'pct': 100}
                    time.sleep(0.5)
                agente.progresso = {'fase': 'instalando', 'pct': 0}
                # devagar o bastante para a tela ver a % (a troca de arquivos em si é instantânea)
                aplicar_atualizacao(pares, progresso=lambda n: (agente.progresso.update(pct=n), time.sleep(0.05)))
                agente.progresso = {'fase': 'reiniciando', 'pct': 100}
                log.info('atualização %s aplicada; reiniciando', nova)
                time.sleep(1.5)  # dá tempo da tela local ver "atualizando"
                reiniciar()
        except Exception as e:
            agente.atualizando = None
            agente.progresso = None
            log.warning('atualização: %s', e)
            time.sleep(CHECAR_ATUALIZACAO)  # falhou: não insistir a cada aviso da sincronia (era a cada 4 s)
            ACORDAR_ATUALIZACAO.clear()
        ACORDAR_ATUALIZACAO.wait(CHECAR_ATUALIZACAO)  # versão nova vista pela sincronia → na hora
        ACORDAR_ATUALIZACAO.clear()


def garantir_firewall():
    """Quem veio da 1.0 por atualização automática não passou pelo instalador: cria a regra 47933."""
    if not we.EH_WINDOWS:
        return
    try:
        r = subprocess.run(['netsh', 'advfirewall', 'firewall', 'show', 'rule', f'name={REGRA_REMOTO}'],
                           capture_output=True, text=True, timeout=20, creationflags=SEM_JANELA)
        if r.returncode == 0 and '47933' in r.stdout:
            return
        exe = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
        r = subprocess.run(['netsh', 'advfirewall', 'firewall', 'add', 'rule', f'name={REGRA_REMOTO}', 'dir=in',
                            'action=allow', 'protocol=TCP', f'localport={PORTA_REMOTO}', 'profile=any',
                            f'program={exe}'], capture_output=True, text=True, timeout=20,
                           creationflags=SEM_JANELA)
        log.info('regra de firewall %s: %s', REGRA_REMOTO, (r.stdout or r.stderr).strip()[:120])
    except Exception as e:
        log.warning('firewall: %s', e)


TAREFA = 'AlequizaoMouse'
# vigia do Windows: se o agente morrer ou travar, a tarefa agendada religa (999 vezes, a cada 1 min),
# sem limite de tempo, também na bateria; IgnoreNew evita duas cópias rodando
PS_VIGIA = ("$t = Get-ScheduledTask -TaskName '{t}' -ErrorAction Stop; "
            "$s = $t.Settings; "
            "if ($s.RestartCount -ge 999 -and $s.ExecutionTimeLimit -eq 'PT0S' -and -not $s.DisallowStartIfOnBatteries) "
            "{{ 'ok'; exit 0 }}; "
            "Set-ScheduledTask -TaskName '{t}' -Settings (New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries -ExecutionTimeLimit 0 -MultipleInstances IgnoreNew "
            "-RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable) | Out-Null; 'mudou'")


def garantir_vigia():
    """Quem veio da 1.0 por atualização não tem o reinício automático na tarefa: acerta aqui."""
    if not we.EH_WINDOWS:
        return
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                            '-Command', PS_VIGIA.format(t=TAREFA)],
                           capture_output=True, text=True, timeout=60, creationflags=SEM_JANELA)
        log.info('vigia da tarefa: %s', (r.stdout or r.stderr).strip()[:160])
    except Exception as e:
        log.warning('vigia da tarefa: %s', e)


def bandeja(agente, pasta, sair):
    try:
        import pystray
        from PIL import Image
    except Exception as e:
        log.warning('bandeja indisponível: %s', e)
        return None

    def alternar(icon, item):
        asyncio.run_coroutine_threadsafe(agente.ligar(not agente.cfg['ligado']), agente.loop)

    menu = pystray.Menu(
        pystray.MenuItem('Abrir', lambda i, it: abrir_janela(pasta), default=True),
        pystray.MenuItem(lambda it: 'Desativar mouse entre máquinas' if agente.cfg.get('mouse_entre')
                         else 'Ativar mouse entre máquinas',
                         lambda i, it: agente.loop.call_soon_threadsafe(
                             agente.definir_mouse_entre, not agente.cfg.get('mouse_entre'))),
        pystray.MenuItem(lambda it: 'Desligar' if agente.cfg['ligado'] else 'Ligar', alternar),
        pystray.MenuItem('Sair', lambda i, it: sair()))
    try:
        img = Image.open(os.path.join(WEB, 'icone.png'))
    except Exception:
        img = Image.new('RGBA', (64, 64), (37, 99, 235, 255))
    icon = pystray.Icon('AlequizaoMouse', img, 'Alequizão Remoto', menu)
    threading.Thread(target=icon.run, name='bandeja', daemon=True).start()
    return icon


def configurar_log(pasta):
    os.makedirs(pasta, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(os.path.join(pasta, 'agente.log'), maxBytes=1_000_000,
                                             backupCount=1, encoding='utf-8')
    h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
    raiz = logging.getLogger()
    raiz.addHandler(h)
    raiz.setLevel(logging.INFO)


async def principal(pasta):
    agente = Agente(pasta)
    runner = web.AppRunner(criar_app(agente), access_log=None)
    await runner.setup()
    site = None
    for tentativa in range(40 if FUNDO else 1):
        try:
            site = web.TCPSite(runner, '127.0.0.1', PORTA_WEB)
            await site.start()
            break
        except OSError:
            site = None
            if tentativa < (39 if FUNDO else 0):
                await asyncio.sleep(0.25)
    if site is None:
        log.info('porta %s ocupada: outra instância já está rodando', PORTA_WEB)
        await runner.cleanup()
        if not FUNDO:
            abrir_janela(pasta)
        return
    await agente.iniciar()
    fim = asyncio.Event()

    def sair():
        agente.loop.call_soon_threadsafe(fim.set)

    icon = bandeja(agente, pasta, sair)
    agente.icone = icon
    threading.Thread(target=laco_atualizacao, args=(agente,), name='atualizacao', daemon=True).start()
    threading.Thread(target=laco_sinc, args=(agente,), name='sinc', daemon=True).start()
    threading.Thread(target=garantir_firewall, name='firewall', daemon=True).start()
    threading.Thread(target=garantir_vigia, name='vigia', daemon=True).start()
    if not FUNDO:
        abrir_janela(pasta)
    log.info('Alequizão Remoto %s pronto (id %s, %s)', VERSAO, agente.meu_id, agente.nome)
    await fim.wait()
    log.info('saindo')
    await agente.parar()
    if icon:
        try:
            icon.stop()
        except Exception:
            pass
    await runner.cleanup()


def main():
    pasta = pasta_padrao()
    configurar_log(pasta)
    if FUNDO:
        # reinício por atualização: o processo antigo pode ainda estar soltando a porta
        for _ in range(60):
            if not ja_rodando():
                break
            time.sleep(0.25)
    if ja_rodando():
        log.info('já rodando; abrindo a janela')
        if not FUNDO:
            abrir_janela(pasta)
        return
    if not FUNDO and we.EH_WINDOWS:
        # prefere o agente elevado da tarefa agendada (funciona também em janelas de administrador)
        try:
            subprocess.run(['schtasks', '/Run', '/TN', TAREFA], capture_output=True,
                           timeout=10, creationflags=SEM_JANELA)
            for _ in range(30):
                if ja_rodando():
                    abrir_janela(pasta)
                    return
                time.sleep(0.2)
        except Exception as e:
            log.info('tarefa agendada indisponível: %s', e)
    asyncio.run(principal(pasta))
    we.mostrar_cursor()


if __name__ == '__main__':
    try:
        main()
    except Exception:
        log.exception('fatal')
        we.mostrar_cursor()
        raise
