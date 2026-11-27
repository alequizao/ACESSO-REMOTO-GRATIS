# Alequizão Mouse 1.1 — Controle remoto na rede (26/11/2026)

## Intenção
O usuário testou a 1.0, que funcionou "muito bem, com um pequeno delay". Agora ele quer **controle de verdade, como acesso
remoto na rede**: abrir uma janela, ver a tela do outro PC do grupo ao vivo, clicar e digitar dentro dela. O app sobe
junto com o Windows, como já faz hoje.

## Objetivos
- Botão **"Controlar"** ao lado de cada PC online na lista. Ele abre uma janela com a tela daquele PC ao vivo.
- Mouse (posição absoluta, botões, roda) e teclado dentro da janela vão para o PC remoto.
- Fluido na rede local, perto de um AnyDesk: meta de 30 quadros por segundo e menos de 100 ms de atraso.
- Mesmo código, mesma chave e mesma criptografia AES-GCM da 1.0; um PC com outro código não vê nada.
- Reduzir o atraso do mouse da travessia de borda.
- `publicar.sh [versão]` com build, publicação, % de progresso e e-mail. A versão sobe para 1.1.0 e a atualização é automática.

## Não-objetivos (1.1)
- Acesso de fora de casa pela VPS (fica para depois).
- Som, transferência de arquivos, área de transferência e vários monitores à escolha. Na 1.1 a janela mostra o
  monitor principal.

## Abordagens
1. **Dentro do próprio Alequizão Mouse (ESCOLHIDA pelo usuário).** Usa o mesmo código e a mesma rede de hoje.
2. Embutir o RustDesk: é fluido, mas usa outro ID e outra senha, não funciona pelo código e fica com cara de remendo.
3. Área de Trabalho Remota do Windows: não existe no Windows Home e derruba quem está usando o PC. Descartada.

## Como funciona (decisões do construtor)
- **Captura:** DXGI Desktop Duplication via ctypes/comtypes, com GDI BitBlt como reserva. Só manda quadros quando a
  tela muda.
- **Codificação:** JPEG por quadro (Pillow, qualidade adaptativa pela latência). Isso evita empacotar ffmpeg/codec de
  vídeo e já roda liso na rede local. Se ainda ficar pesado, entra um codec de vídeo depois.
- **Transporte:** uma conexão TCP separada na porta 47933 (firewall `profile=any`), com o mesmo desafio e a mesma
  sessão cifrada. Assim a imagem não atrasa os eventos do mouse na porta 47931.
- **Visualizador:** a própria tela local (Edge `--app`) abre `/remoto/<id>`. O agente local repassa os quadros por
  WebSocket em 127.0.0.1 para um `<canvas>`, que converte os eventos em `mov_abs` (x,y em 0..1), botões, roda e teclas.
- **Lado controlado:** injeta tudo com o `win_entrada` que já existe. A entrada física local continua ganhando, e
  quem está no PC vê um aviso discreto "Controlado por <nome>".
- **Atraso do mouse da 1.0:** mandar cada movimento na hora (sem esperar ~4 ms para agrupar), manter TCP_NODELAY e
  usar o IP local antes do da VPS.

## Sempre conectado (pedido do usuário: "Nunca pode desconectar, deve ficar sempre conectados.")
- **Reconexão infinita:** PC do grupo que caiu é discado de novo a cada 1 s nos primeiros 10 s e depois a cada 3 s,
  sem limite, por todos os IPs conhecidos (os achados por UDP/VPS e os lembrados em `config.json → ips`, com o IP
  da última conexão na frente).
- **TCP keepalive** em toda conexão (`SIO_KEEPALIVE_VALS` 5 s / 1 s no Windows), além do batimento de 1 s.
- **Tolerância:** a conexão só é dada como morta após 10 s sem nada do outro lado. Com 3 s de silêncio o mouse
  volta para casa por segurança (`Rede.ao_mudo`), mas a conexão segue de pé e retoma sozinha.
- **Controlar:** se a conexão de controle cair, a janela mostra "Reconectando…" sobre a última imagem e volta sozinha
  (mesmo ritmo 1 s / 3 s); se o agente local reiniciar (atualização), o WebSocket também reconecta.
- **Vigia:** a tarefa agendada religa o agente se ele morrer (RestartCount 999, RestartInterval 1 min, sem limite de
  tempo, na bateria, IgnoreNew) — o instalador já cria assim e o agente acerta a tarefa de quem veio da 1.0.
  O próprio agente confere a cada 2 s se o laço de rede está vivo e religa se parou.
- **Sem suspender:** `SetThreadExecutionState(ES_CONTINUOUS|ES_SYSTEM_REQUIRED)` enquanto ligado e com grupo.
  Ao voltar da suspensão (pulo do relógio) ou ao trocar de IP, anuncia e consulta a VPS na hora.
- **Depois da atualização forçada:** o agente sobe com o código e os endereços salvos e reconecta sozinho.

## Testes
- No Linux (`testes/test_sempre_conectado.py`): mata o socket 3 vezes e confere que volta sozinho em < 3 s; reinício
  religa com o código salvo; vigia religa a rede parada; controle remoto cai e volta sem fechar a janela.
- No Linux: protocolo dos quadros, mensagens `mov_abs`, conversão de coordenadas e handshake da porta 47933.
- Nos PCs reais: o usuário testa e diz se ficou fluido.
