# ACESSO REMOTO GRÁTIS · Alequizão Remoto

**Programa gratuito e de código aberto para Windows 10 e 11:** um só mouse e teclado para vários PCs,
acesso remoto à tela de outro PC, copiar e colar entre PCs e envio de arquivos de qualquer tipo.
Funciona na mesma rede e **pela internet**, sem abrir portas no roteador e sem conta, tudo
criptografado de ponta a ponta com o código do seu grupo.

<p>
<a href="https://alequizao.com/remoto/"><b>⬇ Baixar para Windows</b></a> ·
<a href="docs/MANUAL.md"><b>📖 Manual de uso</b></a> ·
<a href="https://alequizao.com/remoto/manual/">Manual online</a> ·
<a href="https://wa.me/5582988717072"><b>💬 WhatsApp</b></a>
</p>

![Licença MIT](https://img.shields.io/badge/licença-MIT-2563EB) ![Windows 10 e 11](https://img.shields.io/badge/Windows-10%20%7C%2011-2563EB) ![Python 3](https://img.shields.io/badge/Python-3-2563EB) ![Grátis](https://img.shields.io/badge/preço-grátis-16A34A)

## 📸 Telas do programa

| Tela principal | PCs do grupo |
|:---:|:---:|
| <img src="docs/img/tela-completa.png" width="420" alt="Tela principal do Alequizão Remoto"> | <img src="docs/img/pcs-do-grupo.png" width="420" alt="PCs do grupo, direto e pela internet"> |

<details>
<summary>Mais telas</summary>

| Posição dos PCs | Arquivos e copiar/colar |
|:---:|:---:|
| <img src="docs/img/posicao-dos-pcs.png" width="420" alt="Posição dos PCs"> | <img src="docs/img/arquivos.png" width="420" alt="Arquivos e copiar/colar"> |

| Topo da tela |
|:---:|
| <img src="docs/img/inicio.png" width="420" alt="Topo da tela"> |

</details>

*Telas com dados fictícios.*

## ✨ O que ele faz

- **Um mouse para vários PCs** — leve o ponteiro até a borda da tela e ele passa para o PC do lado; o teclado vai junto (estilo Mouse Without Borders / Synergy).
- **Acesso remoto** — veja e controle a tela de outro PC do grupo, com qualidade que se ajusta à conexão. Quem está no PC controlado retoma a vez na hora.
- **Copiar e colar entre PCs** — textos e imagens: Ctrl+C num PC, Ctrl+V em outro.
- **Envio de arquivos** — a pasta `Downloads\Alequizão Remoto` tem uma pasta para cada PC e fica espelhada nos dois lados: criar, alterar, renomear, mover e apagar (vai para a Lixeira do outro PC). Também dá para arrastar arquivos para cima do PC na tela.
- **Pela internet** — PCs em lugares diferentes se acham sozinhos: primeiro tenta a ligação direta; se não der, usa uma ponte que só repassa dados cifrados.
- **Atualiza sozinho** — com conferência de sha256 de cada arquivo.
- **Emergência** — `Ctrl + Alt + Home` traz o mouse de volta ao PC em que você está.

## 🚀 Como usar (resumo)

1. Instale em cada PC: https://alequizao.com/remoto/
2. Digite **o mesmo código** (8+ caracteres) em todos e clique em **Salvar**.
3. Arrume a ordem dos PCs em **Posição dos PCs** e use o mouse entre eles.
4. Clique em **Controlar** para abrir a tela de outro PC.

O passo a passo completo, com imagens, está no **[manual de uso](docs/MANUAL.md)**.

## 🔒 Segurança

- O código do grupo vira a chave de criptografia (nunca sai do PC em texto). Só quem tem o mesmo código se liga.
- Tudo é cifrado de PC a PC: mouse, teclado, tela, área de transferência e arquivos — inclusive pela ponte.
- A ponte (`ponte/ponte_servidor.py`) só junta duas conexões do mesmo grupo e repassa bytes cifrados; não tem a chave.
- A interface local (porta 47932) só aceita a própria página do programa (checagem de `Origin`).

## 🧩 Como funciona

| Parte | Arquivo | Função |
|---|---|---|
| Agente | `agente/mouse.py` | programa principal: bandeja, interface web local, atualização |
| Rede | `agente/rede.py`, `agente/descoberta.py` | descoberta por broadcast UDP 47930, conexão TCP 47931, batimento |
| Encontro | `site/api/encontro.php` | PCs do mesmo grupo em redes diferentes se encontram |
| Ponte | `agente/ponte.py`, `ponte/ponte_servidor.py` | caminho pela internet quando não há ligação direta (TCP 47939) |
| Controle remoto | `agente/remoto.py`, `agente/captura.py` | tela ao vivo e entrada à distância (TCP 47933) |
| Arquivos e área de transferência | `agente/compartilha.py`, `agente/area.py` | pasta espelhada, Lixeira, conflitos, copiar/colar |
| Criptografia | `agente/cripto.py`, `agente/protocolo.py` | chave derivada do código, quadros cifrados |
| Entrada no Windows | `agente/win_entrada.py`, `agente/controle.py`, `agente/teclas.py` | captura e injeção de mouse/teclado |
| Instalador | `pacote/build.sh`, `pacote/instalador.nsi` | Python embutido + NSIS, firewall e início com o Windows |

## 🛠 Desenvolvimento

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest -q          # testes (rodam no Linux, com área de transferência e telas falsas)
python3 docs/gerar_manual.py 1.4.1   # gera site/manual/index.html a partir de docs/MANUAL.md
```

`publicar.sh` é o script de publicação do autor (gera o instalador e sobe no servidor dele); para usar
no seu próprio servidor, troque o destino `W=` e as URLs (`SITE` e `URL_ENCONTRO` em `agente/mouse.py`, `PONTE` em `agente/ponte.py`).

Projeto e plano originais: `docs/2026-11-26-mouse-design.md`, `docs/2026-11-26-controle-remoto-design.md`, `docs/plans/`.

## ❓ Perguntas frequentes

**É grátis mesmo?** Sim, sem anúncios, sem conta e sem limite de tempo.
**Precisa de internet?** Não na mesma rede. Pela internet funciona com PCs em qualquer lugar do mundo.
**Funciona no Mac ou Linux?** Por enquanto só Windows 10 e 11.
**A ponte vê o que eu faço?** Não: tudo passa cifrado com a chave do seu grupo.

*Palavras-chave: acesso remoto grátis, controle remoto de PC, um mouse para vários computadores, compartilhar mouse e teclado, alternativa ao AnyDesk, TeamViewer, Mouse Without Borders e Synergy, transferir arquivos entre PCs, área de transferência compartilhada, Windows.*

## 👨‍💻 Desenvolvedor

Sistema desenvolvido por **Alequizao**.

- **WhatsApp:** [(82) 98871-7072](https://wa.me/5582988717072)
- **E-mail:** alequizao.dev@gmail.com
- **GitHub:** [@alequizao](https://github.com/alequizao)
- **Instagram:** [@alequizao](https://instagram.com/alequizao)

Quer um sistema como este para o seu negócio? Entre em contato.

---

© 2026 Alequizao · Código aberto sob a [licença MIT](LICENSE).
