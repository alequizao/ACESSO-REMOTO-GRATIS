<?php
// Encontro do Alequizão Remoto: PCs do mesmo grupo se acham quando o broadcast da rede falha.
// Guarda só id do grupo (hash do código), id/nome do PC, IPs e porta; nada de mouse/teclado.
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');

function falha(int $codigo, string $msg): never {
    http_response_code($codigo);
    echo json_encode(['erro' => $msg], JSON_UNESCAPED_UNICODE);
    exit;
}

if ($_SERVER['REQUEST_METHOD'] !== 'POST') falha(405, 'use POST');
$d = json_decode(file_get_contents('php://input', false, null, 0, 4096), true);
if (!is_array($d)) falha(400, 'JSON inválido');

// Modo "ver" (1.5.0, acesso pelo celular): só lista os PCs do grupo vistos há < 60 s; não registra ninguém.
if (!empty($d['ver'])) {
    $g = $d['grupo'] ?? null;
    if (!is_string($g) || !preg_match('/^[0-9a-f]{32}$/', $g)) falha(400, 'grupo inválido');
    $arq = __DIR__ . '/../_dados/encontro.sqlite';
    if (!is_file($arq)) { echo json_encode(['pares' => []]); exit; }
    try {
        $db = new PDO('sqlite:' . $arq, null, null, [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
        $db->exec('PRAGMA busy_timeout = 3000');
        $q = $db->prepare('SELECT id, nome, visto FROM pcs WHERE grupo = ? AND visto >= ? ORDER BY nome LIMIT 20');
        $q->execute([$g, time() - 60]);
        $pares = [];
        foreach ($q->fetchAll(PDO::FETCH_ASSOC) as $p) { $p['visto'] = (int)$p['visto']; $pares[] = $p; }
        echo json_encode(['pares' => $pares], JSON_UNESCAPED_UNICODE);
    } catch (Throwable $e) { falha(500, 'erro no banco'); }
    exit;
}

$grupo = $d['grupo'] ?? null; $id = $d['id'] ?? null; $nome = $d['nome'] ?? null;
$ips = $d['ips'] ?? null; $porta = $d['porta'] ?? null;
if (!is_string($grupo) || !preg_match('/^[0-9a-f]{32}$/', $grupo)) falha(400, 'grupo inválido');
if (!is_string($id) || !preg_match('/^[0-9a-f]{12}$/', $id)) falha(400, 'id inválido');
if (!is_string($nome) || $nome === '' || mb_strlen($nome) > 40) falha(400, 'nome inválido');
if (!is_array($ips) || count($ips) > 6) falha(400, 'ips inválidos');
foreach ($ips as $ip) {
    if (!is_string($ip) || !filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4)) falha(400, 'ips inválidos');
}
if (!is_int($porta) || $porta < 1 || $porta > 65535) falha(400, 'porta inválida');

$publico = $_SERVER['HTTP_CF_CONNECTING_IP'] ?? $_SERVER['REMOTE_ADDR'] ?? '';
$agora = time();
$pasta = __DIR__ . '/../_dados';
if (!is_dir($pasta)) mkdir($pasta, 0770, true);

try {
    $db = new PDO('sqlite:' . $pasta . '/encontro.sqlite', null, null, [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
    $db->exec('PRAGMA busy_timeout = 3000');
    $db->exec('CREATE TABLE IF NOT EXISTS pcs (grupo TEXT, id TEXT, nome TEXT, ips TEXT, porta INTEGER,
               ip_publico TEXT, visto INTEGER, PRIMARY KEY (grupo, id))');
    $db->prepare('DELETE FROM pcs WHERE visto < ?')->execute([$agora - 86400]);
    $db->prepare('INSERT OR REPLACE INTO pcs VALUES (?, ?, ?, ?, ?, ?, ?)')
       ->execute([$grupo, $id, $nome, json_encode(array_values($ips)), $porta, $publico, $agora]);
    $q = $db->prepare('SELECT id, nome, ips, porta, ip_publico, visto FROM pcs
                       WHERE grupo = ? AND id <> ? AND visto >= ? ORDER BY visto DESC LIMIT 20');
    $q->execute([$grupo, $id, $agora - 60]);
    $pares = [];
    foreach ($q->fetchAll(PDO::FETCH_ASSOC) as $p) {
        $p['ips'] = json_decode($p['ips'], true);
        $p['porta'] = (int)$p['porta'];
        $p['visto'] = (int)$p['visto'];
        $pares[] = $p;
    }
    echo json_encode(['pares' => $pares], JSON_UNESCAPED_UNICODE);
} catch (Throwable $e) {
    falha(500, 'erro no banco');
}
