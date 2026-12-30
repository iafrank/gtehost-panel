import re
import time
import requests

HEADERS = {'User-Agent': 'GTEHOST-Panel/2.0'}
_CACHE: dict[str, tuple[float, list[str]]] = {}
CACHE_TTL_SECONDS = 1800

FALLBACK_VERSIONS = [
    '1.21.4', '1.21.3', '1.21.1', '1.21',
    '1.20.6', '1.20.4', '1.20.2', '1.20.1',
    '1.19.4', '1.19.2', '1.18.2', '1.16.5', '1.12.2',
]


def _ver_key(ver: str):
    nums = [int(x) for x in re.findall(r'\d+', ver)]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def get_versions_for_software(software: str) -> list[str]:
    sw = (software or 'Paper').strip().lower()
    now = time.time()

    if sw in _CACHE and (now - _CACHE[sw][0]) < CACHE_TTL_SECONDS:
        return _CACHE[sw][1]

    versions: list[str] = []
    try:
        if sw == 'paper':
            r = requests.get('https://api.papermc.io/v2/projects/paper', headers=HEADERS, timeout=8)
            r.raise_for_status()
            versions = list(reversed(r.json().get('versions', [])))

        elif sw == 'purpur':
            r = requests.get('https://api.purpurmc.org/v2/purpur', headers=HEADERS, timeout=8)
            r.raise_for_status()
            versions = list(reversed(r.json().get('versions', [])))

        elif sw == 'vanilla':
            r = requests.get('https://launchermeta.mojang.com/mc/game/version_manifest_v2.json', headers=HEADERS, timeout=8)
            r.raise_for_status()
            versions = [v['id'] for v in r.json().get('versions', []) if v.get('type') == 'release']

        elif sw == 'fabric':
            r = requests.get('https://meta.fabricmc.net/v2/versions/game', headers=HEADERS, timeout=8)
            r.raise_for_status()
            versions = [v['version'] for v in r.json() if v.get('stable')]

        elif sw == 'forge':
            r = requests.get('https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json', headers=HEADERS, timeout=8)
            r.raise_for_status()
            promos = r.json().get('promos', {})
            unique = {k.split('-')[0] for k in promos.keys() if '-' in k}
            versions = sorted(unique, key=_ver_key, reverse=True)

        elif sw == 'neoforge':
            r = requests.get('https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge', headers=HEADERS, timeout=8)
            r.raise_for_status()
            raw = r.json().get('versions', [])
            mc_set = set()
            for v in raw:
                parts = v.split('.')
                if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                    minor, patch = int(parts[0]), int(parts[1])
                    mc_ver = f'1.{minor}' if patch == 0 else f'1.{minor}.{patch}'
                    mc_set.add(mc_ver)
            versions = sorted(mc_set, key=_ver_key, reverse=True)
    except Exception:
        versions = []

    if not versions:
        versions = FALLBACK_VERSIONS

    _CACHE[sw] = (now, versions)
    return versions