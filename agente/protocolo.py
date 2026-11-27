"""Quadros no fio (4 bytes de tamanho + dados) e mensagens JSON compactas com campo t.

Controle remoto (porta 47933): além das mensagens JSON, a sessão leva quadros de imagem
binários: b"Q" + seq (u32) + largura (u16) + altura (u16) + JPEG.
"""
import json
import struct

MAX_QUADRO = 65536
MAX_IMAGEM = 8 * 1024 * 1024   # quadros de tela (JPEG) na conexão de controle remoto
TIPOS = {"oi", "ola", "bate", "entra", "mov", "bot", "roda", "tecla", "saiu", "solta", "arranjo",
         # controle remoto
         "mov_abs", "ok", "tela", "pede", "fim", "aviso",
         # pastas compartilhadas e área de transferência (1.4.0)
         "arq", "clip",
         # espelho completo das pastas (1.4.1): apagar (Lixeira) e mover/renomear
         "apaga", "move",
         # acesso pelo navegador do celular (1.5.0): texto digitado no teclado do celular
         "texto"}
_CAB_IMAGEM = struct.Struct(">IHH")


async def ler_quadro(reader, maximo=MAX_QUADRO) -> bytes:
    n = int.from_bytes(await reader.readexactly(4), "big")
    if n > maximo:
        raise ValueError("quadro grande demais")
    return await reader.readexactly(n)


def escrever_quadro(writer, dados: bytes, maximo=MAX_QUADRO) -> None:
    if len(dados) > maximo:
        raise ValueError("quadro grande demais")
    writer.write(len(dados).to_bytes(4, "big") + dados)


def eh_imagem(b: bytes) -> bool:
    return b[:1] in (b"Q", b"R")


def codificar_imagem(seq: int, largura: int, altura: int, jpeg: bytes) -> bytes:
    if not (0 < largura < 65536 and 0 < altura < 65536):
        raise ValueError("tamanho de imagem inválido")
    return b"Q" + _CAB_IMAGEM.pack(seq & 0xFFFFFFFF, largura, altura) + jpeg


_CAB_REGIAO = struct.Struct(">IHHHH")


def codificar_regiao(seq: int, x: int, y: int, largura: int, altura: int, jpeg: bytes) -> bytes:
    """Só o pedaço da tela que mudou: b"R" + seq (u32) + x, y, largura, altura (u16) + JPEG."""
    if not (0 < largura < 65536 and 0 < altura < 65536 and 0 <= x < 65536 and 0 <= y < 65536):
        raise ValueError("região inválida")
    return b"R" + _CAB_REGIAO.pack(seq & 0xFFFFFFFF, x, y, largura, altura) + jpeg


def decodificar_imagem(b: bytes):
    """b"Q"+cabeçalho+JPEG → (seq, largura, altura, jpeg)."""
    if b[:1] != b"Q" or len(b) < 1 + _CAB_IMAGEM.size:
        raise ValueError("quadro de imagem inválido")
    seq, w, h = _CAB_IMAGEM.unpack_from(b, 1)
    if not w or not h:
        raise ValueError("tamanho de imagem inválido")
    return seq, w, h, b[1 + _CAB_IMAGEM.size:]


def codificar(msg: dict) -> bytes:
    if msg.get("t") not in TIPOS:
        raise ValueError(f"tipo desconhecido: {msg.get('t')!r}")
    return json.dumps(msg, separators=(",", ":"), ensure_ascii=False).encode()


def decodificar(b: bytes) -> dict:
    try:
        msg = json.loads(b)
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("mensagem ilegível") from e
    if not isinstance(msg, dict) or msg.get("t") not in TIPOS:
        raise ValueError("tipo desconhecido")
    return msg
