import io
import json
import re
import shutil
import tarfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from flask import jsonify, request, send_file

DAY_NAMES = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']


def _detect_level_name(root: Path) -> str:
    props = root / 'server.properties'
    if props.exists():
        for line in props.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.strip().startswith('level-name='):
                val = line.split('=', 1)[1].strip()
                if val:
                    return val
    return 'world'


def _write_blocked_items_datapack(root: Path, items: list[str]) -> int:
    """Genera un Datapack real que deshabilita el crafteo de los ítems indicados."""
    level_name = _detect_level_name(root)
    dp_root = root / level_name / 'datapacks' / 'gtehost_progression'

    if dp_root.exists():
        shutil.rmtree(dp_root, ignore_errors=True)

    clean_items = []
    for raw in items:
        s = str(raw).strip().lower()
        if not s:
            continue
        if ':' not in s:
            s = f'minecraft:{s}'
        ns, item_id = s.split(':', 1)
        if re.fullmatch(r'[a-z0-9_.-]+', ns) and re.fullmatch(r'[a-z0-9_./-]+', item_id):
            clean_items.append((ns, item_id))

    if not clean_items:
        return 0

    dp_root.mkdir(parents=True, exist_ok=True)
    mcmeta = {
        'pack': {
            'pack_format': 48,
            'supported_formats': {'min_inclusive': 10, 'max_inclusive': 99},
            'description': 'GTEHOST Progresion - Recetas bloqueadas dinamicamente',
        }
    }
    (dp_root / 'pack.mcmeta').write_text(json.dumps(mcmeta, indent=2), encoding='utf-8')

    # Reemplaza la receta en formato 1.21+ (recipe/) y <=1.20.4 (recipes/) con una receta imposible (barrier)
    dummy_121 = {
        'type': 'minecraft:crafting_shapeless',
        'ingredients': [{'item': 'minecraft:barrier'}],
        'result': {'id': 'minecraft:barrier', 'count': 1},
    }
    dummy_120 = {
        'type': 'minecraft:crafting_shapeless',
        'ingredients': [{'item': 'minecraft:barrier'}],
        'result': {'item': 'minecraft:barrier', 'count': 1},
    }

    for ns, item_id in clean_items:
        for folder, payload in (('recipe', dummy_121), ('recipes', dummy_120)):
            dest = dp_root / 'data' / ns / folder / f'{item_id}.json'
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(json.dumps(payload, indent=2), encoding='utf-8')

    return len(clean_items)


def register_extras(app, get_managed, _safe_path, _backup_dir, servers_dict, global_lock):
    idle_config: dict[int, int] = {}
    empty_since: dict[int, float | None] = {}
    tasks_config: dict[int, list[dict]] = {}
    executed_marks: set[tuple[int, int, str]] = set()

    # ─── Datapack: Ítems bloqueados / desbloqueados ──────────────────
    @app.route('/servers/<int:server_id>/datapack/blocked-items', methods=['POST'])
    def dp_blocked_items_ep(server_id):
        srv = get_managed(server_id)
        body = request.get_json(silent=True) or {}
        items = body.get('items', [])
        count = _write_blocked_items_datapack(srv.root, items)
        srv.add_log(
            f'Datapack de progresión actualizado: {count} receta(s) bloqueada(s).'
            if count else 'Datapack de progresión removido (todas las recetas habilitadas).',
            'INFO',
        )
        if srv.is_alive():
            srv.send_command('reload')
        return jsonify({'ok': True, 'count': count})

    # ─── Descargar Modpack (.zip) para amigos ────────────────────────
    @app.route('/servers/<int:server_id>/addons/download_zip', methods=['GET'])
    def addons_download_zip_ep(server_id):
        srv = get_managed(server_id)
        folder = request.args.get('folder', 'mods')
        if folder not in ('mods', 'plugins'):
            return jsonify({'error': 'Carpeta inválida'}), 400
        adir = srv.root / folder
        adir.mkdir(parents=True, exist_ok=True)

        jars = sorted(f for f in adir.iterdir() if f.is_file() and f.name.endswith('.jar'))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
            for jar in jars:
                zf.write(jar, arcname=jar.name)
            readme = (
                f"GTEHOST Modpack - Server #{server_id}\n"
                f"Archivos incluidos: {len(jars)}\n"
                f"Copiá todos los archivos .jar en tu carpeta .minecraft/{folder}/\n"
            )
            zf.writestr('LEEME_INSTALACION.txt', readme)
        buf.seek(0)
        return send_file(buf, mimetype='application/zip', as_attachment=True, download_name=f'gtehost-{folder}-server{server_id}.zip')

    # ─── Aplicar etapa / paquete de mods o plugins ───────────────────
    @app.route('/servers/<int:server_id>/addons/apply_preset', methods=['POST'])
    def addons_apply_preset_ep(server_id):
        srv = get_managed(server_id)
        body = request.get_json(silent=True) or {}
        folder = body.get('folder', 'mods')
        mode = body.get('mode', 'unlock')  # 'unlock' suma etapa | 'exclusive' deja solo esa etapa
        target_bases = {
            (f[:-9] if f.endswith('.jar.disabled') else f)
            for f in (body.get('files') or [])
        }
        adir = srv.root / folder
        adir.mkdir(parents=True, exist_ok=True)

        changed = 0
        for f in list(adir.iterdir()):
            if not f.is_file():
                continue
            if not (f.name.endswith('.jar') or f.name.endswith('.jar.disabled')):
                continue
            base = f.name[:-9] if f.name.endswith('.jar.disabled') else f.name
            is_enabled = f.name.endswith('.jar')

            if base in target_bases and not is_enabled:
                f.rename(f.with_name(base))
                changed += 1
            elif mode == 'exclusive' and base not in target_bases and is_enabled:
                f.rename(f.with_name(base + '.disabled'))
                changed += 1

        srv.add_log(f'Etapa aplicada en {folder}/ ({mode}): {changed} cambio(s). Reiniciá el servidor para cargarlos.', 'INFO')
        return jsonify({'ok': True, 'changed': changed})

    # ─── Sincronizar tareas programadas y auto-apagado ───────────────
    @app.route('/servers/<int:server_id>/automation/sync', methods=['POST'])
    def automation_sync_ep(server_id):
        body = request.get_json(silent=True) or {}
        if 'auto_shutdown_minutes' in body:
            idle_config[server_id] = max(0, int(body['auto_shutdown_minutes'] or 0))
            empty_since[server_id] = None
        if 'tasks' in body:
            tasks_config[server_id] = list(body['tasks'] or [])
        srv = get_managed(server_id)
        srv.add_log(
            f"Automatización sincronizada (auto-apagado: {idle_config.get(server_id, 0)}m, tareas: {len(tasks_config.get(server_id, []))}).",
            'INFO',
        )
        return jsonify({'ok': True})

    # ─── Hilo de fondo: Auto-apagado + Scheduler ─────────────────────
    def _run_scheduled_task(srv, task: dict):
        act = task.get('action_type')
        payload = (task.get('payload') or '').strip()
        srv.add_log(f"[Tarea Programada] Ejecutando: {task.get('name')} ({act})", 'WARN')

        if act == 'command' and payload and srv.is_alive():
            srv.send_command(payload)
        elif act == 'announcement' and payload and srv.is_alive():
            title_json = json.dumps({'text': payload, 'color': 'light_purple', 'bold': True}, ensure_ascii=False)
            srv.send_command(f'title @a title {title_json}')
            srv.send_command(f'say [Evento] {payload}')
        elif act == 'border_expand' and srv.is_alive():
            try:
                add_blocks = int(payload or '500')
                srv.send_command(f'worldborder add {add_blocks} 60')
                srv.send_command(f'say [GTEHOST] ¡El borde del mundo se expandió +{add_blocks} bloques!')
            except ValueError:
                pass
        elif act == 'backup':
            bdir = _backup_dir(srv.server_id)
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
            out_path = bdir / f'auto-server_{srv.server_id}-{stamp}.tar.gz'
            with tarfile.open(out_path, 'w:gz') as tar:
                for item in srv.root.iterdir():
                    if item.name in {'server.jar', 'libraries', 'versions', 'cache', 'bundler'}:
                        continue
                    tar.add(item, arcname=item.name)
            srv.add_log(f'[Tarea Programada] Respaldo automático creado: {out_path.name}', 'INFO')
        elif act == 'restart' and srv.is_alive():
            srv.send_command('say [GTEHOST] Reinicio programado en 10 segundos...')
            time.sleep(10)
            srv.stop()
            srv.start(ram_gb=srv.ram_max_gb, max_players=srv.max_players)

    def _automation_loop():
        while True:
            time.sleep(20)
            now_dt = datetime.now()
            hhmm = now_dt.strftime('%H:%M')
            day_key = DAY_NAMES[now_dt.weekday()]
            stamp_key = now_dt.strftime('%Y-%m-%d %H:%M')

            with global_lock:
                snapshot = list(servers_dict.items())

            for sid, srv in snapshot:
                # 1. Auto-apagado por inactividad
                limit_min = idle_config.get(sid, 0)
                if limit_min > 0 and srv.is_alive() and srv.status == 'running':
                    with srv.lock:
                        online_n = len(srv.online_players)
                    if online_n == 0:
                        if empty_since.get(sid) is None:
                            empty_since[sid] = time.time()
                        elif (time.time() - empty_since[sid]) >= limit_min * 60:
                            srv.add_log(f'Sin jugadores por {limit_min} min. Auto-apagando servidor...', 'WARN')
                            empty_since[sid] = None
                            threading.Thread(target=srv.stop, daemon=True).start()
                    else:
                        empty_since[sid] = None
                else:
                    empty_since[sid] = None

                # 2. Tareas programadas
                for t in tasks_config.get(sid, []):
                    if not t.get('enabled'):
                        continue
                    if t.get('run_time') != hhmm:
                        continue
                    days_str = (t.get('days') or 'all').lower()
                    if days_str != 'all' and day_key not in days_str.split(','):
                        continue
                    mark = (sid, int(t.get('id', 0)), stamp_key)
                    if mark in executed_marks:
                        continue
                    executed_marks.add(mark)
                    if len(executed_marks) > 500:
                        executed_marks.clear()
                    threading.Thread(target=_run_scheduled_task, args=(srv, t), daemon=True).start()

    threading.Thread(target=_automation_loop, daemon=True).start()