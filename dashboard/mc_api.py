import json
import random
import requests
from django.utils import timezone
from .models import MinecraftServer, ServerLog, PlayerEntry, ServerFile


def remote_request(server: MinecraftServer, method: str, endpoint: str, payload=None, params=None, timeout=15):
    """Envía una petición HTTP autenticada al agente Flask."""
    url = f"{server.remote_api_url.rstrip('/')}{endpoint}"
    headers = {}
    if server.remote_api_token:
        headers['Authorization'] = f"Bearer {server.remote_api_token}"
    try:
        resp = requests.request(method, url, json=payload, params=params, headers=headers, timeout=timeout)
        data = resp.json()
        if resp.status_code >= 400 and 'error' not in data:
            data['error'] = f"Error HTTP {resp.status_code}"
        return data
    except Exception as e:
        return {'error': f"No se pudo conectar con el agente ({url}): {e}"}


def add_log(server: MinecraftServer, message: str, level: str = 'INFO'):
    return ServerLog.objects.create(server=server, level=level, message=message)


def sync_json_files(server: MinecraftServer):
    mapping = {
        'ops.json': ('op', lambda p: {'name': p.username, 'level': 4, 'bypassesPlayerLimit': False}),
        'whitelist.json': ('whitelist', lambda p: {'name': p.username}),
        'banned-players.json': ('banned', lambda p: {'name': p.username, 'reason': p.reason or 'Baneado por un operador'}),
        'banned-ips.json': ('banned_ip', lambda p: {'ip': p.username, 'reason': p.reason or 'IP baneada'}),
    }
    for path, (list_type, serializer) in mapping.items():
        entries = [serializer(p) for p in server.players.filter(list_type=list_type)]
        ServerFile.objects.update_or_create(
            server=server,
            path=path,
            defaults={'is_dir': False, 'content': json.dumps(entries, indent=2, ensure_ascii=False) + '\n'},
        )


def sync_server_properties(server: MinecraftServer):
    props_text = server.generate_server_properties_text()
    ServerFile.objects.update_or_create(
        server=server,
        path='server.properties',
        defaults={'is_dir': False, 'content': props_text},
    )
    if server.use_remote_agent:
        return remote_request(server, 'POST', f'/servers/{server.id}/config', {
            'server_properties': props_text,
            'ram_gb': server.ram_allocated_gb,
            'max_players': server.max_players,
        })
    return {'ok': True}


def _format_uptime(started_at):
    if not started_at:
        return '—'
    delta = timezone.now() - started_at
    total_seconds = max(0, int(delta.total_seconds()))
    hours, rem = divmod(total_seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes}m"
    if minutes > 0:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def get_status(server: MinecraftServer):
    server.ensure_initial_data()

    if server.use_remote_agent:
        data = remote_request(server, 'GET', f'/servers/{server.id}/status', timeout=5)
        if 'error' not in data:
            st = data.get('status', 'stopped')
            if st in ('running', 'starting', 'stopping', 'stopped'):
                server.status = st
                server.ram_used_mb = int(data.get('ram_used_mb', 0))
                server.cpu_percent = float(data.get('cpu_percent', 0.0))
                server.save(update_fields=['status', 'ram_used_mb', 'cpu_percent'])
        return data

    # Modo Local (simulador)
    max_ram_mb = server.ram_allocated_gb * 1024
    online_list = list(server.players.filter(list_type='online').values_list('username', flat=True))

    if server.status == 'running':
        base_ram = int(max_ram_mb * 0.38) + len(online_list) * 95
        server.ram_used_mb = max(256, min(max_ram_mb - 128, base_ram + random.randint(-60, 90)))
        server.cpu_percent = round(max(1.2, min(98.5, 7.5 + len(online_list) * 4.2 + random.uniform(-2.0, 5.5))), 1)
        server.tps = round(random.uniform(19.7, 20.0), 1)
        server.save(update_fields=['ram_used_mb', 'cpu_percent', 'tps'])
    else:
        if server.ram_used_mb != 0 or server.cpu_percent != 0.0:
            server.ram_used_mb = 0
            server.cpu_percent = 0.0
            server.tps = 0.0
            server.save(update_fields=['ram_used_mb', 'cpu_percent', 'tps'])

    labels = {'running': 'Encendido', 'stopped': 'Apagado', 'starting': 'Iniciando', 'stopping': 'Deteniendo', 'crashed': 'Crasheado'}
    return {
        'server_id': server.id,
        'status': server.status,
        'estado': labels.get(server.status, 'Desconocido'),
        'ram': f"{server.ram_used_mb} MB / {server.ram_allocated_gb} GB",
        'ram_used_mb': server.ram_used_mb,
        'ram_max_mb': max_ram_mb,
        'ram_percent': round((server.ram_used_mb / max_ram_mb) * 100, 1) if max_ram_mb else 0,
        'cpu': f"{server.cpu_percent}%",
        'cpu_percent': server.cpu_percent,
        'tps': server.tps if server.status == 'running' else 0.0,
        'uptime': _format_uptime(server.started_at) if server.status == 'running' else '—',
        'players_online': len(online_list),
        'players_max': server.max_players,
        'player_list': online_list,
        'mode': 'local',
    }


def start_server(server: MinecraftServer):
    if server.use_remote_agent:
        return remote_request(server, 'POST', f'/servers/{server.id}/start', {
            'software': server.software,
            'version': server.version,
            'ram_gb': server.ram_allocated_gb,
            'max_players': server.max_players,
            'server_properties': server.generate_server_properties_text(),
        }, timeout=90)

    if server.status == 'running':
        add_log(server, 'El servidor ya se encuentra en línea.', 'WARN')
        return get_status(server)

    server.status = 'running'
    server.started_at = timezone.now()
    server.ram_used_mb = int(server.ram_allocated_gb * 1024 * 0.40)
    server.cpu_percent = round(random.uniform(14.0, 26.0), 1)
    server.tps = 20.0
    server.save(update_fields=['status', 'started_at', 'ram_used_mb', 'cpu_percent', 'tps'])

    for line in (
        f"Iniciando servidor {server.software} {server.version} con {server.ram_allocated_gb}GB de RAM...",
        f"Cargando propiedades desde server.properties (puerto {server.port}, max-players={server.max_players})",
        f"¡Listo! Servidor escuchando en {server.address}.",
    ):
        add_log(server, line, 'INFO')
    return get_status(server)


def stop_server(server: MinecraftServer):
    if server.use_remote_agent:
        return remote_request(server, 'POST', f'/servers/{server.id}/stop', timeout=35)

    if server.status == 'stopped':
        add_log(server, 'El servidor ya estaba apagado.', 'WARN')
        return get_status(server)

    server.players.filter(list_type='online').delete()
    server.status = 'stopped'
    server.started_at = None
    server.ram_used_mb = 0
    server.cpu_percent = 0.0
    server.tps = 0.0
    server.save(update_fields=['status', 'started_at', 'ram_used_mb', 'cpu_percent', 'tps'])
    add_log(server, 'Servidor detenido correctamente.', 'INFO')
    return get_status(server)


def restart_server(server: MinecraftServer):
    if server.use_remote_agent:
        return remote_request(server, 'POST', f'/servers/{server.id}/restart', {
            'software': server.software,
            'version': server.version,
            'ram_gb': server.ram_allocated_gb,
            'max_players': server.max_players,
            'server_properties': server.generate_server_properties_text(),
        }, timeout=90)
    add_log(server, 'Reiniciando servidor...', 'WARN')
    stop_server(server)
    return start_server(server)


def send_command(server: MinecraftServer, raw_command: str):
    cmd = raw_command.strip().lstrip('/')
    if not cmd:
        return {'error': 'Comando vacío'}

    if server.use_remote_agent:
        return remote_request(server, 'POST', f'/servers/{server.id}/command', {'command': cmd})

    add_log(server, f"> {cmd}", 'CMD')
    if server.status != 'running':
        add_log(server, 'No se pueden ejecutar comandos mientras el servidor está apagado.', 'ERROR')
        return {'ok': False, 'message': 'El servidor está apagado.'}

    parts = cmd.split()
    action, args = parts[0].lower(), parts[1:]

    if action == 'help':
        add_log(server, 'Comandos (Modo Local): help, list, tps, seed, say <msg>, op/deop <user>, whitelist <add|remove> <user>, ban/pardon <user>, simjoin/simleave <user>, stop', 'INFO')
    elif action == 'list':
        online = list(server.players.filter(list_type='online').values_list('username', flat=True))
        add_log(server, f"Hay {len(online)}/{server.max_players} jugadores conectados: {', '.join(online) or 'ninguno'}", 'INFO')
    elif action == 'tps':
        add_log(server, f"TPS actuales: {server.tps}, 20.0, 20.0", 'INFO')
    elif action == 'seed':
        w = server.worlds.filter(dimension='overworld').first()
        add_log(server, f"Seed del Overworld: [{w.seed if w else 'Desconocida'}]", 'INFO')
    elif action == 'say' and args:
        add_log(server, f"[Server] {' '.join(args)}", 'INFO')
    elif action == 'op' and args:
        PlayerEntry.objects.get_or_create(server=server, username=args[0], list_type='op')
        sync_json_files(server)
        add_log(server, f"{args[0]} ahora es operador.", 'INFO')
    elif action == 'deop' and args:
        server.players.filter(username=args[0], list_type='op').delete()
        sync_json_files(server)
        add_log(server, f"Permisos de operador retirados a {args[0]}.", 'INFO')
    elif action == 'simjoin' and args:
        PlayerEntry.objects.get_or_create(server=server, username=args[0], list_type='online')
        add_log(server, f"{args[0]} se unió a la partida.", 'INFO')
    elif action == 'simleave' and args:
        server.players.filter(username=args[0], list_type='online').delete()
        add_log(server, f"{args[0]} abandonó la partida.", 'INFO')
    elif action == 'stop':
        stop_server(server)
    else:
        add_log(server, f"Comando '{cmd}' ejecutado.", 'INFO')
    return {'ok': True}