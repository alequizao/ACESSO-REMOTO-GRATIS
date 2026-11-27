#!/usr/bin/env bash
# Teste do site/api/encontro.php com o servidor embutido do PHP (porta de teste 47999).
set -u
cd "$(dirname "$0")/.."
TMP=$(mktemp -d); cp -r site "$TMP/"; rm -f "$TMP/site/_dados/encontro.sqlite"
php -S 127.0.0.1:47999 -t "$TMP/site" >/dev/null 2>&1 & PID=$!
trap 'kill $PID 2>/dev/null; rm -rf "$TMP"' EXIT
for _ in $(seq 50); do curl -s -o /dev/null 127.0.0.1:47999/ && break; sleep 0.1; done
URL=http://127.0.0.1:47999/api/encontro.php
G1=$(printf 'a%.0s' {1..32}); G2=$(printf 'b%.0s' {1..32})
falhas=0
post() { curl -s -w '\n%{http_code}' -H 'Content-Type: application/json' -d "$1" "$URL"; }
confere() { # descrição, condição
  if eval "$2"; then echo "ok   $1"; else echo "FALHA $1"; falhas=$((falhas+1)); fi
}
r=$(post "{\"grupo\":\"$G1\",\"id\":\"aaaaaaaaaaaa\",\"nome\":\"NITRO\",\"ips\":[\"192.168.0.10\"],\"porta\":47931}")
confere "primeiro PC sem pares" '[[ "$r" == *"\"pares\":[]"* && "$r" == *200 ]]'
r=$(post "{\"grupo\":\"$G1\",\"id\":\"bbbbbbbbbbbb\",\"nome\":\"ALEX-VLT\",\"ips\":[\"192.168.0.11\"],\"porta\":47931}")
confere "segundo PC vê o primeiro" '[[ "$r" == *"\"id\":\"aaaaaaaaaaaa\""* && "$r" == *"192.168.0.10"* && "$r" == *"ip_publico"* && "$r" == *200 ]]'
r=$(post "{\"grupo\":\"$G1\",\"id\":\"aaaaaaaaaaaa\",\"nome\":\"NITRO\",\"ips\":[\"192.168.0.10\"],\"porta\":47931}")
confere "primeiro PC vê o segundo" '[[ "$r" == *"\"id\":\"bbbbbbbbbbbb\""* && "$r" != *"\"id\":\"aaaaaaaaaaaa\""* ]]'
r=$(post "{\"grupo\":\"$G2\",\"id\":\"cccccccccccc\",\"nome\":\"OUTRO\",\"ips\":[],\"porta\":47931}")
confere "grupo diferente não vê ninguém" '[[ "$r" == *"\"pares\":[]"* && "$r" == *200 ]]'
for ruim in '{"grupo":"xyz","id":"aaaaaaaaaaaa","nome":"A","ips":[],"porta":1}' \
            "{\"grupo\":\"$G1\",\"id\":\"curto\",\"nome\":\"A\",\"ips\":[],\"porta\":1}" \
            "{\"grupo\":\"$G1\",\"id\":\"aaaaaaaaaaaa\",\"nome\":\"A\",\"ips\":[\"999.1.1.1\"],\"porta\":1}" \
            "{\"grupo\":\"$G1\",\"id\":\"aaaaaaaaaaaa\",\"nome\":\"A\",\"ips\":[],\"porta\":70000}" \
            'isto não é json'; do
  r=$(post "$ruim"); confere "inválido dá 400: ${ruim:0:30}" '[[ "$r" == *400 ]]'
done
r=$(curl -s -o /dev/null -w '%{http_code}' "$URL"); confere "GET dá 405" '[[ "$r" == 405 ]]'
[ $falhas -eq 0 ] && echo "TUDO OK" || { echo "$falhas falha(s)"; exit 1; }
