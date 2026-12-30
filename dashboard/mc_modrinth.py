import json
import requests

HEADERS = {'User-Agent': 'GTEHOST-Panel/2.0 (minecraft-host-panel)'}

LOADER_MAP = {
    'paper': 'paper',
    'purpur': 'purpur',
    'fabric': 'fabric',
    'forge': 'forge',
    'neoforge': 'neoforge',
}


def get_loader(software: str) -> str | None:
    return LOADER_MAP.get((software or '').strip().lower())


def get_addon_folder(software: str) -> str | None:
    sw = (software or '').strip().lower()
    if sw in ('fabric', 'forge', 'neoforge'):
        return 'mods'
    if sw in ('paper', 'purpur'):
        return 'plugins'
    return None


def search_modrinth(query: str, software: str, version: str, limit: int = 12) -> dict:
    loader = get_loader(software)
    if not loader:
        return {'error': f'{software} (Vanilla) no soporta mods ni plugins. Cambiá a Paper, Purpur, Fabric, Forge o NeoForge.'}

    facets = [[f'categories:{loader}']]
    if version:
        facets.append([f'versions:{version}'])

    params = {
        'query': (query or '').strip(),
        'limit': limit,
        'facets': json.dumps(facets),
    }
    try:
        r = requests.get('https://api.modrinth.com/v2/search', params=params, headers=HEADERS, timeout=10)
        r.raise_for_status()
        hits = r.json().get('hits', [])
        results = [
            {
                'project_id': h.get('project_id'),
                'slug': h.get('slug'),
                'title': h.get('title'),
                'description': h.get('description', ''),
                'author': h.get('author', ''),
                'downloads': h.get('downloads', 0),
                'icon_url': h.get('icon_url') or '',
                'project_type': h.get('project_type', 'mod'),
            }
            for h in hits
        ]
        return {'results': results, 'loader': loader, 'version': version}
    except Exception as e:
        return {'error': f'Error consultando Modrinth: {e}'}


def get_latest_download(project_id: str, software: str, version: str) -> dict:
    loader = get_loader(software)
    if not loader:
        return {'error': 'Este software no soporta mods/plugins.'}

    params = {'loaders': json.dumps([loader])}
    if version:
        params['game_versions'] = json.dumps([version])

    try:
        r = requests.get(
            f'https://api.modrinth.com/v2/project/{project_id}/version',
            params=params,
            headers=HEADERS,
            timeout=10,
        )
        r.raise_for_status()
        versions = r.json()
        if not versions:
            return {'error': f'No hay versión compatible con {software} {version}.'}

        latest = versions[0]
        files = latest.get('files', [])
        chosen = next((f for f in files if f.get('primary')), files[0] if files else None)
        if not chosen:
            return {'error': 'No se encontró archivo descargable para este proyecto.'}

        return {
            'filename': chosen['filename'],
            'url': chosen['url'],
            'size_bytes': chosen.get('size', 0),
            'version_number': latest.get('version_number', ''),
        }
    except Exception as e:
        return {'error': f'Error resolviendo descarga en Modrinth: {e}'}