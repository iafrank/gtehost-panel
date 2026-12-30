import io
import json
import zipfile
import requests
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import mc_api, mc_modrinth
from .models import ModPreset, ScheduledTask, ServerFile
from .views import _get_server, _parse_body, admin_only

ALLOWED_GAMERULES = {
    'keepInventory', 'mobGriefing', 'doDaylightCycle', 'doWeatherCycle',
    'doFireTick', 'naturalRegeneration', 'announceAdvancements',
    'playersSleepingPercentage', 'showDeathMessages',
}

PROGRESSION_ITEM_CATALOG = [
    {'id': 'minecraft:enchanting_table', 'label': 'Mesa de Encantamientos', 'tier': 'Magia'},
    {'id': 'minecraft:brewing_stand', 'label': 'Soporte de Pociones', 'tier': 'Magia'},
    {'id': 'minecraft:anvil', 'label': 'Yunque', 'tier': 'Progresión'},
    {'id': 'minecraft:smithing_table', 'label': 'Mesa de Herrería (Netherite)', 'tier': 'Endgame'},
    {'id': 'minecraft:diamond_sword', 'label': 'Espada de Diamante', 'tier': 'Combate'},
    {'id': 'minecraft:diamond_pickaxe', 'label': 'Pico de Diamante', 'tier': 'Herramientas'},
    {'id': 'minecraft:diamond_chestplate', 'label': 'Pechera de Diamante', 'tier': 'Armadura'},
    {'id': 'minecraft:ender_chest', 'label': 'Cofre de Ender', 'tier': 'Endgame'},
    {'id': 'minecraft:tnt', 'label': 'TNT', 'tier': 'PvP / Grief'},
    {'id': 'minecraft:end_crystal', 'label': 'Cristal del End', 'tier': 'PvP / Endgame'},
    {'id': 'minecraft:beacon', 'label': 'Faro (Beacon)', 'tier': 'Endgame'},
    {'id': 'minecraft:firework_rocket', 'label': 'Cohetes (vuelo con Elytra)', 'tier': 'Movilidad'},
]


def _sync_automation_to_agent(server):
    if not server.use_remote_agent:
        return
    tasks_data = [
        {
            'id': t.id,
            'name': t.name,
            'action_type': t.action_type,
            'payload': t.payload,
            'run_time': t.run_time,
            'days': t.days,
            'enabled': t.enabled,
        }
        for t in server.tasks.all()
    ]
    mc_api.remote_request(server, 'POST', f'/servers/{server.id}/automation/sync', {
        'auto_shutdown_minutes': server.auto_shutdown_minutes,
        'tasks': tasks_data,
    })


# ─── Eventos en vivo, Gamerules, Borde y Kits (solo Admin) ───────────
@login_required(login_url='hall')
@admin_only
@require_POST
def api_gm_action(request, server_id):
    server = _get_server(server_id)
    body = _parse_body(request)
    kind = body.get('kind', '')

    if kind == 'announcement':
        title = (body.get('title') or '').strip()
        subtitle = (body.get('subtitle') or '').strip()
        sound = (body.get('sound') or 'minecraft:ui.toast.challenge_complete').strip()
        if not title:
            return JsonResponse({'error': 'Escribí un título para el anuncio.'}, status=400)
        t_json = json.dumps({'text': title, 'color': 'light_purple', 'bold': True}, ensure_ascii=False)
        mc_api.send_command(server, f'title @a title {t_json}')
        if subtitle:
            s_json = json.dumps({'text': subtitle, 'color': 'gray'}, ensure_ascii=False)
            mc_api.send_command(server, f'title @a subtitle {s_json}')
        if sound and sound != 'none':
            mc_api.send_command(server, f'playsound {sound} master @a')
        mc_api.send_command(server, f'say [EVENTO] {title}' + (f' - {subtitle}' if subtitle else ''))
        return JsonResponse({'ok': True, 'message': 'Anuncio enviado a todos los jugadores.'})

    if kind == 'gamerule':
        rule = (body.get('rule') or '').strip()
        value = str(body.get('value', '')).strip().lower()
        if rule not in ALLOWED_GAMERULES:
            return JsonResponse({'error': 'Gamerule no permitida.'}, status=400)
        mc_api.send_command(server, f'gamerule {rule} {value}')
        return JsonResponse({'ok': True, 'message': f'Gamerule {rule} = {value}'})

    if kind == 'world_control':
        sub = body.get('sub', '')
        val = (body.get('value') or '').strip()
        if sub == 'time' and val in ('day', 'noon', 'night', 'midnight'):
            mc_api.send_command(server, f'time set {val}')
            return JsonResponse({'ok': True, 'message': f'Hora cambiada a {val}.'})
        if sub == 'weather' and val in ('clear', 'rain', 'thunder'):
            mc_api.send_command(server, f'weather {val}')
            return JsonResponse({'ok': True, 'message': f'Clima cambiado a {val}.'})
        return JsonResponse({'error': 'Control inválido.'}, status=400)

    if kind == 'worldborder':
        try:
            size = max(50, min(60000000, int(body.get('size') or 1000)))
            seconds = max(0, min(3600, int(body.get('seconds') or 0)))
        except (ValueError, TypeError):
            return JsonResponse({'error': 'Valores numéricos inválidos.'}, status=400)
        server.world_border_size = size
        server.save(update_fields=['world_border_size'])
        cmd = f'worldborder set {size} {seconds}' if seconds > 0 else f'worldborder set {size}'
        mc_api.send_command(server, cmd)
        mc_api.send_command(server, f'say [GTEHOST] Borde del mundo ajustado a {size} bloques.')
        return JsonResponse({'ok': True, 'size': size, 'message': f'Borde ajustado a {size} bloques.'})

    if kind == 'give_kit':
        target = (body.get('target') or '@a').strip()
        item = (body.get('item') or '').strip()
        try:
            amount = max(1, min(64, int(body.get('amount') or 1)))
        except (ValueError, TypeError):
            amount = 1
        if not item:
            return JsonResponse({'error': 'Indicá un ítem válido (ej: minecraft:golden_apple).'}, status=400)
        mc_api.send_command(server, f'give {target} {item} {amount}')
        return JsonResponse({'ok': True, 'message': f'Entregado {amount}x {item} a {target}.'})

    return JsonResponse({'error': 'Acción no reconocida.'}, status=400)


# ─── Progresión: Ítems bloqueados (Datapack automático) ──────────────
@login_required(login_url='hall')
@admin_only
def api_blocked_items(request, server_id):
    server = _get_server(server_id)

    if request.method == 'POST':
        body = _parse_body(request)
        items = [str(x).strip().lower() for x in (body.get('items') or []) if str(x).strip()]
        items = sorted(set(items))
        server.blocked_items = json.dumps(items)
        server.save(update_fields=['blocked_items'])

        if server.use_remote_agent:
            res = mc_api.remote_request(server, 'POST', f'/servers/{server.id}/datapack/blocked-items', {'items': items})
            if 'error' in res:
                return JsonResponse(res, status=500)
        else:
            ServerFile.objects.update_or_create(
                server=server,
                path='world/datapacks/gtehost_progression/blocked_items.json',
                defaults={'is_dir': False, 'content': json.dumps(items, indent=2) + '\n'},
            )
            mc_api.add_log(server, f'Progresión actualizada: {len(items)} receta(s) bloqueada(s) vía Datapack.', 'INFO')

        return JsonResponse({'ok': True, 'items': items})

    try:
        current = json.loads(server.blocked_items or '[]')
    except json.JSONDecodeError:
        current = []
    return JsonResponse({
        'items': current,
        'catalog': PROGRESSION_ITEM_CATALOG,
        'world_border_size': server.world_border_size,
    })


# ─── Tareas programadas + Auto-apagado por inactividad ───────────────
@login_required(login_url='hall')
@admin_only
def api_tasks(request, server_id):
    server = _get_server(server_id)

    if request.method == 'POST':
        body = _parse_body(request)
        act = body.get('action', 'create')

        if act == 'set_idle':
            try:
                mins = max(0, min(1440, int(body.get('auto_shutdown_minutes') or 0)))
            except (ValueError, TypeError):
                mins = 0
            server.auto_shutdown_minutes = mins
            server.save(update_fields=['auto_shutdown_minutes'])
            _sync_automation_to_agent(server)
            mc_api.add_log(
                server,
                f'Auto-apagado por inactividad fijado en {mins} min.' if mins else 'Auto-apagado por inactividad desactivado.',
                'INFO',
            )
        elif act == 'create':
            name = (body.get('name') or '').strip() or 'Tarea programada'
            ScheduledTask.objects.create(
                server=server,
                name=name,
                action_type=body.get('action_type', 'restart'),
                payload=(body.get('payload') or '').strip(),
                run_time=(body.get('run_time') or '05:00').strip()[:5],
                days=(body.get('days') or 'all').strip(),
                enabled=True,
            )
            _sync_automation_to_agent(server)
        elif act == 'toggle':
            t = get_object_or_404(ScheduledTask, pk=body.get('id'), server=server)
            t.enabled = not t.enabled
            t.save(update_fields=['enabled'])
            _sync_automation_to_agent(server)
        elif act == 'delete':
            get_object_or_404(ScheduledTask, pk=body.get('id'), server=server).delete()
            _sync_automation_to_agent(server)

    tasks = [
        {
            'id': t.id,
            'name': t.name,
            'action_type': t.action_type,
            'action_label': t.get_action_type_display(),
            'payload': t.payload,
            'run_time': t.run_time,
            'days': t.days,
            'enabled': t.enabled,
        }
        for t in server.tasks.all()
    ]
    return JsonResponse({
        'tasks': tasks,
        'auto_shutdown_minutes': server.auto_shutdown_minutes,
    })


# ─── Etapas / Paquetes de Mods o Plugins ─────────────────────────────
@login_required(login_url='hall')
@admin_only
def api_presets(request, server_id):
    server = _get_server(server_id)
    folder = mc_modrinth.get_addon_folder(server.software) or 'mods'

    if request.method == 'POST':
        body = _parse_body(request)
        act = body.get('action', 'create')

        if act == 'create':
            name = (body.get('name') or '').strip()
            files = body.get('files') or []
            if not name:
                return JsonResponse({'error': 'Poné un nombre para la etapa.'}, status=400)
            if not files:
                return JsonResponse({'error': 'Seleccioná al menos un mod/plugin.'}, status=400)
            ModPreset.objects.create(server=server, name=name, folder=folder, files_json=json.dumps(files))

        elif act == 'apply':
            preset = get_object_or_404(ModPreset, pk=body.get('id'), server=server)
            mode = body.get('mode', 'unlock')
            files = json.loads(preset.files_json or '[]')
            if server.use_remote_agent:
                res = mc_api.remote_request(server, 'POST', f'/servers/{server.id}/addons/apply_preset', {
                    'folder': preset.folder, 'files': files, 'mode': mode,
                })
                if 'error' in res:
                    return JsonResponse(res, status=500)
            else:
                target_bases = {(f[:-9] if f.endswith('.jar.disabled') else f) for f in files}
                prefix = f'{preset.folder}/'
                for f_obj in server.files.filter(is_dir=False, path__startswith=prefix):
                    fname = f_obj.path[len(prefix):]
                    if '/' in fname or not (fname.endswith('.jar') or fname.endswith('.jar.disabled')):
                        continue
                    base = fname[:-9] if fname.endswith('.jar.disabled') else fname
                    is_enabled = fname.endswith('.jar')
                    if base in target_bases and not is_enabled:
                        f_obj.path = f'{prefix}{base}'
                        f_obj.save(update_fields=['path'])
                    elif mode == 'exclusive' and base not in target_bases and is_enabled:
                        f_obj.path = f'{prefix}{base}.disabled'
                        f_obj.save(update_fields=['path'])
                mc_api.add_log(server, f'Etapa "{preset.name}" aplicada ({mode}).', 'INFO')

        elif act == 'delete':
            get_object_or_404(ModPreset, pk=body.get('id'), server=server).delete()

    presets = [
        {
            'id': p.id,
            'name': p.name,
            'folder': p.folder,
            'files': json.loads(p.files_json or '[]'),
        }
        for p in server.presets.all()
    ]
    return JsonResponse({'presets': presets})


# ─── Descargar Modpack .zip (Habilitado para AMIGOS y ADMINS) ────────
@login_required(login_url='hall')
def download_modpack_zip(request, server_id):
    server = _get_server(server_id)
    folder = mc_modrinth.get_addon_folder(server.software) or 'mods'

    if server.use_remote_agent:
        url = f"{server.remote_api_url.rstrip('/')}/servers/{server.id}/addons/download_zip"
        headers = {'Authorization': f"Bearer {server.remote_api_token}"} if server.remote_api_token else {}
        try:
            r = requests.get(url, params={'folder': folder}, headers=headers, timeout=60)
            r.raise_for_status()
            resp = HttpResponse(r.content, content_type='application/zip')
            resp['Content-Disposition'] = f'attachment; filename="{server.name.lower()}-{folder}.zip"'
            return resp
        except Exception as e:
            return HttpResponse(f'Error descargando modpack del agente: {e}', status=502)

    # Modo Local: arma un ZIP real con los archivos registrados en la BD
    prefix = f'{folder}/'
    buf = io.BytesIO()
    count = 0
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for f_obj in server.files.filter(is_dir=False, path__startswith=prefix):
            fname = f_obj.path[len(prefix):]
            if '/' not in fname and fname.endswith('.jar'):
                zf.writestr(fname, f_obj.content)
                count += 1
        zf.writestr(
            'LEEME_INSTALACION.txt',
            f'Modpack de {server.name} ({server.software} {server.version})\n'
            f'Archivos activos: {count}\n'
            f'Pegá los archivos .jar dentro de tu carpeta .minecraft/{folder}/\n',
        )
    resp = HttpResponse(buf.getvalue(), content_type='application/zip')
    resp['Content-Disposition'] = f'attachment; filename="{server.name.lower()}-{folder}.zip"'
    return resp