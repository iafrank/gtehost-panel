import json
import requests
import random
from functools import wraps
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from . import mc_versions
from . import mc_modrinth
from . import mc_api
from .models import MinecraftServer, PlayerEntry, ServerBackup, ServerFile, ServerWorld


def admin_only(view_func):
    """Restringe acciones sensibles a usuarios administradores (is_staff)."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_staff:
            if request.path.startswith('/api/'):
                return JsonResponse({'error': 'Solo los administradores pueden realizar esta acción.'}, status=403)
            return redirect('servidores')
        return view_func(request, *args, **kwargs)
    return _wrapped


def _get_server(server_id=None):
    if server_id is not None:
        server = get_object_or_404(MinecraftServer, pk=server_id)
    else:
        server = MinecraftServer.objects.first()
        if server is None:
            server = MinecraftServer.objects.create(
                name='SERVER-MINIPC',
                node_id='#GTE-MINIPC-01',
                ip_address='127.0.0.1',
                port=25565,
                software='Paper',
                version='1.21.4',
                ram_allocated_gb=4,
                remote_api_url='http://127.0.0.1:5000',
            )
    server.ensure_initial_data()
    return server


def _parse_body(request):
    if request.content_type and 'application/json' in request.content_type:
        try:
            return json.loads(request.body.decode('utf-8') or '{}')
        except json.JSONDecodeError:
            return {}
    return request.POST


# ─── Hall (Login / Logout) ───────────────────────────────────────────
def hall(request):
    if request.user.is_authenticated:
        return redirect('servidores')
    if request.method == 'POST':
        user = authenticate(request, username=request.POST.get('username'), password=request.POST.get('password'))
        if user is not None:
            login(request, user)
            return redirect('servidores')
        return render(request, 'dashboard/hall.html', {'error': 'Usuario o contraseña incorrectos'})
    return render(request, 'dashboard/hall.html')


def cerrar_sesion(request):
    logout(request)
    return redirect('hall')


# ─── Servidores & Usuarios (Amigos) ──────────────────────────────────
@login_required(login_url='hall')
def lista_servidores(request):
    _get_server()
    servidores = MinecraftServer.objects.all().order_by('id')
    usuarios = User.objects.all().order_by('-is_staff', 'username') if request.user.is_staff else []
    return render(request, 'dashboard/servidores.html', {'servidores': servidores, 'usuarios': usuarios})


@login_required(login_url='hall')
@admin_only
@require_POST
def crear_servidor(request):
    data = _parse_body(request)
    name = (data.get('name') or '').strip() or f"SERVER-{MinecraftServer.objects.count() + 1:02d}"
    server = MinecraftServer.objects.create(
        name=name,
        node_id=f"#GTE-NODE-{MinecraftServer.objects.count() + 1:02d}",
        software=(data.get('software') or 'Paper').strip(),
        version=(data.get('version') or '1.21.4').strip(),
        ram_allocated_gb=max(1, min(32, int(data.get('ram_allocated_gb') or 4))),
        port=int(data.get('port') or (25565 + MinecraftServer.objects.count())),
        remote_api_url='http://127.0.0.1:5000',
    )
    server.ensure_initial_data()
    return redirect('panel_server', server_id=server.id)


@login_required(login_url='hall')
@admin_only
@require_POST
def eliminar_servidor(request, server_id):
    get_object_or_404(MinecraftServer, pk=server_id).delete()
    return redirect('servidores')


@login_required(login_url='hall')
@admin_only
@require_POST
def crear_usuario(request):
    username = (request.POST.get('username') or '').strip()
    password = (request.POST.get('password') or '').strip()
    is_admin = request.POST.get('role') == 'admin'
    if username and password and not User.objects.filter(username=username).exists():
        u = User.objects.create_user(username=username, password=password)
        u.is_staff = is_admin
        u.save()
    return redirect('servidores')


@login_required(login_url='hall')
@admin_only
@require_POST
def eliminar_usuario(request, user_id):
    u = get_object_or_404(User, pk=user_id)
    if u.id != request.user.id:
        u.delete()
    return redirect('servidores')


# ─── Panel principal ─────────────────────────────────────────────────
@login_required(login_url='hall')
def inicio_panel(request, server_id=None):
    server = _get_server(server_id)
    data = mc_api.get_status(server)
    return render(request, 'dashboard/index.html', {
        'server': server,
        'servidores': MinecraftServer.objects.all().order_by('id'),
        'is_admin': request.user.is_staff,
        'estado_servidor': data.get('estado', 'Sin conexión'),
        'ram_uso': data.get('ram', '—'),
        'cpu_uso': data.get('cpu', '—'),
        'jugadores_online': data.get('players_online', 0),
        'jugadores_maximos': data.get('players_max', server.max_players),
    })


# ─── API: Estado y energía (habilitado para Amigos y Admins) ─────────
@login_required(login_url='hall')
def actualizar_estado(request, server_id=None):
    return JsonResponse(mc_api.get_status(_get_server(server_id)))


@login_required(login_url='hall')
@require_POST
def iniciar_servidor(request, server_id=None):
    return JsonResponse(mc_api.start_server(_get_server(server_id)))


@login_required(login_url='hall')
@require_POST
def detener_servidor(request, server_id=None):
    return JsonResponse(mc_api.stop_server(_get_server(server_id)))


@login_required(login_url='hall')
@require_POST
def reiniciar_servidor(request, server_id=None):
    return JsonResponse(mc_api.restart_server(_get_server(server_id)))


# ─── API: Consola (solo Admin) ───────────────────────────────────────
@login_required(login_url='hall')
@admin_only
def api_logs(request, server_id):
    server = _get_server(server_id)
    if server.use_remote_agent:
        method = 'DELETE' if request.method == 'DELETE' else 'GET'
        return JsonResponse(mc_api.remote_request(server, method, f'/servers/{server.id}/logs'))

    if request.method == 'DELETE':
        server.logs.all().delete()
        mc_api.add_log(server, 'Consola limpiada por el administrador.', 'INFO')
        return JsonResponse({'ok': True})

    logs = [
        {'id': l.id, 'level': l.level, 'message': l.message, 'time': timezone.localtime(l.created_at).strftime('%H:%M:%S')}
        for l in server.logs.all().order_by('-id')[:120][::-1]
    ]
    return JsonResponse({'logs': logs})


@login_required(login_url='hall')
@admin_only
@require_POST
def api_command(request, server_id):
    server = _get_server(server_id)
    return JsonResponse(mc_api.send_command(server, _parse_body(request).get('command', '')))


# ─── API: Jugadores (GET para todos, POST solo Admin) ────────────────
@login_required(login_url='hall')
def api_players(request, server_id):
    server = _get_server(server_id)
    if request.method == 'POST' and not request.user.is_staff:
        return JsonResponse({'error': 'Solo los administradores pueden modificar listas de jugadores.'}, status=403)

    if server.use_remote_agent:
        if request.method == 'POST':
            return JsonResponse(mc_api.remote_request(server, 'POST', f'/servers/{server.id}/players', _parse_body(request)))
        return JsonResponse(mc_api.remote_request(server, 'GET', f'/servers/{server.id}/players'))

    if request.method == 'POST':
        body = _parse_body(request)
        action = body.get('action', 'add')
        username = (body.get('username') or '').strip()
        list_type = body.get('list_type', 'whitelist')
        reason = (body.get('reason') or '').strip()
        if not username:
            return JsonResponse({'error': 'Ingresá un nombre de jugador.'}, status=400)
        if action == 'add':
            PlayerEntry.objects.update_or_create(server=server, username=username, list_type=list_type, defaults={'reason': reason})
            if list_type == 'banned':
                server.players.filter(username=username, list_type='online').delete()
        elif action == 'remove':
            server.players.filter(username=username, list_type=list_type).delete()
        mc_api.sync_json_files(server)

    grouped = {key: [] for key, _ in PlayerEntry.LIST_CHOICES}
    for p in server.players.all():
        grouped[p.list_type].append({
            'id': p.id, 'username': p.username, 'reason': p.reason,
            'created_at': timezone.localtime(p.created_at).strftime('%d/%m/%Y %H:%M'),
        })
    return JsonResponse({'players': grouped, 'max_players': server.max_players})


# ─── API: Configuración (solo Admin) ─────────────────────────────────
@login_required(login_url='hall')
@admin_only
@require_POST
def api_config(request, server_id):
    server = _get_server(server_id)
    body = _parse_body(request)

    for f in ('name', 'ip_address', 'software', 'version', 'motd', 'gamemode', 'difficulty', 'remote_api_url', 'remote_api_token'):
        if f in body:
            setattr(server, f, str(body[f]).strip())
    for f in ('port', 'ram_allocated_gb', 'max_players', 'spawn_protection'):
        if f in body:
            try:
                setattr(server, f, int(body[f]))
            except (ValueError, TypeError):
                pass
    for f in ('whitelist_enabled', 'cracked_enabled', 'pvp_enabled', 'command_blocks', 'allow_flight',
              'spawn_animals', 'spawn_monsters', 'spawn_npcs', 'allow_nether', 'force_gamemode', 'auto_backup', 'use_remote_agent'):
        if f in body:
            val = body[f]
            setattr(server, f, val if isinstance(val, bool) else str(val).lower() in ('true', '1', 'on'))

    server.save()
    mc_api.sync_server_properties(server)
    return JsonResponse({'ok': True, 'address': server.address, 'name': server.name, 'use_remote_agent': server.use_remote_agent})


# ─── API: Archivos (solo Admin) ──────────────────────────────────────
@login_required(login_url='hall')
@admin_only
def api_files(request, server_id):
    server = _get_server(server_id)
    if server.use_remote_agent:
        if request.method == 'POST':
            return JsonResponse(mc_api.remote_request(server, 'POST', f'/servers/{server.id}/files', _parse_body(request)))
        params = {}
        if request.GET.get('path'):
            params['path'] = request.GET.get('path')
        if request.GET.get('dir') is not None:
            params['dir'] = request.GET.get('dir')
        return JsonResponse(mc_api.remote_request(server, 'GET', f'/servers/{server.id}/files', params=params or None))

    if request.method == 'POST':
        body = _parse_body(request)
        path = (body.get('path') or '').strip().strip('/')
        if not path:
            return JsonResponse({'error': 'Ruta inválida.'}, status=400)
        act = body.get('action', 'save')
        if act == 'delete':
            server.files.filter(path=path).delete()
            server.files.filter(path__startswith=path + '/').delete()
        elif act == 'copy':
            dest = (body.get('dest') or '').strip().strip('/')
            if not dest:
                return JsonResponse({'error': 'Ruta de destino inválida.'}, status=400)
            src = server.files.filter(path=path).first()
            if not src:
                return JsonResponse({'error': 'Archivo no encontrado.'}, status=404)
            ServerFile.objects.update_or_create(server=server, path=dest, defaults={'is_dir': src.is_dir, 'content': src.content})
        else:
            ServerFile.objects.update_or_create(server=server, path=path, defaults={'is_dir': bool(body.get('is_dir')), 'content': str(body.get('content', ''))})
        return JsonResponse({'ok': True})

    path = request.GET.get('path')
    if path:
        f = get_object_or_404(ServerFile, server=server, path=path)
        return JsonResponse({'path': f.path, 'is_dir': f.is_dir, 'content': f.content, 'updated_at': timezone.localtime(f.updated_at).strftime('%d/%m/%Y %H:%M')})

    req_dir = (request.GET.get('dir') or '').strip().strip('/')
    prefix = f'{req_dir}/' if req_dir else ''
    items = {}
    for f in server.files.all():
        if prefix and not f.path.startswith(prefix):
            continue
        rem = f.path[len(prefix):] if prefix else f.path
        if not rem:
            continue
        if '/' in rem:
            sub = rem.split('/', 1)[0]
            sub_path = f'{prefix}{sub}'
            items.setdefault(sub_path, {'name': sub, 'path': sub_path, 'is_dir': True, 'size_bytes': 0, 'updated_at': ''})
        else:
            items[f.path] = {'id': f.id, 'name': rem, 'path': f.path, 'is_dir': f.is_dir, 'size_bytes': 0 if f.is_dir else len(f.content.encode('utf-8')), 'updated_at': timezone.localtime(f.updated_at).strftime('%d/%m/%Y %H:%M')}
    files = sorted(items.values(), key=lambda x: (not x['is_dir'], x['name'].lower()))
    return JsonResponse({'dir': req_dir, 'files': files})


# ─── API: Mundos (solo Admin) ────────────────────────────────────────
@login_required(login_url='hall')
@admin_only
def api_worlds(request, server_id):
    server = _get_server(server_id)
    if server.use_remote_agent:
        if request.method == 'POST':
            return JsonResponse(mc_api.remote_request(server, 'POST', f'/servers/{server.id}/worlds', _parse_body(request)))
        return JsonResponse(mc_api.remote_request(server, 'GET', f'/servers/{server.id}/worlds'))

    if request.method == 'POST':
        body = _parse_body(request)
        act = body.get('action', 'create')
        if act == 'create':
            name = (body.get('name') or '').strip()
            if not name or server.worlds.filter(name=name).exists():
                return JsonResponse({'error': 'Nombre inválido o repetido.'}, status=400)
            ServerWorld.objects.create(server=server, name=name, dimension=body.get('dimension', 'overworld'), seed=(body.get('seed') or '').strip() or str(random.randint(10**11, 10**12 - 1)), size_mb=round(random.uniform(12.0, 45.0), 1), hardcore=bool(body.get('hardcore')))
        elif act == 'regenerate':
            w = get_object_or_404(ServerWorld, pk=body.get('id'), server=server)
            w.seed = str(random.randint(10**11, 10**12 - 1))
            w.save()
        elif act == 'delete':
            get_object_or_404(ServerWorld, pk=body.get('id'), server=server).delete()

    worlds = [{'id': w.id, 'name': w.name, 'dimension': w.dimension, 'dimension_label': w.get_dimension_display(), 'seed': w.seed, 'size_mb': w.size_mb, 'hardcore': w.hardcore} for w in server.worlds.all()]
    return JsonResponse({'worlds': worlds})


# ─── API: Respaldos (solo Admin) ─────────────────────────────────────
@login_required(login_url='hall')
@admin_only
def api_backups(request, server_id):
    server = _get_server(server_id)
    if server.use_remote_agent:
        if request.method == 'POST':
            return JsonResponse(mc_api.remote_request(server, 'POST', f'/servers/{server.id}/backups', _parse_body(request), timeout=60))
        return JsonResponse(mc_api.remote_request(server, 'GET', f'/servers/{server.id}/backups'))

    if request.method == 'POST':
        body = _parse_body(request)
        act = body.get('action', 'create')
        if act == 'create':
            stamp = timezone.localtime().strftime('%Y%m%d-%H%M%S')
            ServerBackup.objects.create(server=server, name=f"backup-{server.name.lower()}-{stamp}.tar.gz", size_mb=round(sum(w.size_mb for w in server.worlds.all()) * 0.65 or 42.0, 1))
        elif act == 'delete':
            get_object_or_404(ServerBackup, pk=body.get('id'), server=server).delete()

    backups = [{'id': b.id, 'name': b.name, 'size_mb': b.size_mb, 'backup_type': b.backup_type, 'backup_type_label': b.get_backup_type_display(), 'created_at': timezone.localtime(b.created_at).strftime('%d/%m/%Y %H:%M')} for b in server.backups.all()]
    return JsonResponse({'backups': backups, 'auto_backup': server.auto_backup})
@login_required(login_url='hall')
def api_versions(request):
    software = request.GET.get('software', 'Paper')
    return JsonResponse({
        'software': software,
        'versions': mc_versions.get_versions_for_software(software),
    })
# ─── API: Mods & Plugins (solo Admin) ────────────────────────────────
@login_required(login_url='hall')
@admin_only
def api_addons(request, server_id):
    server = _get_server(server_id)
    folder = mc_modrinth.get_addon_folder(server.software)

    if not folder:
        return JsonResponse({
            'supports_addons': False,
            'folder': None,
            'software': server.software,
            'version': server.version,
            'addons': [],
        })

    if request.method == 'POST':
        body = _parse_body(request)
        action = body.get('action', '')

        if action == 'install':
            project_id = (body.get('project_id') or '').strip()
            dl = mc_modrinth.get_latest_download(project_id, server.software, server.version)
            if 'error' in dl:
                return JsonResponse(dl, status=400)

            if server.use_remote_agent:
                res = mc_api.remote_request(
                    server, 'POST', f'/servers/{server.id}/addons/install_url',
                    {'folder': folder, 'url': dl['url'], 'filename': dl['filename']},
                    timeout=90,
                )
                return JsonResponse(res)

            # Modo Local: registra el .jar en la BD
            ServerFile.objects.update_or_create(
                server=server,
                path=f"{folder}/{dl['filename']}",
                defaults={
                    'is_dir': False,
                    'content': f"# Modrinth {project_id} v{dl['version_number']} ({dl['size_bytes']} bytes)\n",
                },
            )
            mc_api.add_log(server, f"Instalado desde Modrinth en {folder}/: {dl['filename']}", 'INFO')
            return JsonResponse({'ok': True, 'filename': dl['filename']})

        if action in ('toggle', 'delete'):
            filename = (body.get('filename') or '').strip()
            if server.use_remote_agent:
                return JsonResponse(mc_api.remote_request(
                    server, 'POST', f'/servers/{server.id}/addons/action',
                    {'folder': folder, 'filename': filename, 'action': action},
                ))

            full_path = f"{folder}/{filename}"
            f_obj = server.files.filter(path=full_path).first()
            if not f_obj:
                return JsonResponse({'error': 'Archivo no encontrado.'}, status=404)
            if action == 'delete':
                f_obj.delete()
                mc_api.add_log(server, f"Addon eliminado: {full_path}", 'WARN')
            else:
                new_name = filename[:-9] if filename.endswith('.jar.disabled') else f"{filename}.disabled"
                f_obj.path = f"{folder}/{new_name}"
                f_obj.save(update_fields=['path'])
                mc_api.add_log(server, f"Addon actualizado: {new_name}", 'INFO')
            return JsonResponse({'ok': True})

    # GET: listar instalados
    if server.use_remote_agent:
        res = mc_api.remote_request(server, 'GET', f'/servers/{server.id}/addons', params={'folder': folder})
        res.update({'supports_addons': True, 'software': server.software, 'version': server.version})
        return JsonResponse(res)

    prefix = f"{folder}/"
    addons = []
    for f in server.files.filter(is_dir=False, path__startswith=prefix):
        fname = f.path[len(prefix):]
        if '/' in fname or not (fname.endswith('.jar') or fname.endswith('.jar.disabled')):
            continue
        addons.append({
            'filename': fname,
            'enabled': fname.endswith('.jar'),
            'size_kb': round(max(128, len(f.content.encode('utf-8'))) / 1024, 1),
            'updated_at': timezone.localtime(f.updated_at).strftime('%d/%m/%Y %H:%M'),
        })
    return JsonResponse({
        'supports_addons': True,
        'folder': folder,
        'software': server.software,
        'version': server.version,
        'addons': addons,
    })


@login_required(login_url='hall')
@admin_only
def api_addons_search(request, server_id):
    server = _get_server(server_id)
    q = request.GET.get('q', '')
    return JsonResponse(mc_modrinth.search_modrinth(q, server.software, server.version))


@login_required(login_url='hall')
@admin_only
@require_POST
def api_addons_upload(request, server_id):
    server = _get_server(server_id)
    folder = mc_modrinth.get_addon_folder(server.software)
    if not folder:
        return JsonResponse({'error': 'Vanilla no soporta mods ni plugins.'}, status=400)

    uploaded = request.FILES.getlist('files')
    if not uploaded:
        return JsonResponse({'error': 'Seleccioná al menos un archivo .jar'}, status=400)

    if server.use_remote_agent:
        url = f"{server.remote_api_url.rstrip('/')}/servers/{server.id}/addons/upload"
        headers = {'Authorization': f"Bearer {server.remote_api_token}"} if server.remote_api_token else {}
        files_payload = [('files', (f.name, f.read(), 'application/java-archive')) for f in uploaded]
        try:
            resp = requests.post(url, data={'folder': folder}, files=files_payload, headers=headers, timeout=60)
            return JsonResponse(resp.json(), status=resp.status_code)
        except Exception as e:
            return JsonResponse({'error': f'Error subiendo al agente: {e}'}, status=500)

    saved = []
    for f in uploaded:
        if not f.name.endswith('.jar'):
            continue
        ServerFile.objects.update_or_create(
            server=server,
            path=f"{folder}/{f.name}",
            defaults={'is_dir': False, 'content': f"# Archivo .jar subido localmente ({f.size} bytes)\n"},
        )
        saved.append(f.name)
    if not saved:
        return JsonResponse({'error': 'Solo se permiten archivos .jar'}, status=400)
    mc_api.add_log(server, f"Subidos en {folder}/: {', '.join(saved)}", 'INFO')
    return JsonResponse({'ok': True, 'saved': saved})