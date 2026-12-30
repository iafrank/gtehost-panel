import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil
import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, request

load_dotenv()

app = Flask(__name__)

HEADERS = {'User-Agent': 'GTEHOST-Agent/2.0'}
AGENT_HOST = os.getenv('MC_AGENT_HOST', '127.0.0.1')
AGENT_PORT = int(os.getenv('MC_AGENT_PORT', '5000'))
AGENT_TOKEN = os.getenv('MC_AGENT_TOKEN', '').strip()
BASE_DIR = Path(os.getenv('MC_BASE_DIR', './mc_servers')).resolve()
BACKUPS_DIR = BASE_DIR / '_backups'

JAVA_8_BIN = os.getenv('JAVA_8_BIN', '').strip()
JAVA_17_BIN = os.getenv('JAVA_17_BIN', '').strip()
JAVA_21_BIN = os.getenv('JAVA_21_BIN', '').strip()
JAVA_DEFAULT_BIN = os.getenv('JAVA_BIN', 'java').strip() or 'java'

BASE_DIR.mkdir(parents=True, exist_ok=True)
BACKUPS_DIR.mkdir(parents=True, exist_ok=True)

JOIN_RE = re.compile(r'\]:\s+(?:(?:\x1b\[[0-9;]*m|\xa7.|\[[^\]]+\]\s*)*)([A-Za-z0-9_]{3,16})(?:\s+joined the game|\[/[^\]]+\]\s+logged in with entity id)')
LEFT_RE = re.compile(r'\]:\s+(?:(?:\x1b\[[0-9;]*m|\xa7.|\[[^\]]+\]\s*)*)([A-Za-z0-9_]{3,16})\s+(?:left the game|lost connection:)')
DONE_RE = re.compile(r'Done \([\d.,]+s\)! For help, type "help"')


def _check_auth():
    if not AGENT_TOKEN:
        return True
    return request.headers.get('Authorization', '') == f'Bearer {AGENT_TOKEN}'


@app.before_request
def require_token():
    if request.endpoint == 'health':
        return None
    if not _check_auth():
        return jsonify({'error': 'Token de agente inválido o ausente'}), 401
    return None


def _server_dir(server_id: int) -> Path:
    d = BASE_DIR / f'server_{server_id}'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _backup_dir(server_id: int) -> Path:
    d = BACKUPS_DIR / f'server_{server_id}'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_path(root: Path, rel_path: str) -> Path:
    clean = (rel_path or '').strip().lstrip('/\\')
    target = (root / clean).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError('Ruta fuera del directorio permitido')
    return target


def _dir_size_mb(path: Path) -> float:
    total = 0
    if not path.exists():
        return 0.0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return round(total / (1024 * 1024), 1)


def _format_uptime(start_ts: float | None) -> str:
    if not start_ts:
        return '—'
    secs = max(0, int(time.time() - start_ts))
    hours, rem = divmod(secs, 3600)
    mins, s = divmod(rem, 60)
    if hours:
        return f'{hours}h {mins}m'
    if mins:
        return f'{mins}m {s}s'
    return f'{s}s'


def _parse_mc_version(version: str) -> tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r'\d+', version or '1.21.4')]
    while len(nums) < 3:
        nums.append(0)
    return nums[0], nums[1], nums[2]


def _select_java_bin(version: str) -> tuple[str, str]:
    """Elige automáticamente Java 8, 17 o 21 según la versión de Minecraft."""
    ver = _parse_mc_version(version)
    if ver >= (1, 20, 5):
        needed, candidate = 'Java 21', JAVA_21_BIN
    elif ver >= (1, 17, 0):
        needed, candidate = 'Java 17', JAVA_17_BIN
    else:
        needed, candidate = 'Java 8', JAVA_8_BIN

    if candidate and (Path(candidate).exists() or shutil.which(candidate)):
        return candidate, needed
    return JAVA_DEFAULT_BIN, f'{needed} (usando default: {JAVA_DEFAULT_BIN})'


def _download_file(url: str, dest: Path):
    tmp = dest.with_suffix(dest.suffix + '.tmp')
    with requests.get(url, headers=HEADERS, stream=True, timeout=120) as resp:
        resp.raise_for_status()
        with open(tmp, 'wb') as f:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    f.write(chunk)
    tmp.replace(dest)


def _clean_previous_binaries(root: Path):
    """Limpia binarios del software anterior sin tocar mundos, mods, plugins ni configs."""
    for item in root.iterdir():
        if item.is_file() and (
            item.name == 'server.jar'
            or item.name.startswith('forge-')
            or item.name.startswith('neoforge-')
            or item.name in ('run.sh', 'run.bat', 'user_jvm_args.txt')
        ):
            try:
                item.unlink()
            except OSError:
                pass
    for mod_lib in (root / 'libraries' / 'net' / 'minecraftforge', root / 'libraries' / 'net' / 'neoforged'):
        if mod_lib.exists():
            shutil.rmtree(mod_lib, ignore_errors=True)


def _run_installer(java_bin: str, installer_jar: Path, root: Path, log_cb):
    log_cb(f'Ejecutando instalador {installer_jar.name} (esto puede tardar 1-2 minutos)...', 'INFO')
    proc = subprocess.Popen(
        [java_bin, '-jar', installer_jar.name, '--installServer'],
        cwd=str(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        clean = line.strip()
        if clean:
            log_cb(f'[Installer] {clean}', 'INFO')
    code = proc.wait()
    if installer_jar.exists():
        installer_jar.unlink(missing_ok=True)
    if code != 0:
        raise RuntimeError(f'El instalador finalizó con código de error {code}')
    log_cb('Instalación del modloader finalizada correctamente.', 'INFO')


def _install_software(software: str, version: str, root: Path, java_bin: str, log_cb):
    """Descarga e instala el software solicitado en la carpeta del servidor."""
    sw = (software or 'Paper').strip().lower()
    ver = (version or '1.21.4').strip()
    _clean_previous_binaries(root)

    if sw == 'paper':
        log_cb(f'Consultando builds de Paper {ver}...', 'INFO')
        r = requests.get(f'https://api.papermc.io/v2/projects/paper/versions/{ver}/builds', headers=HEADERS, timeout=15)
        if r.status_code != 200:
            raise RuntimeError(f'Paper no tiene build para la versión {ver}')
        builds = r.json().get('builds', [])
        if not builds:
            raise RuntimeError(f'Sin builds disponibles para Paper {ver}')
        latest = builds[-1]
        jar_name = latest['downloads']['application']['name']
        dl_url = f"https://api.papermc.io/v2/projects/paper/versions/{ver}/builds/{latest['build']}/downloads/{jar_name}"
        log_cb(f'Descargando {jar_name}...', 'INFO')
        _download_file(dl_url, root / 'server.jar')

    elif sw == 'purpur':
        dl_url = f'https://api.purpurmc.org/v2/purpur/{ver}/latest/download'
        log_cb(f'Descargando Purpur {ver}...', 'INFO')
        _download_file(dl_url, root / 'server.jar')

    elif sw == 'vanilla':
        log_cb(f'Buscando Vanilla {ver} en Mojang...', 'INFO')
        manifest = requests.get('https://launchermeta.mojang.com/mc/game/version_manifest_v2.json', headers=HEADERS, timeout=15).json()
        entry = next((v for v in manifest.get('versions', []) if v['id'] == ver), None)
        if not entry:
            raise RuntimeError(f'Versión Vanilla {ver} no encontrada en Mojang')
        ver_meta = requests.get(entry['url'], headers=HEADERS, timeout=15).json()
        _download_file(ver_meta['downloads']['server']['url'], root / 'server.jar')

    elif sw == 'fabric':
        log_cb(f'Resolviendo último Fabric Loader para {ver}...', 'INFO')
        loaders = requests.get('https://meta.fabricmc.net/v2/versions/loader', headers=HEADERS, timeout=15).json()
        installers = requests.get('https://meta.fabricmc.net/v2/versions/installer', headers=HEADERS, timeout=15).json()
        loader_ver = next((x['version'] for x in loaders if x.get('stable')), loaders[0]['version'])
        inst_ver = next((x['version'] for x in installers if x.get('stable')), installers[0]['version'])
        dl_url = f'https://meta.fabricmc.net/v2/versions/loader/{ver}/{loader_ver}/{inst_ver}/server/jar'
        log_cb(f'Descargando Fabric {ver} (loader {loader_ver})...', 'INFO')
        _download_file(dl_url, root / 'server.jar')

    elif sw == 'forge':
        log_cb(f'Consultando Forge para Minecraft {ver}...', 'INFO')
        promos = requests.get('https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json', headers=HEADERS, timeout=15).json().get('promos', {})
        forge_ver = promos.get(f'{ver}-recommended') or promos.get(f'{ver}-latest')
        if not forge_ver:
            raise RuntimeError(f'No se encontró Forge para Minecraft {ver}')
        full_ver = f'{ver}-{forge_ver}'
        dl_url = f'https://maven.minecraftforge.net/net/minecraftforge/forge/{full_ver}/forge-{full_ver}-installer.jar'
        installer = root / f'forge-{full_ver}-installer.jar'
        log_cb(f'Descargando instalador Forge {full_ver}...', 'INFO')
        _download_file(dl_url, installer)
        _run_installer(java_bin, installer, root, log_cb)

    elif sw == 'neoforge':
        log_cb(f'Consultando NeoForge para Minecraft {ver}...', 'INFO')
        all_vers = requests.get('https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge', headers=HEADERS, timeout=15).json().get('versions', [])
        parts = _parse_mc_version(ver)
        prefix = f'{parts[1]}.{parts[2]}.'
        matches = [v for v in all_vers if v.startswith(prefix)]
        stable = [v for v in matches if 'beta' not in v.lower()]
        chosen = (stable or matches)[-1] if matches else None
        if not chosen:
            raise RuntimeError(f'No se encontró NeoForge para Minecraft {ver}')
        dl_url = f'https://maven.neoforged.net/releases/net/neoforged/neoforge/{chosen}/neoforge-{chosen}-installer.jar'
        installer = root / f'neoforge-{chosen}-installer.jar'
        log_cb(f'Descargando instalador NeoForge {chosen}...', 'INFO')
        _download_file(dl_url, installer)
        _run_installer(java_bin, installer, root, log_cb)

    else:
        raise RuntimeError(f'Software no soportado: {software}')


def _find_launch_args(root: Path, java_bin: str, ram_gb: int) -> list[str] | None:
    """Detecta automáticamente cómo arrancar el servidor (JAR directo o @args de Forge/NeoForge)."""
    xms_mb = min(1024, ram_gb * 512)
    jvm_flags = [java_bin, f'-Xms{xms_mb}M', f'-Xmx{ram_gb}G', '-XX:+UseG1GC']
    args_filename = 'win_args.txt' if os.name == 'nt' else 'unix_args.txt'

    # 1. Forge / NeoForge 1.17+
    for base in (root / 'libraries' / 'net' / 'neoforged' / 'neoforge', root / 'libraries' / 'net' / 'minecraftforge' / 'forge'):
        if base.exists():
            matches = sorted(base.rglob(args_filename))
            if matches:
                rel = matches[-1].relative_to(root).as_posix()
                return jvm_flags + [f'@{rel}', 'nogui']

    # 2. Forge clásico (<= 1.16.5)
    for jar in sorted(root.glob('forge-*.jar')):
        if 'installer' not in jar.name.lower():
            return jvm_flags + ['-jar', jar.name, 'nogui']

    # 3. Paper / Purpur / Vanilla / Fabric
    if (root / 'server.jar').exists():
        return jvm_flags + ['-jar', 'server.jar', 'nogui']

    return None


class ManagedServer:
    def __init__(self, server_id: int):
        self.server_id = server_id
        self.root = _server_dir(server_id)
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.ps_proc: psutil.Process | None = None
        self.status = 'stopped'
        self._launching = False
        self.started_at: float | None = None
        self.ram_max_gb = 4
        self.max_players = 20
        self.online_players: set[str] = set()
        self.logs: deque = deque(maxlen=500)
        self._log_seq = 0
        self.add_log(f'Agente inicializado para server_{server_id} en {self.root}', 'INFO')

    def add_log(self, message: str, level: str = 'INFO'):
        self._log_seq += 1
        self.logs.append({
            'id': self._log_seq,
            'level': level,
            'message': message,
            'time': datetime.now().strftime('%H:%M:%S'),
        })

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def _reader_loop(self, proc: subprocess.Popen):
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip('\r\n')
                if not line:
                    continue
                level = 'INFO'
                if 'WARN' in line or 'WARNING' in line:
                    level = 'WARN'
                elif 'ERROR' in line or 'FATAL' in line or 'Exception' in line:
                    level = 'ERROR'

                with self.lock:
                    self.add_log(line, level)
                    if DONE_RE.search(line):
                        self.status = 'running'
                    m_join = JOIN_RE.search(line)
                    if m_join:
                        self.online_players.add(m_join.group(1))
                    m_left = LEFT_RE.search(line)
                    if m_left:
                        self.online_players.discard(m_left.group(1))
        finally:
            code = proc.wait()
            with self.lock:
                if self.proc is proc:
                    self.proc = None
                    self.ps_proc = None
                    self.started_at = None
                    self.online_players.clear()
                    self.status = 'stopped'
                    self.add_log(f'Proceso de Minecraft finalizado (código {code}).', 'WARN' if code != 0 else 'INFO')

    def _prepare_and_launch(self, software: str, version: str, ram_gb: int, max_players: int, server_properties: str | None):
        try:
            java_bin, java_label = _select_java_bin(version)
            self.add_log(f'Preparando {software} {version} | Runtime: {java_label}', 'INFO')

            meta_path = self.root / '.gte_meta.json'
            expected_meta = {'software': software, 'version': version}
            current_meta = {}
            if meta_path.exists():
                try:
                    current_meta = json.loads(meta_path.read_text(encoding='utf-8'))
                except Exception:
                    pass

            launch_cmd = _find_launch_args(self.root, java_bin, ram_gb)
            if current_meta != expected_meta or launch_cmd is None:
                _install_software(software, version, self.root, java_bin, self.add_log)
                meta_path.write_text(json.dumps(expected_meta), encoding='utf-8')
                launch_cmd = _find_launch_args(self.root, java_bin, ram_gb)

            if not launch_cmd:
                raise RuntimeError('No se encontró un ejecutable válido después de la instalación.')

            (self.root / 'eula.txt').write_text('eula=true\n', encoding='utf-8')
            props_path = self.root / 'server.properties'
            if server_properties and not props_path.exists():
                props_path.write_text(server_properties, encoding='utf-8')

            # Asegurar carpetas mods/ o plugins/
            sw_lower = software.lower()
            if sw_lower in ('fabric', 'forge', 'neoforge'):
                (self.root / 'mods').mkdir(exist_ok=True)
            elif sw_lower in ('paper', 'purpur'):
                (self.root / 'plugins').mkdir(exist_ok=True)

            self.add_log(f'Iniciando servidor: {" ".join(launch_cmd)}', 'INFO')
            proc = subprocess.Popen(
                launch_cmd,
                cwd=str(self.root),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding='utf-8',
                errors='replace',
                bufsize=1,
            )
            with self.lock:
                self.proc = proc
                self.ps_proc = psutil.Process(proc.pid)
                self.ps_proc.cpu_percent(interval=None)
                self.started_at = time.time()
                self.status = 'starting'
                self._launching = False

            threading.Thread(target=self._reader_loop, args=(proc,), daemon=True).start()
        except FileNotFoundError:
            with self.lock:
                self._launching = False
                self.status = 'stopped'
                self.add_log('No se encontró Java en el sistema. Instalá OpenJDK (8/17/21 según versión).', 'ERROR')
        except Exception as e:
            with self.lock:
                self._launching = False
                self.status = 'stopped'
                self.add_log(f'Error al iniciar {software} {version}: {e}', 'ERROR')

    def start(self, software='Paper', version='1.21.4', ram_gb=4, max_players=20, server_properties=None):
        with self.lock:
            if self.is_alive() or self._launching:
                return self.get_status_unlocked()
            self._launching = True
            self.ram_max_gb = max(1, int(ram_gb))
            self.max_players = max(1, int(max_players))
            self.status = 'starting'
            self.add_log(f'Solicitud de inicio recibida ({software} {version}, {self.ram_max_gb}GB)...', 'INFO')

        threading.Thread(
            target=self._prepare_and_launch,
            args=(software, version, self.ram_max_gb, self.max_players, server_properties),
            daemon=True,
        ).start()
        return self.get_status()

    def stop(self):
        with self.lock:
            if not self.is_alive():
                self.status = 'stopped'
                self._launching = False
                return self.get_status_unlocked()
            proc = self.proc
            self.status = 'stopping'
            self.add_log('Enviando comando "stop" para guardado seguro...', 'WARN')

        try:
            assert proc is not None and proc.stdin is not None
            proc.stdin.write('stop\n')
            proc.stdin.flush()
            proc.wait(timeout=25)
        except subprocess.TimeoutExpired:
            self.add_log('Tiempo agotado; forzando detención del proceso...', 'ERROR')
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        except Exception as e:
            self.add_log(f'Error al detener: {e}', 'ERROR')

        return self.get_status()

    def send_command(self, cmd: str):
        clean = (cmd or '').strip().lstrip('/')
        if not clean:
            return {'error': 'Comando vacío'}
        with self.lock:
            self.add_log(f'> {clean}', 'CMD')
            if not self.is_alive() or self.proc is None or self.proc.stdin is None:
                self.add_log('El servidor está apagado; no se pudo enviar el comando.', 'ERROR')
                return {'ok': False, 'error': 'El servidor está apagado.'}
            try:
                self.proc.stdin.write(clean + '\n')
                self.proc.stdin.flush()
                return {'ok': True}
            except Exception as e:
                self.add_log(f'Error escribiendo en consola: {e}', 'ERROR')
                return {'ok': False, 'error': str(e)}

    def get_status_unlocked(self):
        ram_used_mb = 0
        cpu_percent = 0.0
        max_ram_mb = self.ram_max_gb * 1024

        if self.is_alive() and self.ps_proc is not None:
            try:
                ram_used_mb = int(self.ps_proc.memory_info().rss / (1024 * 1024))
                cpu_raw = self.ps_proc.cpu_percent(interval=None)
                cores = psutil.cpu_count() or 1
                cpu_percent = round(min(100.0, cpu_raw / cores), 1)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        elif not self._launching:
            self.status = 'stopped'

        labels = {
            'running': 'Encendido',
            'starting': 'Iniciando',
            'stopping': 'Deteniendo',
            'stopped': 'Apagado',
        }
        players = sorted(self.online_players)
        return {
            'server_id': self.server_id,
            'status': self.status,
            'estado': labels.get(self.status, 'Desconocido'),
            'ram': f'{ram_used_mb} MB / {self.ram_max_gb} GB',
            'ram_used_mb': ram_used_mb,
            'ram_max_mb': max_ram_mb,
            'ram_percent': round(min(100.0, (ram_used_mb / max_ram_mb) * 100), 1) if max_ram_mb else 0,
            'cpu': f'{cpu_percent}%',
            'cpu_percent': cpu_percent,
            'tps': 20.0 if self.status == 'running' else 0.0,
            'uptime': _format_uptime(self.started_at) if self.is_alive() else '—',
            'players_online': len(players),
            'players_max': self.max_players,
            'player_list': players,
            'mode': 'remote',
        }

    def get_status(self):
        with self.lock:
            return self.get_status_unlocked()


_SERVERS: dict[int, ManagedServer] = {}
_GLOBAL_LOCK = threading.Lock()


def get_managed(server_id: int) -> ManagedServer:
    with _GLOBAL_LOCK:
        if server_id not in _SERVERS:
            _SERVERS[server_id] = ManagedServer(server_id)
        return _SERVERS[server_id]


# ─── Endpoints HTTP ──────────────────────────────────────────────────
@app.route('/health', methods=['GET'])
def health():
    return jsonify({'ok': True, 'base_dir': str(BASE_DIR)})


@app.route('/servers/<int:server_id>/status', methods=['GET'])
def status_ep(server_id):
    return jsonify(get_managed(server_id).get_status())


@app.route('/servers/<int:server_id>/start', methods=['POST'])
def start_ep(server_id):
    body = request.get_json(silent=True) or {}
    srv = get_managed(server_id)
    return jsonify(srv.start(
        software=body.get('software', 'Paper'),
        version=body.get('version', '1.21.4'),
        ram_gb=body.get('ram_gb', 4),
        max_players=body.get('max_players', 20),
        server_properties=body.get('server_properties'),
    ))


@app.route('/servers/<int:server_id>/stop', methods=['POST'])
def stop_ep(server_id):
    return jsonify(get_managed(server_id).stop())


@app.route('/servers/<int:server_id>/restart', methods=['POST'])
def restart_ep(server_id):
    body = request.get_json(silent=True) or {}
    srv = get_managed(server_id)
    srv.stop()
    return jsonify(srv.start(
        software=body.get('software', 'Paper'),
        version=body.get('version', '1.21.4'),
        ram_gb=body.get('ram_gb', srv.ram_max_gb),
        max_players=body.get('max_players', srv.max_players),
        server_properties=body.get('server_properties'),
    ))


@app.route('/servers/<int:server_id>/logs', methods=['GET', 'DELETE'])
def logs_ep(server_id):
    srv = get_managed(server_id)
    if request.method == 'DELETE':
        with srv.lock:
            srv.logs.clear()
            srv.add_log('Consola limpiada por el administrador.', 'INFO')
        return jsonify({'ok': True})
    with srv.lock:
        return jsonify({'logs': list(srv.logs)[-180:]})


@app.route('/servers/<int:server_id>/command', methods=['POST'])
def command_ep(server_id):
    body = request.get_json(silent=True) or {}
    return jsonify(get_managed(server_id).send_command(body.get('command', '')))


@app.route('/servers/<int:server_id>/config', methods=['POST'])
def config_ep(server_id):
    body = request.get_json(silent=True) or {}
    srv = get_managed(server_id)
    props = body.get('server_properties')
    if props is not None:
        (srv.root / 'server.properties').write_text(props, encoding='utf-8')
        srv.add_log('Archivo server.properties actualizado en disco.', 'INFO')
    if 'ram_gb' in body:
        srv.ram_max_gb = max(1, int(body['ram_gb']))
    if 'max_players' in body:
        srv.max_players = max(1, int(body['max_players']))
    return jsonify({'ok': True})


def _read_json_list(path: Path) -> list:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except Exception:
        return []


@app.route('/servers/<int:server_id>/players', methods=['GET', 'POST'])
def players_ep(server_id):
    srv = get_managed(server_id)

    if request.method == 'POST':
        body = request.get_json(silent=True) or {}
        action = body.get('action', 'add')
        username = (body.get('username') or '').strip()
        list_type = body.get('list_type', 'whitelist')
        reason = (body.get('reason') or '').strip()
        if not username:
            return jsonify({'error': 'Nombre vacío'}), 400

        if srv.is_alive():
            cmd_map = {
                ('add', 'op'): f'op {username}',
                ('remove', 'op'): f'deop {username}',
                ('add', 'whitelist'): f'whitelist add {username}',
                ('remove', 'whitelist'): f'whitelist remove {username}',
                ('add', 'banned'): f'ban {username} {reason}'.strip(),
                ('remove', 'banned'): f'pardon {username}',
                ('add', 'banned_ip'): f'ban-ip {username} {reason}'.strip(),
                ('remove', 'banned_ip'): f'pardon-ip {username}',
                ('remove', 'online'): f'kick {username} Expulsado desde el panel',
            }
            mc_cmd = cmd_map.get((action, list_type))
            if mc_cmd:
                srv.send_command(mc_cmd)
                time.sleep(0.35)
        else:
            file_map = {
                'op': ('ops.json', 'name', lambda u, r: {'uuid': '00000000-0000-0000-0000-000000000000', 'name': u, 'level': 4, 'bypassesPlayerLimit': False}),
                'whitelist': ('whitelist.json', 'name', lambda u, r: {'uuid': '00000000-0000-0000-0000-000000000000', 'name': u}),
                'banned': ('banned-players.json', 'name', lambda u, r: {'name': u, 'reason': r or 'Baneado desde el panel'}),
                'banned_ip': ('banned-ips.json', 'ip', lambda u, r: {'ip': u, 'reason': r or 'IP baneada desde el panel'}),
            }
            if list_type in file_map:
                fname, key, builder = file_map[list_type]
                fpath = srv.root / fname
                items = [x for x in _read_json_list(fpath) if str(x.get(key, '')).lower() != username.lower()]
                if action == 'add':
                    items.append(builder(username, reason))
                fpath.write_text(json.dumps(items, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    with srv.lock:
        online = [{'username': u, 'reason': '', 'created_at': 'En línea'} for u in sorted(srv.online_players)]

    grouped = {
        'online': online,
        'whitelist': [{'username': x.get('name', ''), 'reason': '', 'created_at': 'whitelist.json'} for x in _read_json_list(srv.root / 'whitelist.json')],
        'op': [{'username': x.get('name', ''), 'reason': f"Nivel {x.get('level', 4)}", 'created_at': 'ops.json'} for x in _read_json_list(srv.root / 'ops.json')],
        'banned': [{'username': x.get('name', ''), 'reason': x.get('reason', ''), 'created_at': 'banned-players.json'} for x in _read_json_list(srv.root / 'banned-players.json')],
        'banned_ip': [{'username': x.get('ip', ''), 'reason': x.get('reason', ''), 'created_at': 'banned-ips.json'} for x in _read_json_list(srv.root / 'banned-ips.json')],
    }
    return jsonify({'players': grouped, 'max_players': srv.max_players})


@app.route('/servers/<int:server_id>/files', methods=['GET', 'POST'])
def files_ep(server_id):
    srv = get_managed(server_id)

    if request.method == 'POST':
        body = request.get_json(silent=True) or {}
        action = body.get('action', 'save')
        rel = (body.get('path') or '').strip().strip('/')
        if not rel:
            return jsonify({'error': 'Ruta inválida.'}), 400
        try:
            target = _safe_path(srv.root, rel)
        except ValueError as e:
            return jsonify({'error': str(e)}), 400

        if action == 'save':
            target.parent.mkdir(parents=True, exist_ok=True)
            if body.get('is_dir'):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.write_text(str(body.get('content', '')), encoding='utf-8')
            srv.add_log(f'Archivo guardado: {rel}', 'INFO')
            return jsonify({'ok': True})

        if action == 'copy':
            dest_rel = (body.get('dest') or '').strip().strip('/')
            if not dest_rel:
                return jsonify({'error': 'Indicá la ruta de destino.'}), 400
            try:
                dest_target = _safe_path(srv.root, dest_rel)
            except ValueError as e:
                return jsonify({'error': str(e)}), 400
            if not target.exists():
                return jsonify({'error': 'El origen no existe.'}), 404
            if dest_target.exists():
                return jsonify({'error': 'Ya existe un archivo o carpeta con ese nombre.'}), 400
            dest_target.parent.mkdir(parents=True, exist_ok=True)
            if target.is_dir():
                if dest_target == target or target in dest_target.parents:
                    return jsonify({'error': 'No podés copiar una carpeta dentro de sí misma.'}), 400
                shutil.copytree(target, dest_target)
            else:
                shutil.copy2(target, dest_target)
            srv.add_log(f'Copiado: {rel} -> {dest_rel}', 'INFO')
            return jsonify({'ok': True, 'path': dest_rel})

        if action == 'delete':
            if target == srv.root:
                return jsonify({'error': 'No se puede borrar la carpeta raíz'}), 400
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            elif target.exists():
                target.unlink()
            srv.add_log(f'Eliminado: {rel}', 'WARN')
            return jsonify({'ok': True})

        return jsonify({'error': 'Acción no soportada.'}), 400

    req_path = request.args.get('path')
    if req_path:
        try:
            target = _safe_path(srv.root, req_path)
        except ValueError as e:
            return jsonify({'error': str(e)}), 400
        if not target.exists() or target.is_dir():
            return jsonify({'error': 'Archivo no encontrado'}), 404
        binary_exts = {'.jar', '.zip', '.gz', '.tar', '.rar', '.7z', '.png', '.jpg', '.jpeg', '.webp', '.ogg', '.mp3', '.mca', '.dat', '.dat_old', '.nbt', '.bin', '.lock'}
        if target.suffix.lower() in binary_exts:
            return jsonify({'error': f'Archivo binario ({target.suffix}): podés copiarlo o eliminarlo, pero no editarlo como texto.'}), 400
        if target.stat().st_size > 2 * 1024 * 1024:
            return jsonify({'error': 'El archivo supera los 2 MB y no se puede editar en el navegador.'}), 400
        return jsonify({
            'path': req_path,
            'is_dir': False,
            'content': target.read_text(encoding='utf-8', errors='replace'),
            'updated_at': datetime.fromtimestamp(target.stat().st_mtime).strftime('%d/%m/%Y %H:%M'),
        })

    req_dir = (request.args.get('dir') or '').strip().strip('/')
    try:
        base = _safe_path(srv.root, req_dir) if req_dir else srv.root
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if not base.exists() or not base.is_dir():
        return jsonify({'error': 'Carpeta no encontrada'}), 404

    ignored_root_dirs = {'libraries', 'versions', 'cache', 'bundler'}
    results = []
    for item in base.iterdir():
        if item.name.startswith('.'):
            continue
        if not req_dir and item.is_dir() and item.name in ignored_root_dirs:
            continue
        try:
            st = item.stat()
        except OSError:
            continue
        is_dir = item.is_dir()
        results.append({
            'name': item.name,
            'path': item.relative_to(srv.root).as_posix(),
            'is_dir': is_dir,
            'size_bytes': 0 if is_dir else st.st_size,
            'updated_at': datetime.fromtimestamp(st.st_mtime).strftime('%d/%m/%Y %H:%M'),
        })
    results.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
    return jsonify({'dir': req_dir, 'files': results})


@app.route('/servers/<int:server_id>/worlds', methods=['GET', 'POST'])
def worlds_ep(server_id):
    srv = get_managed(server_id)

    if request.method == 'POST':
        body = request.get_json(silent=True) or {}
        action = body.get('action')
        name = (body.get('name') or '').strip()
        if action in ('delete', 'regenerate') and name:
            if srv.is_alive():
                return jsonify({'error': 'Detené el servidor antes de modificar un mundo.'}), 400
            target = _safe_path(srv.root, name)
            if target.exists() and target.is_dir():
                shutil.rmtree(target)
                msg = f'Mundo "{name}" limpiado; se regenerará al iniciar.' if action == 'regenerate' else f'Mundo "{name}" eliminado.'
                srv.add_log(msg, 'WARN')

    worlds = []
    for item in sorted(srv.root.iterdir()):
        if item.is_dir() and ((item / 'level.dat').exists() or item.name.startswith('world')):
            dim, label = 'overworld', 'Overworld'
            if 'nether' in item.name.lower():
                dim, label = 'nether', 'Nether'
            elif 'end' in item.name.lower():
                dim, label = 'end', 'The End'
            worlds.append({
                'id': item.name,
                'name': item.name,
                'dimension': dim,
                'dimension_label': label,
                'seed': 'En level.dat',
                'size_mb': _dir_size_mb(item),
                'hardcore': False,
            })
    return jsonify({'worlds': worlds})


@app.route('/servers/<int:server_id>/backups', methods=['GET', 'POST'])
def backups_ep(server_id):
    srv = get_managed(server_id)
    bdir = _backup_dir(server_id)

    if request.method == 'POST':
        body = request.get_json(silent=True) or {}
        action = body.get('action', 'create')

        if action == 'create':
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
            fname = f'backup-server_{server_id}-{stamp}.tar.gz'
            out_path = bdir / fname
            with tarfile.open(out_path, 'w:gz') as tar:
                for item in srv.root.iterdir():
                    if item.name in {'server.jar', 'libraries', 'versions', 'cache', 'bundler'}:
                        continue
                    tar.add(item, arcname=item.name)
            srv.add_log(f'Respaldo real creado: {fname}', 'INFO')

        elif action == 'restore':
            fname = body.get('name') or body.get('id')
            if srv.is_alive():
                return jsonify({'error': 'Detené el servidor antes de restaurar un respaldo.'}), 400
            archive = _safe_path(bdir, str(fname))
            if not archive.exists():
                return jsonify({'error': 'Respaldo no encontrado'}), 404
            with tarfile.open(archive, 'r:gz') as tar:
                for member in tar.getmembers():
                    _safe_path(srv.root, member.name)
                tar.extractall(path=srv.root)
            srv.add_log(f'Respaldo {archive.name} restaurado en disco.', 'WARN')

        elif action == 'delete':
            fname = body.get('name') or body.get('id')
            archive = _safe_path(bdir, str(fname))
            if archive.exists():
                archive.unlink()
                srv.add_log(f'Respaldo eliminado: {archive.name}', 'WARN')

    backups = []
    for f in sorted(bdir.glob('*.tar.gz'), key=lambda p: p.stat().st_mtime, reverse=True):
        st = f.stat()
        backups.append({
            'id': f.name,
            'name': f.name,
            'size_mb': round(st.st_size / (1024 * 1024), 2),
            'backup_type': 'manual',
            'backup_type_label': 'Archivo real (.tar.gz)',
            'created_at': datetime.fromtimestamp(st.st_mtime).strftime('%d/%m/%Y %H:%M'),
        })
    return jsonify({'backups': backups})

def _addon_dir(srv: ManagedServer, folder: str) -> Path:
    if folder not in ('mods', 'plugins'):
        raise ValueError('Carpeta de addons inválida (solo mods o plugins)')
    d = srv.root / folder
    d.mkdir(parents=True, exist_ok=True)
    return d


@app.route('/servers/<int:server_id>/addons', methods=['GET'])
def addons_list_ep(server_id):
    srv = get_managed(server_id)
    folder = request.args.get('folder', 'mods')
    try:
        adir = _addon_dir(srv, folder)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    items = []
    for f in sorted(adir.iterdir(), key=lambda p: p.name.lower()):
        if not f.is_file():
            continue
        if f.name.endswith('.jar') or f.name.endswith('.jar.disabled'):
            st = f.stat()
            items.append({
                'filename': f.name,
                'enabled': f.name.endswith('.jar'),
                'size_kb': round(st.st_size / 1024, 1),
                'updated_at': datetime.fromtimestamp(st.st_mtime).strftime('%d/%m/%Y %H:%M'),
            })
    return jsonify({'addons': items, 'folder': folder})


@app.route('/servers/<int:server_id>/addons/upload', methods=['POST'])
def addons_upload_ep(server_id):
    srv = get_managed(server_id)
    folder = request.form.get('folder', 'mods')
    try:
        adir = _addon_dir(srv, folder)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    uploaded = request.files.getlist('files')
    if not uploaded:
        return jsonify({'error': 'No se recibió ningún archivo.'}), 400

    saved = []
    for file in uploaded:
        clean_name = Path(file.filename or '').name
        if not clean_name.endswith('.jar'):
            continue
        file.save(str(adir / clean_name))
        saved.append(clean_name)
        srv.add_log(f'Addon subido en {folder}/: {clean_name}', 'INFO')

    if not saved:
        return jsonify({'error': 'Solo se permiten archivos .jar'}), 400
    return jsonify({'ok': True, 'saved': saved})


@app.route('/servers/<int:server_id>/addons/install_url', methods=['POST'])
def addons_install_url_ep(server_id):
    srv = get_managed(server_id)
    body = request.get_json(silent=True) or {}
    folder = body.get('folder', 'mods')
    url = (body.get('url') or '').strip()
    filename = Path(body.get('filename') or '').name

    if not url.startswith('https://cdn.modrinth.com/'):
        return jsonify({'error': 'Origen de descarga no permitido'}), 400
    if not filename.endswith('.jar'):
        return jsonify({'error': 'El archivo debe ser .jar'}), 400

    try:
        adir = _addon_dir(srv, folder)
        _download_file(url, adir / filename)
        srv.add_log(f'Instalado desde Modrinth en {folder}/: {filename}', 'INFO')
        return jsonify({'ok': True, 'filename': filename})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/servers/<int:server_id>/addons/action', methods=['POST'])
def addons_action_ep(server_id):
    srv = get_managed(server_id)
    body = request.get_json(silent=True) or {}
    folder = body.get('folder', 'mods')
    filename = Path(body.get('filename') or '').name
    action = body.get('action', '')

    try:
        adir = _addon_dir(srv, folder)
        target = _safe_path(adir, filename)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    if not target.exists():
        return jsonify({'error': 'Archivo no encontrado'}), 404

    if action == 'delete':
        target.unlink()
        srv.add_log(f'Addon eliminado de {folder}/: {filename}', 'WARN')
        return jsonify({'ok': True})

    if action == 'toggle':
        if target.name.endswith('.jar.disabled'):
            new_target = target.with_name(target.name[:-9])
        elif target.name.endswith('.jar'):
            new_target = target.with_name(target.name + '.disabled')
        else:
            return jsonify({'error': 'Formato no soportado'}), 400
        target.rename(new_target)
        srv.add_log(f'Addon renombrado: {filename} -> {new_target.name}', 'INFO')
        return jsonify({'ok': True, 'filename': new_target.name})

    return jsonify({'error': 'Acción inválida'}), 400
try:
    from agent_extras import register_extras
except ImportError:
    from agent.agent_extras import register_extras

register_extras(app, get_managed, _safe_path, _backup_dir, _SERVERS, _GLOBAL_LOCK)
if __name__ == '__main__':
    print(f'[GTEHOST Agent] Escuchando en http://{AGENT_HOST}:{AGENT_PORT} | Carpeta: {BASE_DIR}')
    app.run(host=AGENT_HOST, port=AGENT_PORT, threaded=True)