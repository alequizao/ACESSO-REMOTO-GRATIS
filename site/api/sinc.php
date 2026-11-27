<?php
// Sincronia do Alequizão Remoto (a cada ~3 s por PC): nomes do grupo e versão publicada.
// Renomear um PC em qualquer máquina vale para todas; versão nova dispara a atualização forçada na hora.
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
$grupo = $d['grupo'] ?? null; $id = $d['id'] ?? null;
if (!is_string($grupo) || !preg_match('/^[0-9a-f]{32}$/', $grupo)) falha(400, 'grupo inválido');
if (!is_string($id) || !preg_match('/^[0-9a-f]{12}$/', $id)) falha(400, 'id inválido');

$man = @json_decode(@file_get_contents(__DIR__ . '/../manifesto.json'), true);
$versao = is_array($man) ? (string)($man['versao'] ?? '') : '';
$pasta = __DIR__ . '/../_dados';
if (!is_dir($pasta)) mkdir($pasta, 0770, true);

try {
    $db = new PDO('sqlite:' . $pasta . '/encontro.sqlite', null, null, [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]);
    $db->exec('PRAGMA busy_timeout = 3000');
    $db->exec('CREATE TABLE IF NOT EXISTS nomes (grupo TEXT, id TEXT, nome TEXT, ts INTEGER, PRIMARY KEY (grupo, id))');
    foreach (array_slice((array)($d['renomear'] ?? []), 0, 10) as $r) {
        $alvo = $r['id'] ?? null; $nome = $r['nome'] ?? null;
        if (!is_string($alvo) || !preg_match('/^[0-9a-f]{12}$/', $alvo) || !is_string($nome)) continue;
        $nome = trim(preg_replace('/\s+/u', ' ', $nome));
        if (mb_strlen($nome) > 40) $nome = mb_substr($nome, 0, 40);
        if ($nome === '') {
            $db->prepare('DELETE FROM nomes WHERE grupo = ? AND id = ?')->execute([$grupo, $alvo]);
        } else {
            $db->prepare('INSERT OR REPLACE INTO nomes VALUES (?, ?, ?, ?)')->execute([$grupo, $alvo, $nome, time()]);
        }
    }
    $q = $db->prepare('SELECT id, nome FROM nomes WHERE grupo = ?');
    $q->execute([$grupo]);
    $nomes = new stdClass();
    foreach ($q->fetchAll(PDO::FETCH_ASSOC) as $p) $nomes->{$p['id']} = $p['nome'];
    echo json_encode(['nomes' => $nomes, 'versao' => $versao], JSON_UNESCAPED_UNICODE);
} catch (Throwable $e) {
    falha(500, 'erro no banco');
}
