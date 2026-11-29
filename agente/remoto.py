"""Controle remoto: ver a tela de outro PC do grupo e usar mouse/teclado nela.

PC controlado  → `ServidorRemoto` (TCP 47933, mesmo handshake/código da porta 47931):
                 captura a tela principal (captura.py), manda JPEG só quando muda, no máx.
                 `fps` por segundo e com no máx. EM_VOO quadros sem confirmação; injeta
                 mov_abs/bot/roda/tecla com win_entrada. Entrada física local ganha: qualquer
                 mexida no PC controlado pausa a injeção por PAUSA_FISICO segundos.
PC que controla → `ClienteRemoto` (o agente local liga a janela /remoto/<id> a ele por WebSocket).

Mensagens (cifradas, dentro da Sessao):
  controlado → quem controla:  {"t":"tela","w","h","nome"}  {"t":"aviso","txt"}  quadro de imagem
  quem controla → controlado:  {"t":"mov_abs","x","y"} (0..1)  {"t":"bot","b","baixo"}
                               {"t":"roda","d","h"}  {"t":"tecla","vk","scan","ext","baixo","lay"?}
                               {"t":"ok","seq"} (quadro desenhado)  {"t":"pede"} (quadro inteiro)
                               {"t":"texto","txt"} (1.5.0, teclado do celular)
                               {"t":"bate"}  {"t":"fim"}
"""
import asyncio
import logging
import math
import threading
import time

import protocolo as p
import teclas
from captura import Codificador, Qualidade, codificar_jpeg  # noqa: F401
import ponte as pt
from rede import ERROS_APERTO, apertar

log = logging.getLogger("mouse.remoto")
PORTA_REMOTO = 47933
EM_VOO = 2            # quadros enviados e ainda não desenhados do outro lado
EM_VOO_NAVEGADOR = 4  # pela internet a ida e volta é longa: mais quadros no caminho (1.5.1)
REFRESCO = 1.0        # tela parada: renova a imagem inteira a cada 1 s
PAUSA_FISICO = 1.0    # s sem injetar depois de entrada física no PC controlado
SILENCIO = 15.0       # s sem nada do outro lado = conexão morta
BOTOES = ("e", "d", "m", "x1", "x2")


# ======================================================================== tradução (pura)
def traduzir(m):
    """Mensagem da janela /remoto (navegador) → mensagem para o PC controlado; None = ignorar."""
    if not isinstance(m, dict):
        return None
    t = m.get("t")
    if t == "mov_abs":
        x, y = m.get("x"), m.get("y")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y)):
            return None
        return {"t": "mov_abs", "x": round(min(max(float(x), 0.0), 1.0), 5),
                "y": round(min(max(float(y), 0.0), 1.0), 5)}
    if t == "bot":
        if m.get("b") not in BOTOES:
            return None
        return {"t": "bot", "b": m["b"], "baixo": bool(m.get("baixo"))}
    if t == "roda":
        d = m.get("d")
        if not isinstance(d, (int, float)) or isinstance(d, bool) or not math.isfinite(d):
            return None
        return {"t": "roda", "d": int(min(max(d, -1200), 1200)), "h": bool(m.get("h"))}
    if t == "tecla":
        return teclas.de_codigo(m.get("code"), m.get("baixo"))
    if t == "ok":
        seq = m.get("seq")
        return {"t": "ok", "seq": seq} if isinstance(seq, int) and not isinstance(seq, bool) else None
    if t in ("pede", "fim", "bate"):
        return {"t": t}
    return None


# ======================================================================== injeção padrão (Windows)
class InjetorWin:
    def __init__(self):
        import win_entrada as we
        self.we = we

    def abs(self, x, y):
        self.we.injetar_abs(x, y)

    def botao(self, b, baixo):
        self.we.injetar_botao(b, baixo)

    def roda(self, d, h):
        self.we.injetar_roda(d, h)

    def tecla(self, vk, scan, ext, baixo, lay=False):
        if lay:
            vk = self.we.vk_do_scan(scan, vk)
        self.we.injetar_tecla(vk, scan, ext, baixo)
        return vk

    def texto(self, txt):
        self.we.injetar_texto(txt)


def _captura_padrao():
    from captura import nova_captura
    return nova_captura()


# ======================================================================== PC controlado
class _Sessao:
    def __init__(self, r, w, sessao, ola):
        self.r, self.w, self.sessao = r, w, sessao
        self.id, self.nome = ola["id"], str(ola.get("nome", ""))[:40] or ola["id"]
        self.parar = threading.Event()
        self.cond = threading.Condition()
        self.enviados = {}        # seq → monotonic do envio
        self.pede = True          # o primeiro quadro vai inteiro
        # navegador/celular pela internet (1.5.1): rede pior → pode reduzir a imagem, 4:2:0 e mais quadros no caminho
        self.navegador = bool(ola.get("navegador"))
        if self.navegador:
            self.qualidade = Qualidade(70, q_min=40, q_max=85, lento_ms=350.0, rapido_ms=150.0, calmo=6,
                                       escalas=(1.0, 0.75, 0.5))
        else:
            self.qualidade = Qualidade()
        self.em_voo = EM_VOO_NAVEGADOR if self.navegador else EM_VOO
        self.descidos = {}        # ('b', b) / ('t', vk) → (scan, ext) do que injetei e está descido
        self.ultimo_aviso = 0.0
        self.fps_medido = 0.0


class ServidorRemoto:
    def __init__(self, chave, id_grupo, meu_id, nome, versao, porta=PORTA_REMOTO, *, host="0.0.0.0",
                 fabrica_captura=None, injetor=None, fps=30, ponte=None):
        self.chave, self.id_grupo, self.meu_id, self.nome, self.versao = chave, id_grupo, meu_id, nome, versao
        self.porta, self.host, self.fps = porta, host, fps
        self.fabrica_captura = fabrica_captura or _captura_padrao
        self._injetor = injetor
        self.ao_inicio = None   # (id, nome)
        self.ao_fim = None      # (id)
        self.ao_arquivo = None  # coroutine (r, w, sessao, ola): conexão de pastas/área de transferência (1.4.0)
        self._servidor = None
        self._atual = None
        self._pausa_ate = 0.0
        self.loop = None
        self.ponte, self._ouvinte = ponte, None

    @property
    def injetor(self):
        if self._injetor is None:
            self._injetor = InjetorWin()
        return self._injetor

    @property
    def ativo(self):
        """Nome de quem está controlando agora (ou None)."""
        return self._atual.nome if self._atual else None

    async def iniciar(self):
        self.loop = asyncio.get_running_loop()
        self._servidor = await asyncio.start_server(self._aceitar, self.host, self.porta)
        if self.ponte:  # também pode ser controlado de outra rede, pela ponte na VPS
            self._ouvinte = pt.Ouvinte(self.id_grupo, self.meu_id, "remoto", self._aceitar, self.ponte)
            self._ouvinte.iniciar()

    @property
    def porta_real(self):
        return self._servidor.sockets[0].getsockname()[1] if self._servidor else self.porta

    async def parar(self):
        if self._servidor:
            self._servidor.close()
            self._servidor = None
        if self._ouvinte:
            self._ouvinte.parar()
            self._ouvinte = None
        if self._atual:
            self._encerrar(self._atual)

    def fisico(self):
        """Entrada física neste PC: ela ganha (pausa a injeção remota por um instante)."""
        if self._atual is None:
            return
        agora = time.monotonic()
        self._pausa_ate = agora + PAUSA_FISICO
        s = self._atual
        if agora - s.ultimo_aviso > 3:
            s.ultimo_aviso = agora
            self._mandar(s, {"t": "aviso", "txt": "Alguém está usando este PC agora: aguarde um instante."})

    # ---------------------------------------------------------------- conexão
    async def _aceitar(self, r, w):
        try:
            sessao, ola = await apertar(r, w, self.chave, self.id_grupo, self.meu_id, self.nome,
                                        self.versao, None, False, extra={"remoto": True})
            arquivo = bool(ola.get("arquivo") and self.ao_arquivo)
            if not arquivo and not ola.get("remoto"):
                raise ValueError("não é conexão de controle remoto")
        except ERROS_APERTO as e:
            log.info("controle remoto recusado (%s): %s", w.get_extra_info("peername"), e)
            w.close()
            return
        if arquivo:  # não é controle remoto: arquivos/área de transferência, não mexe em quem controla
            try:
                await self.ao_arquivo(r, w, sessao, ola)
            except Exception:
                log.exception("conexão de arquivo")
            finally:
                w.close()
            return
        if self._atual:  # um controlador por vez: o mais novo assume
            # 1.5.3: "fim" com motivo → quem perdeu a vaga NÃO reconecta sozinho (antes viravam um
            # pingue-pongue: cada um reconectava e derrubava o outro, e a conexão caía para todos)
            self._mandar(self._atual, {"t": "fim", "motivo": "assumido",
                                       "txt": f"{ola.get('nome') or 'Outro aparelho'} assumiu o controle deste PC."})
            self._encerrar(self._atual)
        s = _Sessao(r, w, sessao, ola)
        self._atual = s
        log.info("controle remoto iniciado por %s (%s)", s.nome, s.id)
        if self.ao_inicio:
            try:
                self.ao_inicio(s.id, s.nome)
            except Exception:
                log.exception("ao_inicio")
        try:
            await self._servir(s)
        finally:
            self._soltar(s)
            if self._atual is s:
                self._atual = None
            log.info("controle remoto encerrado (%s)", s.nome)
            if self.ao_fim:
                try:
                    self.ao_fim(s.id)
                except Exception:
                    log.exception("ao_fim")
            th = getattr(s, "thread", None)
            if th is not None:
                await asyncio.to_thread(th.join, 3)

    async def _servir(self, s):
        loop = asyncio.get_running_loop()
        th = threading.Thread(target=self._capturar, args=(s, loop), name="captura", daemon=True)
        th.start()
        batida = loop.call_later(2, self._bater, s)
        try:
            while not s.parar.is_set():
                b = await asyncio.wait_for(p.ler_quadro(s.r), SILENCIO)
                msg = p.decodificar(s.sessao.decifrar(b))
                if msg["t"] == "fim":
                    break
                self._tratar(s, msg)
        except asyncio.CancelledError:
            raise
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError, ValueError) as e:
            log.info("controle remoto com %s caiu: %s", s.nome, e)
        except Exception:
            log.exception("controle remoto com %s", s.nome)
        finally:
            batida.cancel()
            self._encerrar(s)
            s.thread = th

    def _bater(self, s):
        if s.parar.is_set():
            return
        self._mandar(s, {"t": "bate"})
        self.loop.call_later(2, self._bater, s)

    def _encerrar(self, s):
        s.parar.set()
        with s.cond:
            s.cond.notify_all()
        try:
            s.w.close()
        except Exception:
            pass

    def _mandar(self, s, msg):
        if s.parar.is_set() or s.w.is_closing():
            return
        try:
            p.escrever_quadro(s.w, s.sessao.cifrar(p.codificar(msg)))
        except (OSError, RuntimeError, ValueError):
            self._encerrar(s)

    def _mandar_imagem(self, s, dados):
        if s.parar.is_set() or s.w.is_closing():
            return
        try:
            p.escrever_quadro(s.w, s.sessao.cifrar(dados), p.MAX_IMAGEM)
        except (OSError, RuntimeError, ValueError):
            self._encerrar(s)

    # ---------------------------------------------------------------- mensagens de quem controla
    def _pausado(self):
        return time.monotonic() < self._pausa_ate

    def _tratar(self, s, msg):
        t = msg.get("t")
        if t == "ok":
            t0 = s.enviados.get(msg.get("seq"))
            with s.cond:
                s.enviados.pop(msg.get("seq"), None)
                s.cond.notify_all()
            if t0 is not None:
                s.qualidade.medir((time.monotonic() - t0) * 1000)
            return
        if t == "pede":
            with s.cond:
                s.pede = True
                s.cond.notify_all()
            return
        if t == "bate":
            return
        if s is not self._atual:
            return
        try:
            self._injetar(s, t, msg)
        except (KeyError, TypeError, ValueError):
            pass
        except RuntimeError as e:  # fora do Windows
            log.debug("injeção indisponível: %s", e)

    def _injetar(self, s, t, msg):
        pausado = self._pausado()
        inj = self.injetor
        if t == "mov_abs":
            if not pausado:
                inj.abs(float(msg["x"]), float(msg["y"]))
        elif t == "bot":
            b, baixo = msg["b"], bool(msg.get("baixo"))
            if b not in BOTOES or (baixo and pausado):
                return
            if not baixo and ("b", b) not in s.descidos:
                return
            inj.botao(b, baixo)
            (s.descidos.__setitem__(("b", b), None) if baixo else s.descidos.pop(("b", b), None))
        elif t == "roda":
            if not pausado:
                inj.roda(int(msg.get("d", 0)), bool(msg.get("h")))
        elif t == "tecla":
            vk, scan, ext, baixo = int(msg["vk"]), int(msg.get("scan", 0)), bool(msg.get("ext")), bool(msg.get("baixo"))
            chave = ("t", scan, ext)
            if baixo:
                if pausado:
                    return
                real = inj.tecla(vk, scan, ext, True, bool(msg.get("lay")))
                s.descidos[chave] = real if real is not None else vk
            elif chave in s.descidos:  # solta sempre o que eu desci (nunca deixa tecla presa)
                real = s.descidos.pop(chave)
                inj.tecla(real, scan, ext, False)
        elif t == "texto":  # teclado do celular (1.5.0): texto pronto, até 200 caracteres
            txt = msg.get("txt")
            if isinstance(txt, str) and txt and not pausado and hasattr(inj, "texto"):
                inj.texto(txt[:200])

    def _soltar(self, s):
        """Fim da sessão: solta botões e teclas que ficaram descidos por injeção."""
        pend, s.descidos = s.descidos, {}
        for k, v in pend.items():
            try:
                if k[0] == "b":
                    self.injetor.botao(k[1], False)
                else:
                    self.injetor.tecla(v, k[1], k[2], False)
            except Exception:
                pass

    # ---------------------------------------------------------------- captura (thread)
    def _capturar(self, s, loop):
        cs = loop.call_soon_threadsafe
        try:
            cap = self.fabrica_captura()
        except Exception as e:
            log.warning("captura indisponível: %s", e)
            cs(self._mandar, s, {"t": "aviso", "txt": f"Não consegui capturar a tela deste PC ({e})."})
            return
        cs(self._mandar, s, {"t": "tela", "w": cap.largura, "h": cap.altura, "nome": self.nome})
        intervalo = 1.0 / max(1, self.fps)
        seq, prox, falhas = 0, 0.0, 0
        cod, ultimo_envio = Codificador(), 0.0
        n_fps, t_fps = 0, time.monotonic()
        try:
            while not s.parar.is_set():
                with s.cond:  # controle de fluxo: espera o outro lado desenhar
                    while not s.parar.is_set():
                        agora = time.monotonic()
                        for k in [k for k, t0 in s.enviados.items() if agora - t0 > 3]:
                            del s.enviados[k]  # confirmação perdida: não trava para sempre
                            s.qualidade.medir(3000)  # e conta como rede lenta (antes a média ficava parada)
                        if len(s.enviados) < s.em_voo:
                            break
                        s.cond.wait(0.25)
                if s.parar.is_set():
                    break
                espera = prox - time.monotonic()
                if espera > 0 and s.parar.wait(espera):
                    break
                try:
                    q = cap.pegar(30)
                    falhas = 0
                except OSError as e:  # troca de resolução, tela de UAC/bloqueio…
                    falhas += 1
                    log.info("captura: %s (tentativa %s)", e, falhas)
                    try:
                        cap.fechar()
                    except Exception:
                        pass
                    if s.parar.wait(min(2.0, 0.3 * falhas)):
                        break
                    try:
                        if falhas >= 5:
                            from captura import CapturaGDI
                            cap = CapturaGDI()
                        else:
                            cap = self.fabrica_captura()
                    except Exception as e2:
                        log.info("captura: reabrir falhou: %s", e2)
                    s.pede = True
                    continue
                cheio = s.pede
                if q is None:
                    # tela parada: ainda assim renova a imagem inteira a cada REFRESCO s (fica "ao vivo")
                    if cap.ultimo() is None or not (cheio or time.monotonic() - ultimo_envio > REFRESCO):
                        continue
                    q, cheio = cap.ultimo(), True
                s.pede = False
                largura, altura, passo, dados = q
                r = cod.proximo(largura, altura, passo, dados, s.qualidade.q, cheio,
                                s.qualidade.escala, 2 if s.navegador else 0)
                if r is None:
                    continue
                tipo, x, y, w, h, jpeg = r
                seq += 1
                with s.cond:
                    s.enviados[seq] = time.monotonic()
                ultimo_envio = time.monotonic()
                cs(self._mandar_imagem, s, p.codificar_imagem(seq, w, h, jpeg) if tipo == "Q"
                   else p.codificar_regiao(seq, x, y, w, h, jpeg))
                prox = time.monotonic() + intervalo
                n_fps += 1
                if time.monotonic() - t_fps >= 5:
                    s.fps_medido = n_fps / (time.monotonic() - t_fps)
                    log.info("remoto: %.1f qps, q=%s escala=%s rtt=%s ms, %d KB/quadro", s.fps_medido,
                             s.qualidade.q, s.qualidade.escala, s.qualidade.rtt_ms and round(s.qualidade.rtt_ms),
                             len(jpeg) // 1024)
                    n_fps, t_fps = 0, time.monotonic()
        except Exception:
            log.exception("captura parou")
            cs(self._encerrar, s)
        finally:
            try:
                cap.fechar()
            except Exception:
                pass


# ======================================================================== PC que controla
class ClienteRemoto:
    def __init__(self, chave, id_grupo, meu_id, nome, versao, extra=None):
        self.chave, self.id_grupo, self.meu_id, self.nome, self.versao = chave, id_grupo, meu_id, nome, versao
        self.extra = extra or {"remoto": True}   # {"arquivo": True} = conexão de pastas/área de transferência
        self.r = self.w = self.sessao = None
        self.ola = None
        self.via = None

    async def conectar(self, ips, porta=PORTA_REMOTO, espera=2.0, para=None, ponte=None):
        """Tenta os IPs na ordem (local primeiro) e, se nenhum responder, a ponte na VPS (o PC `para`
        em outra rede). True se apertou a mão com algum."""
        self.via = "direto"
        tentativas = [(ip, None) for ip in ips]
        if para and ponte:
            tentativas.append(("ponte", para))
        for ip, alvo in tentativas:
            if alvo:
                rw = await pt.discar(self.id_grupo, alvo, "remoto", ponte)
                if not rw:
                    continue
                (r, w), self.via = rw, "ponte"
            else:
                try:
                    r, w = await asyncio.wait_for(asyncio.open_connection(ip, porta), espera)
                except (OSError, asyncio.TimeoutError):
                    continue
            try:
                self.sessao, self.ola = await apertar(r, w, self.chave, self.id_grupo, self.meu_id, self.nome,
                                                      self.versao, None, True, extra=self.extra)
            except ERROS_APERTO as e:
                log.info("controle remoto em %s recusado: %s", ip, e)
                w.close()
                continue
            self.r, self.w = r, w
            log.info("controlando %s (%s)", self.ola.get("nome"), ip)
            return True
        return False

    async def receber(self):
        """Próxima coisa do PC controlado: ("img", bytes Q…) ou ("msg", dict)."""
        while True:
            b = self.sessao.decifrar(await asyncio.wait_for(p.ler_quadro(self.r, p.MAX_IMAGEM), SILENCIO))
            if p.eh_imagem(b):
                return "img", b
            msg = p.decodificar(b)
            if msg["t"] == "bate":
                self.enviar({"t": "bate"})
                continue
            return "msg", msg

    def enviar(self, msg):
        if self.w is None or self.w.is_closing():
            return False
        try:
            p.escrever_quadro(self.w, self.sessao.cifrar(p.codificar(msg)))
            return True
        except (OSError, RuntimeError, ValueError):
            return False

    async def fechar(self):
        if self.w is not None and not self.w.is_closing():
            self.enviar({"t": "fim"})
            try:
                await asyncio.wait_for(self.w.drain(), 1)
            except Exception:
                pass
            self.w.close()
