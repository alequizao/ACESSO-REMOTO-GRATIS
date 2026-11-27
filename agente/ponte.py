"""Ponte pela VPS: quando a conexão direta não dá (PCs em redes diferentes, em qualquer lugar do mundo),
os dois se ligam através da ponte em alequizao.com, sem abrir porta no roteador.

A ponte só repassa bytes: o aperto de mão e a sessão AES-GCM continuam de PC a PC, com o código do grupo.
Desenvolvido por Alequizão (instagram.com/alequizao)
"""
import asyncio
import json
import logging

import protocolo as p

log = logging.getLogger("mouse.ponte")
PONTE = ("179.199.136.173", 47939)
SILENCIO_OUVINTE = 70   # a ponte bate a cada 25 s; sem nada por 70 s, reconecta


async def _abrir(endereco, pedido, espera):
    from rede import sem_atraso
    r, w = await asyncio.wait_for(asyncio.open_connection(*endereco), espera)
    sem_atraso(w)
    b = json.dumps(pedido, separators=(",", ":")).encode()
    p.escrever_quadro(w, b)
    await w.drain()
    return r, w


async def _resposta(r, espera):
    return json.loads(await asyncio.wait_for(p.ler_quadro(r, 1024), espera))


async def discar(grupo, para, canal, endereco=PONTE, espera=6.0):
    """(reader, writer) já emendados no PC `para`, ou None se ele não está na ponte."""
    if not endereco:
        return None
    w = None
    try:
        r, w = await _abrir(endereco, {"ponte": "discar", "grupo": grupo, "para": para, "canal": canal}, espera)
        if (await _resposta(r, espera)).get("t") == "ligado":
            return r, w
    except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
        log.debug("ponte (discar %s): %s", para, e)
    if w is not None:
        w.close()
    return None


class Ouvinte:
    """Fica registrado na ponte; a cada chamada entrega (reader, writer) para `ao_chegar` e volta a ouvir."""

    def __init__(self, grupo, meu_id, canal, ao_chegar, endereco=PONTE):
        self.grupo, self.meu_id, self.canal, self.ao_chegar, self.endereco = grupo, meu_id, canal, ao_chegar, endereco
        self.tarefa = None
        self.ligado = False      # registrado na ponte agora
        self._w = None
        self._atendendo = set()

    def iniciar(self):
        if self.endereco and self.tarefa is None:
            self.tarefa = asyncio.ensure_future(self._laco())

    def parar(self):
        if self.tarefa:
            self.tarefa.cancel()
            self.tarefa = None
        if self._w:
            self._w.close()
        for t in list(self._atendendo):
            t.cancel()
        self.ligado = False

    async def _laco(self):
        espera = 1.0
        while True:
            w = None
            try:
                r, w = await _abrir(self.endereco, {"ponte": "ouvir", "grupo": self.grupo, "id": self.meu_id,
                                                    "canal": self.canal}, 8)
                self._w, self.ligado = w, True
                while True:
                    m = await _resposta(r, SILENCIO_OUVINTE)
                    espera = 1.0
                    if m.get("t") == "ligado":
                        self._w = None
                        t = asyncio.ensure_future(self.ao_chegar(r, w))
                        self._atendendo.add(t)
                        t.add_done_callback(self._atendendo.discard)
                        w = None
                        break
            except asyncio.CancelledError:
                if w is not None:
                    w.close()
                raise
            except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError) as e:
                log.debug("ponte (ouvir %s): %s", self.canal, e)
                if w is not None:
                    w.close()
                self._w, self.ligado = None, False
                await asyncio.sleep(espera)
                espera = min(espera * 2, 30.0)
