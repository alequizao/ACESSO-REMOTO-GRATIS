# Alequizão Mouse — design (26/11/2026)

## Intenção
Um mouse e um teclado só para vários PCs Windows na mesma mesa. O usuário instala um `.exe` em cada PC,
digita o **mesmo código** (ex.: `alequizao`, `123456`) em todos, e os PCs viram um grupo: o mouse sai pela
borda da tela de um PC e aparece no outro, e o teclado vai junto. Página e download em
https://alequizao.com/mouse/. Uso pessoal do Alequizão (PCs dele: Nitro DESKTOP-Q9M75N1 e notebook ALEX-VLT,
os dois na mesma rede).

## Objetivos
- Mesmo código = mesmo grupo. Nada de IP, servidor/cliente ou configuração manual.
- Atravessar a borda da tela entre PCs com atraso imperceptível na rede local.
- Teclado segue o mouse (digita no PC onde o ponteiro está).
- Qualquer PC do grupo pode ser o "dono" do mouse físico (simétrico): quem mexe o mouse de um PC controla os outros.
- Arrumar as posições dos PCs arrastando quadrinhos (quem fica à esquerda/direita).
- Padrão da casa: instalador NSIS gerado no Linux, atualização automática obrigatória e silenciosa,
  inicia com o Windows, ícone próprio, "Desenvolvido por Alequizão" clicável (instagram.com/alequizao),
  títulos em pt-BR, e-mail para alequizao.dev@gmail.com a cada publicação.

## Não-objetivos (v1)
- macOS/Linux; tela de login do Windows e janelas de UAC (o Windows não permite).
- Passar por internet entre casas diferentes (relay pela VPS fica para depois).
- Arrastar arquivos entre PCs.
- Área de transferência: **fica fora da v1** (decisão do construtor: dá para entrar numa 1.1 só com texto).

## Anti-objetivos (falha mesmo funcionando)
- Atraso perceptível ou ponteiro "engasgando".
- Mouse preso no outro PC sem jeito de voltar → sempre existe o atalho de emergência **Ctrl+Alt+Home**
  (volta o controle para o PC físico) e queda de conexão devolve o controle na hora.
- Teclas digitadas indo para o PC errado, ou senha/código vazando na rede: tudo criptografado com chave
  derivada do código; o código nunca sai do PC em texto.
- Precisar de qualquer configuração de rede pelo usuário.

## Abordagens consideradas
1. **Programa próprio, conexão direta na rede local (ESCOLHIDA pelo usuário).** Controle total, funciona
   por código, mesmo pipeline do Alequizão Terminal.
2. Embrulhar o Input Leap/Barrier: maduro, mas não nasce para "código"; embrulho frágil (IPs, certificados,
   papel servidor/cliente) e sem a cara do Alequizão.
3. Tudo via VPS: funciona em qualquer lugar, mas cada movimento vai e volta ao servidor → atraso. Descartado
   para PCs na mesma mesa; pode virar reserva no futuro.

## Como funciona (decidido)
**Pilha:** igual ao Alequizão Terminal (`/root/projetos/terminal-app`): Python 3.12 embeddable + NSIS,
gerado 100% no Linux; tela = página web local aberta em janela do Edge em modo app; agente em segundo
plano com `--fundo` no início do Windows. Entrada/saída de mouse e teclado por `ctypes` (hooks
`WH_MOUSE_LL`/`WH_KEYBOARD_LL` para capturar e suprimir, `SendInput` para injetar). Criptografia com
`cryptography`.

**Código → grupo:**
- `chave = scrypt(código normalizado (trim, minúsculas), sal fixo "alequizao-mouse")`.
- `id_grupo = HMAC(chave, "grupo")[:16]` — é o único identificador que circula; não revela o código.
- Mensagens entre PCs: AES-GCM com `chave`; cada conexão faz um desafio/resposta com a chave antes de aceitar
  qualquer evento (PC com código diferente é recusado).

**Descoberta (duas vias, ao mesmo tempo):**
- Rede local: broadcast UDP a cada 2 s na porta 47930 com `id_grupo`, nome do PC, porta TCP e resolução.
- VPS (encontro): `POST https://alequizao.com/mouse/api/encontro.php` com `id_grupo`, nome, IPs locais e porta;
  devolve os outros PCs do grupo vistos nos últimos 60 s. Serve quando o broadcast é bloqueado (Wi-Fi com
  isolamento, sub-redes). Guarda só em arquivo/SQLite com expiração; sem dados de teclado/mouse.

**Transporte:** TCP direto PC↔PC (porta 47931, `TCP_NODELAY`), quadros criptografados. Movimento do mouse em
deltas relativos agrupados a cada ~4 ms. Batimento a cada 1 s; 3 s sem resposta = PC fora, controle volta.

**Controle (simétrico):**
- Cada PC captura o próprio mouse/teclado. Quando o ponteiro local encosta na borda que tem vizinho, o PC
  passa a suprimir a entrada local e enviar ao vizinho; o ponteiro local fica parado na borda (oculto).
- O PC alvo injeta os eventos e avisa quando o ponteiro dele sai por uma borda; o controlador então troca de
  alvo (volta para casa ou segue para o próximo PC da fila).
- Posição de entrada proporcional à altura (y em % da tela). Vários monitores num PC = retângulo virtual
  inteiro (`SM_*VIRTUALSCREEN`).
- Teclas modificadoras são soltas no alvo ao trocar de PC (evita Ctrl/Shift "grudado").

**Arranjo:** uma fileira horizontal (esquerda→direita) na v1. Editado em qualquer PC arrastando quadrinhos;
a fileira é compartilhada pelo grupo (última edição vence, com carimbo de tempo). PC novo entra no fim à direita.

**Tela (janela do app):** campo do código (com olho para mostrar), botão Ligar/Desligar, lista dos PCs
achados (online/offline, latência), a fileira arrastável, atalho de emergência escrito na tela, versão e crédito.
Ícone na bandeja com Ligar/Desligar e Abrir.

**Instalação:** instalador pede administrador só para criar regras do Firewall do Windows (UDP 47930 e
TCP 47931, perfil privado/domínio) e instalar em `%LOCALAPPDATA%\AlequizaoMouse`; início com o Windows pelo
Registro do usuário. Atualização automática pelo mesmo esquema de `manifesto.json` do Terminal, sem perguntar.

**Site:** `/www/wwwroot/alequizao.com/mouse/` — página de download (pt-BR, SEO+GEO, ícone, crédito,
atualização forçada com `?v=`), `api/encontro.php`, `manifesto.json`, `versao.json`, instalador.
Fonte em `/root/projetos/mouse` com `publicar.sh` (build + publicação + e-mail). Entra no Vigia
(pasta com index, sem "_").

## Decisões do construtor (após revisão)
- **Janelas de administrador:** o agente roda **elevado**, por tarefa agendada "ao fazer logon, com privilégios
  mais altos" (criada pelo instalador, que já pede admin). Assim o mouse funciona também no Gerenciador de
  Tarefas, terminal admin e instaladores. O atualizador roda dentro do agente elevado. Só tela de login e a
  tela segura do UAC continuam fora.
- **Códigos curtos (ex. `123456`) são permitidos**, porque o usuário quer usá-los. Mitigação: scrypt pesado
  (~0,3 s por tentativa) e aviso na tela "código curto é mais fácil de adivinhar; use 8+ caracteres" quando
  tiver menos de 8. Risco aceito: rede da casa.
- **Rede "Pública" no Windows:** as regras de firewall valem para todos os perfis. Isso é seguro porque toda
  conexão passa pelo desafio com a chave do código. A tela mostra o perfil da rede e a latência de cada PC.
- **Dois mouses mexendo ao mesmo tempo:** a entrada física local sempre ganha. Se alguém mexe no mouse ou
  teclado do PC controlado, ele retoma o próprio ponteiro na hora e o controlador volta para a própria tela.

## Testes
- Linux: testes unitários de protocolo, criptografia, descoberta e lógica de bordas (sem Windows).
- Windows real: Nitro (`acer run`) e notebook VLT (`vlt run`), mesma rede — instalar, mesmo código, atravessar
  bordas, teclado, atalho de emergência, queda de rede, código diferente recusado.

## Fica com o construtor
Formato exato dos quadros, nomes de módulos, layout visual da tela (seguindo designi-alequizao), detalhes do
scrypt, estratégia de reconexão, tratamento de DPI (agente deve ser per-monitor DPI aware).
