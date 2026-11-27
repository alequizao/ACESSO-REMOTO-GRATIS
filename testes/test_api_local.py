# Alequizão Mouse — desenvolvido por Alequizão (instagram.com/alequizao)
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

import mouse


class GanchosFalsos:
    def __init__(self, *callbacks):
        self.callbacks = callbacks
        self.capturando = self.sendo_controlado = False
        self.ligado = False

    def iniciar(self):
        self.ligado = True

    def parar(self):
        self.ligado = False


@pytest.fixture
async def cli(tmp_path):
    ag = mouse.Agente(str(tmp_path), porta_tcp=0, porta_udp=0, url_encontro=None, destinos=[],
                      fabrica_ganchos=GanchosFalsos)
    await ag.iniciar()
    c = TestClient(TestServer(mouse.criar_app(ag)))
    await c.start_server()
    c.agente, c.pasta = ag, tmp_path
    yield c
    await ag.parar()
    await c.close()


async def estado(cli):
    r = await cli.get('/api/estado')
    assert r.status == 200
    return await r.json()


async def test_estado_inicial_sem_codigo(cli):
    e = await estado(cli)
    assert e['versao'] == mouse.VERSAO
    assert e['tem_codigo'] is False and e['aviso_curto'] is False
    assert e['ligado'] is True and e['pcs'] == []
    assert len(e['meu']['id']) == 12 and e['arranjo'] == [e['meu']['id']]
    assert isinstance(e['rede_publica'], bool)


async def test_codigo_curto_avisa_e_nao_grava_texto(cli):
    r = await cli.post('/api/codigo', json={'codigo': '123456'})
    assert r.status == 200
    e = await estado(cli)
    assert e['tem_codigo'] is True and e['aviso_curto'] is True
    texto = (cli.pasta / 'config.json').read_text(encoding='utf-8')
    assert '123456' not in texto
    cfg = json.loads(texto)
    assert len(cfg['chave']) == 64 and len(cfg['id_grupo']) == 32
    assert cli.agente.rede is not None and cli.agente.ganchos.ligado
    # código longo tira o aviso; vazio apaga
    await cli.post('/api/codigo', json={'codigo': 'casa-da-praia-2026'})
    assert (await estado(cli))['aviso_curto'] is False
    await cli.post('/api/codigo', json={'codigo': ''})
    e = await estado(cli)
    assert e['tem_codigo'] is False and cli.agente.rede is None


async def test_ligar_desligar(cli):
    await cli.post('/api/codigo', json={'codigo': 'codigo-de-teste'})
    r = await cli.post('/api/ligar', json={'ligado': False})
    assert (await r.json())['ligado'] is False and cli.agente.rede is None
    r = await cli.post('/api/ligar', json={'ligado': True})
    assert (await r.json())['ligado'] is True and cli.agente.rede is not None


async def test_arranjo_muda_a_ordem(cli):
    eu = (await estado(cli))['meu']['id']
    outro = 'abcdefabcdef'
    r = await cli.post('/api/arranjo', json={'ordem': [outro, eu]})
    assert r.status == 200
    assert (await estado(cli))['arranjo'] == [outro, eu]
    r = await cli.post('/api/arranjo', json={'ordem': [eu, outro]})
    assert (await estado(cli))['arranjo'] == [eu, outro]
    # PC fora da fileira ativa (offline) não vira vizinho do mouse
    assert cli.agente.ativo.ordem == [eu]
    r = await cli.post('/api/arranjo', json={'ordem': ['nao-e-id']})
    assert r.status == 400


async def test_origem_estranha_recusada(cli):
    r = await cli.post('/api/ligar', json={'ligado': False}, headers={'Origin': 'https://site-mau.com'})
    assert r.status == 403
    r = await cli.post('/api/ligar', data='ligado=0', headers={'Content-Type': 'application/x-www-form-urlencoded'})
    assert r.status == 415


async def test_dois_agentes_conectam_e_atravessam(tmp_path):
    import asyncio
    a = mouse.Agente(str(tmp_path / 'a'), porta_tcp=0, porta_udp=0, url_encontro=None, destinos=[],
                     fabrica_ganchos=GanchosFalsos)
    b = mouse.Agente(str(tmp_path / 'b'), porta_tcp=0, porta_udp=0, url_encontro=None, destinos=[],
                     fabrica_ganchos=GanchosFalsos)
    try:
        for ag in (a, b):
            await ag.iniciar()
            await ag.definir_codigo('mesmo-codigo-123')
        porta_b = b.rede._servidor.sockets[0].getsockname()[1]
        a._discar(b.meu_id, {'ips': ['127.0.0.1'], 'porta': porta_b})
        for _ in range(150):
            if (b.meu_id in a.ativo.ordem and a.meu_id in b.ativo.ordem
                    and a.arranjo.ordem == b.arranjo.ordem):
                break
            await asyncio.sleep(0.02)
        assert a.arranjo.ordem == b.arranjo.ordem and len(a.arranjo.ordem) == 2
        assert a.estado()['pcs'][0]['online'] is True
        # põe A à esquerda de B e leva o mouse de A até a borda direita
        a.definir_arranjo([a.meu_id, b.meu_id])
        tx, ty, w, h = a.tela
        # 1.5.2: começa desativado → a borda não leva o mouse
        assert a.estado()['mouse_entre'] is False
        a._ev_mov((tx + w - 1, ty + h // 2), (5, 0))
        assert a.controle.alvo is None
        a.definir_mouse_entre(True)
        a._ev_mov((tx + w - 1, ty + h // 2), (5, 0))
        assert a.controle.alvo == b.meu_id and a.ganchos.capturando
        for _ in range(100):
            if b.alvo.controlador == a.meu_id:
                break
            await asyncio.sleep(0.02)
        assert b.alvo.controlador == a.meu_id and b.ganchos.sendo_controlado
        # desativar no meio do controle devolve o ponteiro para A na hora
        a.definir_mouse_entre(False)
        assert a.controle.alvo is None and not a.ganchos.capturando
        for _ in range(100):
            if b.alvo.controlador is None:
                break
            await asyncio.sleep(0.02)
        assert b.alvo.controlador is None
        a.definir_mouse_entre(True)
        a._ev_mov((tx + w - 1, ty + h // 2), (5, 0))
        for _ in range(100):
            if b.alvo.controlador == a.meu_id:
                break
            await asyncio.sleep(0.02)
        # mexer no mouse físico de B devolve o controle para A
        b._ev_fisico()
        for _ in range(100):
            if a.controle.alvo is None:
                break
            await asyncio.sleep(0.02)
        assert a.controle.alvo is None and not a.ganchos.capturando
    finally:
        await a.parar()
        await b.parar()


async def test_renomear_este_pc_e_apelido(cli):
    e = await estado(cli)
    meu = e['meu']['id']
    r = await cli.post('/api/nome', json={'id': meu, 'nome': '  Sala   do Alex '})
    assert r.status == 200 and (await r.json())['meu']['nome'] == 'Sala do Alex'
    cfg = json.loads((cli.pasta / 'config.json').read_text(encoding='utf-8'))
    assert cfg['meu_nome'] == 'Sala do Alex'
    r = await cli.post('/api/nome', json={'id': 'abcdef012345', 'nome': 'Notebook'})
    assert r.status == 200
    cfg = json.loads((cli.pasta / 'config.json').read_text(encoding='utf-8'))
    assert cfg['apelidos'] == {meu: 'Sala do Alex', 'abcdef012345': 'Notebook'}
    r = await cli.post('/api/nome', json={'id': 'abcdef012345', 'nome': ''})
    cfg = json.loads((cli.pasta / 'config.json').read_text(encoding='utf-8'))
    assert cfg['apelidos'] == {meu: 'Sala do Alex'}
    assert (await cli.post('/api/nome', json={'id': '../x', 'nome': 'a'})).status == 400
    assert 'ip' in (await estado(cli))['meu']


def test_ip_rede_prefere_local():
    assert mouse._ip_rede(['54.1.2.3', '192.168.0.10']) == '192.168.0.10'
    assert mouse._ip_rede(['54.1.2.3']) == '54.1.2.3'
    assert mouse._ip_rede([]) == ''


def test_sinc_aplica_nomes_do_grupo_e_acorda_atualizacao(tmp_path):
    ag = mouse.Agente(str(tmp_path))
    ag._sinc_pendente.clear()
    mouse.ACORDAR_ATUALIZACAO.clear()
    ag.aplicar_sinc({'nomes': {ag.meu_id: 'Caixa 1', 'abcdef012345': 'Notebook'}, 'versao': '99.0.0'})
    assert ag.nome == 'Caixa 1' and ag.cfg['apelidos']['abcdef012345'] == 'Notebook'
    assert mouse.ACORDAR_ATUALIZACAO.is_set()
    ag.aplicar_sinc({'nomes': {}, 'versao': mouse.VERSAO})  # renomeado de volta em outro PC
    assert ag.cfg['apelidos'] == {} and ag.nome != 'Caixa 1'
    ag._sinc_pendente.append({'id': 'abcdef012345', 'nome': 'X'})
    ag.aplicar_sinc({'nomes': {'abcdef012345': 'velho'}})  # troca nossa ainda não enviada: não desfaz
    assert 'abcdef012345' not in ag.cfg['apelidos']


async def test_buscar_atualizacao(cli, monkeypatch):
    mouse.ACORDAR_ATUALIZACAO.clear()
    monkeypatch.setattr(mouse, 'baixar', lambda *a, **k: b'{"versao": "99.0.0"}')
    d = await (await cli.post('/api/atualizar', json={})).json()
    assert d['nova'] == '99.0.0' and mouse.ACORDAR_ATUALIZACAO.is_set()
    mouse.ACORDAR_ATUALIZACAO.clear()
    monkeypatch.setattr(mouse, 'baixar', lambda *a, **k: ('{"versao": "%s"}' % mouse.VERSAO).encode())
    d = await (await cli.post('/api/atualizar', json={})).json()
    assert d['nova'] is None and not mouse.ACORDAR_ATUALIZACAO.is_set()


async def test_mouse_entre_maquinas_api_e_padrao_desativado(cli):
    e = await estado(cli)
    assert e['mouse_entre'] is False
    r = await cli.post('/api/mouse_entre', json={'ativo': True})
    assert r.status == 200 and (await r.json())['mouse_entre'] is True
    r = await cli.post('/api/mouse_entre', json={'ativo': False})
    assert (await r.json())['mouse_entre'] is False
