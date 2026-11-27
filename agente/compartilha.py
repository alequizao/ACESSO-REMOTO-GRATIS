"""Pastas compartilhadas e área de transferência entre os PCs do grupo (1.4.0).

Downloads\\Alequizão Remoto\\<nome do PC>\\  — uma pasta por PC do grupo, espelhada dos dois lados:
o que você põe em  A:\\…\\Alequizão Remoto\\B\\  aparece sozinho em  B:\\…\\Alequizão Remoto\\A\\  e vice-versa
(arquivos novos ou alterados, com subpastas; apagar não apaga do outro lado).

Transporte: conexão própria na porta do controle remoto (47933, ou a ponte na VPS de outra rede), com o mesmo
código/criptografia; o olá leva {"arquivo": true}. Só com PCs 1.4.0 ou mais novos (os antigos recusam).
  quem manda → {"t":"arq","tipo":"pasta"|"clip","rel","tam","mt","fmt"} + quadros b"D"+pedaço … ← {"t":"ok"}
               … (mais arquivos) … {"t":"fim"}
"""
import asyncio
import json
import logging
import os
import re
import sys
import threading
import time
import zlib

import protocolo as p

log = logging.getLogger("mouse.compartilha")
NOME_BASE = "Alequizão Remoto"
VERSAO_MIN = "1.4.0"
PEDACO = 48 * 1024
VARREDURA = 2.0
ESPERA_OK = 60.0
MAX_CLIP = 64 * 1024 * 1024
IGNORAR_NOMES = {"desktop.ini", "thumbs.db", ".ds_store"}
# qualquer tipo de arquivo vai; só fica de fora o que é temporário do próprio programa/Windows/Office
IGNORAR_FIM = (".alqtmp",)
RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}


VERSAO_ESPELHO = "1.4.1"   # apagar (Lixeira), mover/renomear e pastas vazias


def _tupla(v):
    return tuple(map(int, str(v).split(".")))


def versao_min(v, minima):
    try:
        return _tupla(v) >= _tupla(minima)
    except ValueError:
        return False


def versao_ok(v):
    try:
        return tuple(map(int, str(v).split("."))) >= tuple(map(int, VERSAO_MIN.split(".")))
    except ValueError:
        return False


def pasta_downloads():
    """Pasta Downloads do usuário (a de verdade no Windows, mesmo se foi mudada de lugar)."""
    if os.environ.get("ALEQUIZAO_REMOTO_DOWNLOADS"):
        return os.environ["ALEQUIZAO_REMOTO_DOWNLOADS"]
    if sys.platform == "win32":
        try:
            import ctypes
            import uuid
            from ctypes import wintypes as wt

            class GUID(ctypes.Structure):
                _fields_ = [("d1", wt.DWORD), ("d2", wt.WORD), ("d3", wt.WORD), ("d4", ctypes.c_ubyte * 8)]

            u = uuid.UUID("{374DE290-123F-4565-9164-39C4925E467B}")  # FOLDERID_Downloads
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
            caminho = ctypes.c_wchar_p()
            sh = ctypes.WinDLL("shell32")
            sh.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wt.DWORD, wt.HANDLE,
                                                ctypes.POINTER(ctypes.c_wchar_p)]
            if sh.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(caminho)) == 0:
                r = caminho.value
                ctypes.WinDLL("ole32").CoTaskMemFree(caminho)
                if r:
                    return r
        except Exception as e:
            log.info("SHGetKnownFolderPath: %s", e)
    return os.path.join(os.path.expanduser("~"), "Downloads")


def nome_pasta(nome):
    """Nome de PC → nome de pasta válido no Windows."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(nome or "")).strip().rstrip(". ")[:60]
    if not n:
        n = "PC"
    if n.split(".")[0].lower() in RESERVADOS:
        n = "_" + n
    return n


def parte_ok(x):
    return (x not in ("", ".", "..") and not re.search(r'[<>:"\\|?*\x00-\x1f]', x) and len(x) <= 200
            and x == x.rstrip(". "))


def rel_seguro(rel):
    """Caminho relativo que veio do outro PC ("sub/arq.txt") → partes seguras, ou None."""
    if not isinstance(rel, str) or len(rel) > 1000:
        return None
    partes = rel.split("/")
    if not partes or not all(parte_ok(x) for x in partes):
        return None
    return partes


def ignorar(nome):
    n = nome.lower()
    return n in IGNORAR_NOMES or n.startswith("~$") or n.startswith(".~lock.") or n.endswith(IGNORAR_FIM)


def nome_conflito(caminho):
    """arquivo.txt → arquivo (conflito).txt (ou (conflito 2), …) que ainda não existe."""
    raiz, ext = os.path.splitext(caminho)
    n = 1
    while True:
        c = f"{raiz} (conflito{'' if n == 1 else ' ' + str(n)}){ext}"
        if not os.path.exists(c):
            return c
        n += 1


def mandar_lixeira(caminho):
    """Apaga mandando para a Lixeira do Windows (dá para recuperar). Fora do Windows: apaga mesmo."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes as wt

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wt.HWND), ("wFunc", wt.UINT), ("pFrom", wt.LPCWSTR), ("pTo", wt.LPCWSTR),
                        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wt.BOOL),
                        ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wt.LPCWSTR)]
        FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
        op = SHFILEOPSTRUCTW(None, FO_DELETE, os.path.abspath(caminho) + "\0", None,
                             FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, False, None, None)
        sh = ctypes.WinDLL("shell32")
        sh.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
        r = sh.SHFileOperationW(ctypes.byref(op))
        if r != 0 or op.fAnyOperationsAborted:
            raise OSError(f"não foi para a Lixeira (código {r})")
        return
    if os.path.isdir(caminho):
        import shutil
        shutil.rmtree(caminho)
    else:
        os.remove(caminho)


class Vigia:
    """Avisa na hora quando algo muda dentro da pasta (Windows: FindFirstChangeNotification)."""

    def __init__(self, pasta, ao_mudar):
        self.pasta, self.ao_mudar = pasta, ao_mudar
        self._parar = threading.Event()
        self._t = None

    def iniciar(self):
        if sys.platform != "win32" or self._t:
            return  # fora do Windows (testes) fica só a varredura curta
        self._parar.clear()
        self._t = threading.Thread(target=self._rodar, name="vigia-pastas", daemon=True)
        self._t.start()

    def parar(self):
        self._parar.set()
        self._t = None

    def _rodar(self):
        import ctypes
        from ctypes import wintypes as wt
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.FindFirstChangeNotificationW.argtypes = [wt.LPCWSTR, wt.BOOL, wt.DWORD]
        k.FindFirstChangeNotificationW.restype = wt.HANDLE
        k.FindNextChangeNotification.argtypes = [wt.HANDLE]
        k.FindCloseChangeNotification.argtypes = [wt.HANDLE]
        k.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
        k.WaitForSingleObject.restype = wt.DWORD
        INVALIDO = wt.HANDLE(-1).value
        filtro = 0x1 | 0x2 | 0x8 | 0x10  # nome de arquivo, nome de pasta, tamanho, gravação
        while not self._parar.is_set():
            h = k.FindFirstChangeNotificationW(self.pasta, True, filtro)
            if not h or h == INVALIDO:
                self._parar.wait(5)
                continue
            try:
                while not self._parar.is_set():
                    r = k.WaitForSingleObject(h, 1000)
                    if r == 0:
                        self.ao_mudar()
                        if not k.FindNextChangeNotification(h):
                            break
                    elif r != 0x102:  # WAIT_TIMEOUT
                        break
            finally:
                k.FindCloseChangeNotification(h)


def carimbo(st):
    return st.st_mtime_ns // 1_000_000  # ms: exato dos dois lados (os.utime grava o mesmo)


class Compartilha:
    """Precisa de:
       pares()            → {id: {"nome": nome a mostrar}} só dos PCs online com 1.4.0+
       discar(id)         → coroutine que devolve (r, w, sessao) de uma conexão de arquivo, ou None
       avisar(titulo, txt) notificação (bandeja); opcional
       area               objeto com ao_mudar/definir/iniciar/parar (area.py); opcional
    """

    def __init__(self, base, pasta_estado, pares, discar, *, area=None, avisar=None, cfg=None, gravar_cfg=None,
                 lixeira=None):
        self.base = base
        self.arq_estado = os.path.join(pasta_estado, "compartilha.json")
        self.pares, self.discar, self.area, self.avisar = pares, discar, area, avisar  # pares: {id: {nome, versao}}
        self.cfg = cfg if cfg is not None else {}
        self.gravar_cfg = gravar_cfg or (lambda: None)
        self.cfg.setdefault("area_transf", True)
        self.cfg.setdefault("sinc_pastas", True)
        self._trava = threading.RLock()
        e = self._ler_estado()
        self.pastas = e.get("pastas") if isinstance(e.get("pastas"), dict) else {}     # id → nome da pasta
        self.indice = e.get("indice") if isinstance(e.get("indice"), dict) else {}     # id → {rel: [tam, ms]}
        self._visto = {}          # id → {rel: (tam, ms)} da varredura anterior (arquivo parado = pronto)
        self._enviando = set()    # ids com lote em andamento
        self.transf = {}          # chave → {"id","pc","arquivo","feito","tam","dir"}
        self.recentes = []        # últimos arquivos que chegaram/saíram
        self.lixeira = lixeira or mandar_lixeira
        self._gen = 0             # sobe a cada mudança feita por mim na pasta (recebi/apaguei/movi): a varredura
        #                           que pegou o disco no meio dela é descartada (senão viraria "apagado aqui")
        self._acordar = None
        self._vigia = Vigia(base, self._mudou_disco)
        self._tarefa = None
        self._tarefas = set()
        self._sujo = False
        self.loop = None

    # ------------------------------------------------------------ estado
    def _ler_estado(self):
        try:
            with open(self.arq_estado, encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _salvar(self):
        with self._trava:
            if not self._sujo:
                return
            self._sujo = False
            dados = json.dumps({"pastas": self.pastas, "indice": self.indice}, ensure_ascii=False)
        try:
            tmp = self.arq_estado + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(dados)
            os.replace(tmp, self.arq_estado)
        except OSError as e:
            log.warning("estado da compartilha: %s", e)

    def _marcar(self, id, rel, tam, ms):
        with self._trava:
            self.indice.setdefault(id, {})[rel] = [tam, ms]
            self._sujo = True

    # ------------------------------------------------------------ pastas
    def pasta_de(self, id, nome=None):
        """Pasta do PC `id` (cria; se o nome do PC mudou, renomeia a pasta antiga)."""
        if nome is None:
            nome = (self.pares().get(id) or {}).get("nome") or self.pastas.get(id) or id
        quero = nome_pasta(nome)
        usados = {v.lower() for k, v in self.pastas.items() if k != id}
        if quero.lower() in usados:
            quero = f"{quero} ({id[:4]})"
        atual = self.pastas.get(id)
        os.makedirs(self.base, exist_ok=True)
        destino = os.path.join(self.base, quero)
        if atual and atual != quero:
            velho = os.path.join(self.base, atual)
            if os.path.isdir(velho) and not os.path.exists(destino):
                try:
                    os.rename(velho, destino)
                except OSError as e:
                    log.info("renomear pasta %s → %s: %s", atual, quero, e)
                    quero, destino = atual, velho
        if self.pastas.get(id) != quero:
            with self._trava:
                self.pastas[id] = quero
                self._sujo = True
        os.makedirs(destino, exist_ok=True)
        return destino

    # ------------------------------------------------------------ ciclo
    def iniciar(self):
        self.loop = asyncio.get_running_loop()
        self._acordar = asyncio.Event()
        if self.area is not None:
            self.area.ao_mudar = self._area_mudou
            try:
                self.area.iniciar()
            except Exception:
                log.exception("área de transferência")
        try:
            os.makedirs(self.base, exist_ok=True)
            self._vigia.iniciar()
        except Exception:
            log.exception("vigia das pastas")
        if self._tarefa is None:
            self._tarefa = asyncio.ensure_future(self._laco())

    async def parar(self):
        self._vigia.parar()
        if self._tarefa:
            self._tarefa.cancel()
            self._tarefa = None
        for t in list(self._tarefas):
            t.cancel()
        if self.area is not None:
            try:
                self.area.parar()
            except Exception:
                pass
        await asyncio.to_thread(self._salvar)

    def _mudou_disco(self):
        """Thread do vigia: algo mudou na pasta → varre já (sem esperar os 2 s)."""
        if self.loop is not None and self._acordar is not None:
            self.loop.call_soon_threadsafe(self._acordar.set)

    def _criar(self, coro):
        t = asyncio.ensure_future(coro)
        self._tarefas.add(t)
        t.add_done_callback(self._tarefas.discard)
        return t

    async def _laco(self):
        pendente = False
        while True:
            try:
                await asyncio.wait_for(self._acordar.wait(), 0.3 if pendente else VARREDURA)
            except asyncio.TimeoutError:
                pass
            self._acordar.clear()
            try:
                pendente = await self.varrer()
            except asyncio.CancelledError:
                raise
            except Exception:
                pendente = False
                log.exception("varredura")

    async def varrer(self):
        """Uma rodada: garante as pastas dos PCs online e manda o que mudou (novo, alterado, apagado, movido).
        Devolve True se tem coisa mudando ainda (varre de novo logo)."""
        pares = self.pares()
        pendente = False
        for id, info in pares.items():
            pasta = await asyncio.to_thread(self.pasta_de, id, info.get("nome"))
            if not self.cfg.get("sinc_pastas", True) or id in self._enviando:
                continue
            espelho = versao_min(info.get("versao") or VERSAO_ESPELHO, VERSAO_ESPELHO)
            ops, mexendo = await asyncio.to_thread(self._planejar, id, pasta, espelho)
            pendente = pendente or mexendo
            if ops:
                self._enviando.add(id)
                self._criar(self._enviar_lote(id, pasta, ops))
        await asyncio.to_thread(self._salvar)
        return pendente

    def _foto(self, pasta):
        agora = {}
        for raiz, dirs, arqs in os.walk(pasta):
            dirs[:] = [d for d in dirs if not ignorar(d)]
            for nome, eh_dir in [(d, True) for d in dirs] + [(a, False) for a in arqs]:
                if ignorar(nome):
                    continue
                c = os.path.join(raiz, nome)
                rel = os.path.relpath(c, pasta).replace(os.sep, "/")
                if not rel_seguro(rel):
                    continue
                if eh_dir:
                    agora[rel] = (-1, 0)
                    continue
                try:
                    st = os.stat(c)
                except OSError:
                    continue
                agora[rel] = (st.st_size, carimbo(st))
        return agora

    def _planejar(self, id, pasta, espelho=True):
        """Compara a pasta com o índice (o que os dois lados já têm igual) → lista de operações:
           ("dir", rel) · ("move", de, para, tam, ms) · ("arq", rel, tam, ms) · ("apaga", rel)
        Só entra o que está parado há uma varredura (arquivo ainda sendo copiado espera)."""
        gen = self._gen
        agora = self._foto(pasta)
        with self._trava:
            if gen != self._gen:  # recebi/apaguei algo enquanto olhava o disco: olha de novo
                return [], True
            idx = self.indice.setdefault(id, {})
            antes = self._visto.get(id, {})
            self._visto[id] = agora
            mexendo = agora != antes
            novos = {rel: v for rel, v in agora.items() if idx.get(rel) != list(v) and antes.get(rel) == v}
            sumidos = [rel for rel in idx if rel not in agora and rel not in antes]
            if not espelho:  # PC do outro lado na 1.4.0: só arquivos novos/alterados (apagado só esquece)
                for rel in sumidos:
                    del idx[rel]
                    self._sujo = True
                return [("arq", rel, t, m) for rel, (t, m) in sorted(novos.items()) if t >= 0], mexendo
            ops = [("dir", rel) for rel, (t, _) in sorted(novos.items(), key=lambda x: x[0].count("/")) if t < 0]
            livres = {v: rel for rel, v in sorted(novos.items()) if v[0] >= 0 and rel not in idx}
            apagar = []
            for rel in sumidos:
                v = tuple(idx[rel])
                if v[0] >= 0 and v in livres:  # sumiu daqui e apareceu igualzinho ali = moveu/renomeou
                    para = livres.pop(v)
                    novos.pop(para, None)
                    ops.append(("move", rel, para, v[0], v[1]))
                else:
                    apagar.append(rel)
            ops += [("arq", rel, t, m) for rel, (t, m) in sorted(novos.items()) if t >= 0]
            ops += [("apaga", rel) for rel in sorted(apagar, key=lambda r: (-r.count("/"), idx[r][0] < 0, r))]
        return ops, mexendo

    # ------------------------------------------------------------ envio
    async def _conectar(self, id):
        try:
            return await self.discar(id)
        except Exception as e:
            log.info("conexão de arquivo com %s: %s", id, e)
            return None

    @staticmethod
    def _mandar(w, sessao, msg):
        p.escrever_quadro(w, sessao.cifrar(p.codificar(msg)))

    async def _esperar_ok(self, r, sessao):
        while True:
            b = sessao.decifrar(await asyncio.wait_for(p.ler_quadro(r), ESPERA_OK))
            m = p.decodificar(b)
            if m.get("t") == "ok":
                return m
            if m.get("t") == "fim":
                raise ConnectionError(m.get("erro") or "o outro PC encerrou")

    async def _enviar_lote(self, id, pasta, ops):
        con = None
        try:
            con = await self._conectar(id)
            if not con:
                return
            r, w, sessao = con
            pc = (self.pares().get(id) or {}).get("nome") or id
            for op in ops:
                tipo = op[0]
                if tipo == "dir":
                    self._mandar(w, sessao, {"t": "arq", "tipo": "dir", "rel": op[1], "tam": -1, "mt": 0})
                    await w.drain()
                    if not (await self._esperar_ok(r, sessao)).get("erro"):
                        self._marcar(id, op[1], -1, 0)
                elif tipo == "move":
                    _, de, para, tam, ms = op
                    self._mandar(w, sessao, {"t": "move", "de": de, "para": para})
                    await w.drain()
                    resp = await self._esperar_ok(r, sessao)
                    with self._trava:
                        idx = self.indice.setdefault(id, {})
                        idx.pop(de, None)
                        if not resp.get("erro"):
                            idx[para] = [tam, ms]  # se não deu, "para" vai inteiro na próxima rodada
                        self._sujo = True
                    if not resp.get("erro"):
                        self._recente("move", pc, f"{de} → {para}", tam)
                elif tipo == "apaga":
                    self._mandar(w, sessao, {"t": "apaga", "rel": op[1]})
                    await w.drain()
                    resp = await self._esperar_ok(r, sessao)
                    with self._trava:
                        self.indice.setdefault(id, {}).pop(op[1], None)
                        self._sujo = True
                    if resp.get("feito") == "lixeira":
                        self._recente("apaga", pc, op[1], 0)
                else:
                    await self._enviar_arquivo(r, w, sessao, id, pc, pasta, *op[1:])
            self._mandar(w, sessao, {"t": "fim"})
            await w.drain()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.info("envio para %s interrompido: %s", id, e)
        finally:
            self._enviando.discard(id)
            if con:
                con[1].close()
            if self._acordar is not None:
                self._acordar.set()  # o que mudou durante o envio vai já

    async def _enviar_arquivo(self, r, w, sessao, id, pc, pasta, rel, tam, ms):
        caminho = os.path.join(pasta, *rel.split("/"))
        try:
            f = open(caminho, "rb")
        except OSError:
            return  # em uso: tenta na próxima rodada
        chave = f"env:{id}:{rel}"
        self.transf[chave] = {"id": id, "pc": pc, "arquivo": rel, "feito": 0, "tam": tam, "dir": "env"}
        try:
            self._mandar(w, sessao, {"t": "arq", "tipo": "pasta", "rel": rel, "tam": tam, "mt": ms})
            feito = 0
            while feito < tam:
                pedaco = await asyncio.to_thread(f.read, min(PEDACO, tam - feito))
                if not pedaco:
                    raise OSError("arquivo encolheu durante o envio")
                p.escrever_quadro(w, sessao.cifrar(b"D" + pedaco))
                await w.drain()
                feito += len(pedaco)
                self.transf[chave]["feito"] = feito
            await w.drain()
            resp = await self._esperar_ok(r, sessao)
        finally:
            f.close()
            self.transf.pop(chave, None)
        if resp.get("erro"):
            log.info("%s recusou %s: %s", pc, rel, resp["erro"])
            return
        self._marcar(id, rel, tam, ms)
        self._recente("env", pc, rel, tam)
        log.info("enviado para %s: %s (%s bytes)", pc, rel, tam)

    def _recente(self, dir, pc, arquivo, tam):
        self.recentes.insert(0, {"dir": dir, "pc": pc, "arquivo": arquivo, "tam": tam, "quando": time.time()})
        del self.recentes[12:]

    # ------------------------------------------------------------ área de transferência
    def _area_mudou(self, formato, dados):
        """Chamado pela thread da área de transferência quando o usuário copia algo."""
        if not self.cfg.get("area_transf", True) or self.loop is None:
            return
        self.loop.call_soon_threadsafe(self._difundir_clip, formato, dados)

    def _difundir_clip(self, formato, dados):
        if len(dados) > MAX_CLIP:
            return
        for id in self.pares():
            self._criar(self.enviar_clip(id, formato, dados))

    async def enviar_clip(self, id, formato, dados):
        con = await self._conectar(id)
        if not con:
            return False
        r, w, sessao = con
        try:
            z = await asyncio.to_thread(zlib.compress, dados, 1)
            self._mandar(w, sessao, {"t": "clip", "fmt": formato, "tam": len(z)})
            for i in range(0, len(z), PEDACO):
                p.escrever_quadro(w, sessao.cifrar(b"D" + z[i:i + PEDACO]))
                await w.drain()
            await self._esperar_ok(r, sessao)
            self._mandar(w, sessao, {"t": "fim"})
            await w.drain()
            log.info("área de transferência (%s, %s bytes) enviada para %s", formato, len(dados), id)
            return True
        except Exception as e:
            log.info("área de transferência para %s: %s", id, e)
            return False
        finally:
            w.close()

    # ------------------------------------------------------------ recebimento
    async def receber(self, r, w, sessao, ola):
        """Conexão de arquivo que outro PC abriu para cá (ServidorRemoto desvia para cá)."""
        id = ola.get("id")
        pc = (self.pares().get(id) or {}).get("nome") or ola.get("nome") or id
        recebidos = []
        try:
            while True:
                m = p.decodificar(sessao.decifrar(await asyncio.wait_for(p.ler_quadro(r), ESPERA_OK)))
                t = m.get("t")
                if t == "fim":
                    break
                if t == "clip":
                    await self._receber_clip(r, w, sessao, m)
                elif t == "arq":
                    nome = await self._receber_arquivo(r, w, sessao, id, pc, m)
                    if nome:
                        recebidos.append(nome)
                elif t in ("apaga", "move"):
                    resp = await asyncio.to_thread(self._aplicar, id, pc, m)
                    self._mandar(w, sessao, resp)
                    await w.drain()
                else:
                    raise ValueError(f"mensagem inesperada {t}")
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError):
            pass
        except Exception as e:
            log.info("recebimento de %s: %s", pc, e)
        finally:
            w.close()
            await asyncio.to_thread(self._salvar)
            if recebidos and self.avisar:
                txt = recebidos[0] if len(recebidos) == 1 else f"{len(recebidos)} arquivos"
                try:
                    self.avisar(f"Arquivo recebido de {pc}", txt)
                except Exception:
                    pass

    def _aplicar(self, id, pc, m):
        """O outro PC apagou ou moveu/renomeou algo na pasta dele → faço igual aqui (apagado vai p/ Lixeira).
        Se o arquivo daqui mudou e ainda não foi para lá, ele fica (e segue para lá depois)."""
        if not self.cfg.get("sinc_pastas", True):
            return {"t": "ok", "erro": "pastas desligadas neste PC"}
        pasta = self.pasta_de(id, pc)
        with self._trava:
            self._gen += 1
            idx = self.indice.setdefault(id, {})
            if m["t"] == "apaga":
                partes = rel_seguro(m.get("rel"))
                if not partes:
                    return {"t": "ok", "erro": "caminho inválido"}
                rel, c = m["rel"], os.path.join(pasta, *partes)
                ent = idx.pop(rel, None)
                self._sujo = True
                try:
                    if os.path.isdir(c):
                        if os.listdir(c):
                            return {"t": "ok", "feito": "mantido"}
                        os.rmdir(c)
                        return {"t": "ok", "feito": "pasta"}
                    st = os.stat(c)
                except FileNotFoundError:
                    return {"t": "ok", "feito": "nada"}
                except OSError as e:
                    return {"t": "ok", "erro": str(e)}
                if ent is None or [st.st_size, carimbo(st)] != ent:
                    return {"t": "ok", "feito": "mantido"}  # mudou aqui: não apago
                try:
                    self.lixeira(c)
                except OSError as e:
                    idx[rel] = ent
                    return {"t": "ok", "erro": str(e)}
                self._recente("apaga", pc, rel, ent[0])
                log.info("%s apagou %s: foi para a Lixeira", pc, rel)
                return {"t": "ok", "feito": "lixeira"}
            de, para = rel_seguro(m.get("de")), rel_seguro(m.get("para"))
            if not de or not para:
                return {"t": "ok", "erro": "caminho inválido"}
            cde, cpara = os.path.join(pasta, *de), os.path.join(pasta, *para)
            ent = idx.get(m["de"])
            try:
                st = os.stat(cde)
            except OSError:
                return {"t": "ok", "erro": "não tenho o arquivo"}
            if ent is None or [st.st_size, carimbo(st)] != ent or os.path.exists(cpara):
                return {"t": "ok", "erro": "arquivo diferente aqui"}
            try:
                os.makedirs(os.path.dirname(cpara), exist_ok=True)
                os.replace(cde, cpara)
            except OSError as e:
                return {"t": "ok", "erro": str(e)}
            del idx[m["de"]]
            idx[m["para"]] = ent
            self._sujo = True
            self._recente("move", pc, f"{m['de']} → {m['para']}", ent[0])
            return {"t": "ok"}

    async def _dados(self, r, sessao, tam, ao_pedaco):
        feito = 0
        while feito < tam:
            b = sessao.decifrar(await asyncio.wait_for(p.ler_quadro(r), ESPERA_OK))
            if b[:1] != b"D" or feito + len(b) - 1 > tam:
                raise ValueError("pedaço inválido")
            await ao_pedaco(b[1:])
            feito += len(b) - 1
        return feito

    async def _receber_clip(self, r, w, sessao, m):
        tam = int(m.get("tam") or 0)
        if not 0 < tam <= MAX_CLIP or m.get("fmt") not in ("txt", "dib"):
            raise ValueError("área de transferência inválida")
        partes = []

        async def junta(x):
            partes.append(x)
        await self._dados(r, sessao, tam, junta)
        dados = await asyncio.to_thread(lambda: zlib.decompressobj().decompress(b"".join(partes), MAX_CLIP))
        if self.cfg.get("area_transf", True) and self.area is not None:
            self.area.definir(m["fmt"], dados)
        self._mandar(w, sessao, {"t": "ok"})
        await w.drain()

    async def _receber_arquivo(self, r, w, sessao, id, pc, m):
        partes = rel_seguro(m.get("rel"))
        tam, ms = m.get("tam"), m.get("mt")
        if m.get("tipo") == "dir" and partes:
            ok = bool(self.cfg.get("sinc_pastas", True))
            if ok:
                def criar():
                    with self._trava:
                        self._gen += 1
                        os.makedirs(os.path.join(self.pasta_de(id, pc), *partes), exist_ok=True)
                        self.indice.setdefault(id, {})[m["rel"]] = [-1, 0]
                        self._sujo = True
                await asyncio.to_thread(criar)
            self._mandar(w, sessao, {"t": "ok"} if ok else {"t": "ok", "erro": "pastas desligadas neste PC"})
            await w.drain()
            return None
        if not partes or not isinstance(tam, int) or tam < 0 or not isinstance(ms, int):
            raise ValueError("cabeçalho de arquivo inválido")
        aceita = bool(self.cfg.get("sinc_pastas", True))
        pasta = await asyncio.to_thread(self.pasta_de, id, pc)
        final = os.path.join(pasta, *partes)
        tmp = final + ".alqtmp"
        chave = f"rec:{id}:{m['rel']}"
        f = None
        if aceita:
            await asyncio.to_thread(os.makedirs, os.path.dirname(final), exist_ok=True)
            f = await asyncio.to_thread(open, tmp, "wb")
            self.transf[chave] = {"id": id, "pc": pc, "arquivo": m["rel"], "feito": 0, "tam": tam, "dir": "rec"}

        async def grava(x):
            if f is not None:
                await asyncio.to_thread(f.write, x)
                self.transf[chave]["feito"] += len(x)
        try:
            await self._dados(r, sessao, tam, grava)
        except BaseException:
            if f is not None:
                f.close()
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            raise
        finally:
            self.transf.pop(chave, None)
        if f is None:
            self._mandar(w, sessao, {"t": "ok", "erro": "pastas desligadas neste PC"})
            await w.drain()
            return None
        f.close()

        def fechar():
            os.utime(tmp, ns=(ms * 1_000_000, ms * 1_000_000))
            with self._trava:
                self._gen += 1
                idx = self.indice.setdefault(id, {})
                rel, destino = m["rel"], final
                try:
                    st = os.stat(final)
                    local = [st.st_size, carimbo(st)]
                except OSError:
                    local = None
                if local is not None and local != idx.get(rel) and local != [tam, ms]:
                    # os dois lados mexeram no mesmo arquivo: fica o mais novo, o outro vira "(conflito)"
                    if ms >= local[1]:
                        os.replace(final, nome_conflito(final))
                    else:
                        destino = nome_conflito(final)
                        rel = os.path.relpath(destino, pasta).replace(os.sep, "/")
                idx[rel] = [tam, ms]  # antes de aparecer: a varredura não devolve
                self._sujo = True
                os.replace(tmp, destino)
                return rel
        try:
            rel = await asyncio.to_thread(fechar)
        except OSError as e:  # destino aberto em outro programa, por exemplo
            log.info("não gravei %s: %s", final, e)
            try:
                os.remove(tmp)
            except OSError:
                pass
            self._mandar(w, sessao, {"t": "ok", "erro": str(e)})
            await w.drain()
            return None
        self._recente("rec", pc, rel, tam)
        log.info("recebido de %s: %s (%s bytes)", pc, rel, tam)
        self._mandar(w, sessao, {"t": "ok"})
        await w.drain()
        return rel

    # ------------------------------------------------------------ tela
    def estado(self):
        return {"area": bool(self.cfg.get("area_transf", True)), "pastas": bool(self.cfg.get("sinc_pastas", True)),
                "base": self.base, "transf": list(self.transf.values()), "recentes": list(self.recentes)}
