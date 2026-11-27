"""Criptografia do Alequizão Remoto: código -> chave/grupo e sessão cifrada entre PCs."""
import hashlib
import hmac

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SAL = b"alequizao-mouse"


class Invalido(Exception):
    """Quadro que não decifra, fora de ordem ou repetido."""


def _normalizar(codigo: str) -> str:
    return codigo.strip().lower()


def derivar(codigo: str) -> tuple[bytes, str]:
    """(chave de 32 bytes, id_grupo em 32 hex). O código nunca sai daqui."""
    chave = hashlib.scrypt(_normalizar(codigo).encode(), salt=SAL, n=2**15, r=8, p=2,
                           dklen=32, maxmem=2**26)
    return chave, hmac.new(chave, b"grupo", hashlib.sha256).hexdigest()[:32]


def codigo_curto(codigo: str) -> bool:
    return len(_normalizar(codigo)) < 8


class Sessao:
    """AES-GCM com chave de sessão (HKDF) e nonce = direção(1) + contador(11)."""

    def __init__(self, chave: bytes, nonce_meu: bytes, nonce_dele: bytes, iniciador: bool):
        ini, resp = (nonce_meu, nonce_dele) if iniciador else (nonce_dele, nonce_meu)
        k = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                 info=b"sessao" + ini + resp).derive(chave)
        self._aes = AESGCM(k)
        self._dir_minha = 1 if iniciador else 2
        self._dir_dele = 2 if iniciador else 1
        self._cont = 0
        self._visto = -1

    def cifrar(self, dados: bytes) -> bytes:
        self._cont += 1
        nonce = bytes([self._dir_minha]) + self._cont.to_bytes(11, "big")
        return nonce + self._aes.encrypt(nonce, dados, None)

    def decifrar(self, dados: bytes) -> bytes:
        if len(dados) < 12 + 16 or dados[0] != self._dir_dele:
            raise Invalido("quadro inválido")
        cont = int.from_bytes(dados[1:12], "big")
        if cont <= self._visto:
            raise Invalido("quadro repetido ou fora de ordem")
        try:
            claro = self._aes.decrypt(dados[:12], dados[12:], None)
        except InvalidTag:
            raise Invalido("chave errada ou quadro adulterado") from None
        self._visto = cont
        return claro
