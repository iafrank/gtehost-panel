(function () {
    const section = document.getElementById('section-addons');
    if (!section) return;

    const URL_LIST = section.dataset.urlList;
    const URL_SEARCH = section.dataset.urlSearch;
    const URL_UPLOAD = section.dataset.urlUpload;
    const CSRF = section.dataset.csrf;

    const badgeInfo = document.getElementById('addons-env-badge');
    const vanillaWarn = document.getElementById('addons-vanilla-warn');
    const contentWrap = document.getElementById('addons-content-wrap');
    const installedEl = document.getElementById('addons-installed-list');
    const resultsEl = document.getElementById('modrinth-results');
    const searchInput = document.getElementById('modrinth-query');
    const uploadInput = document.getElementById('addons-file-input');
    const uploadBtn = document.getElementById('btn-upload-addons');
    const statusMsg = document.getElementById('addons-status-msg');

    function esc(s) {
        return String(s ?? '')
            .replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function notify(text, ok = true) {
        statusMsg.textContent = text;
        statusMsg.className = `px-4 py-2.5 rounded-xl border text-xs font-medium ${
            ok
                ? 'bg-panel-green/10 border-panel-green/30 text-panel-green'
                : 'bg-panel-red/10 border-panel-red/30 text-panel-red'
        }`;
        statusMsg.classList.remove('hidden');
        setTimeout(() => statusMsg.classList.add('hidden'), 4500);
    }

    async function postJson(url, body) {
        const res = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': CSRF },
            body: JSON.stringify(body),
        });
        return res.json();
    }

    async function loadAddons() {
        const res = await fetch(URL_LIST);
        const data = await res.json();

        if (data.error) {
            notify(data.error, false);
            return;
        }

        if (!data.supports_addons) {
            vanillaWarn.classList.remove('hidden');
            contentWrap.classList.add('hidden');
            badgeInfo.textContent = `${data.software} ${data.version} (sin mods/plugins)`;
            return;
        }

        vanillaWarn.classList.add('hidden');
        contentWrap.classList.remove('hidden');
        badgeInfo.textContent = `Carpeta /${data.folder}/ • ${data.software} ${data.version}`;

        const items = data.addons || [];
        if (!items.length) {
            installedEl.innerHTML = `
                <div class="text-center py-10 text-zinc-500 text-xs">
                    <i class="fa-solid fa-puzzle-piece text-2xl mb-2 block opacity-40"></i>
                    Todavía no tenés archivos en <code>/${esc(data.folder)}/</code>. Subí un <code>.jar</code> o instalá desde Modrinth abajo.
                </div>`;
            return;
        }

        installedEl.innerHTML = items.map(a => `
            <div class="flex flex-wrap items-center justify-between gap-3 px-4 py-3 rounded-xl bg-black/35 border border-white/[0.06]">
                <div class="flex items-center gap-3 min-w-0">
                    <div class="w-8 h-8 rounded-lg flex items-center justify-center shrink-0 ${a.enabled ? 'bg-panel-green/15 text-panel-green' : 'bg-zinc-800 text-zinc-500'}">
                        <i class="fa-solid fa-puzzle-piece text-xs"></i>
                    </div>
                    <div class="min-w-0">
                        <div class="text-xs sm:text-sm font-mono font-semibold truncate ${a.enabled ? 'text-white' : 'text-zinc-500 line-through'}">${esc(a.filename)}</div>
                        <div class="text-[11px] text-zinc-500">${a.enabled ? 'Activo' : 'Desactivado'} • ${a.size_kb} KB • ${esc(a.updated_at)}</div>
                    </div>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                    <button data-act="toggle" data-file="${esc(a.filename)}" class="addon-act text-xs px-3 py-1.5 rounded-lg font-semibold transition-colors ${a.enabled ? 'bg-panel-yellow/15 hover:bg-panel-yellow/25 text-panel-yellow' : 'bg-panel-green/15 hover:bg-panel-green/25 text-panel-green'}">
                        ${a.enabled ? 'Desactivar' : 'Activar'}
                    </button>
                    <button data-act="delete" data-file="${esc(a.filename)}" class="addon-act text-xs px-2.5 py-1.5 rounded-lg bg-white/[0.05] hover:bg-panel-red/20 text-zinc-400 hover:text-panel-red transition-colors" title="Eliminar">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </div>
        `).join('');

        installedEl.querySelectorAll('.addon-act').forEach(btn => {
            btn.addEventListener('click', async () => {
                const act = btn.dataset.act;
                const filename = btn.dataset.file;
                if (act === 'delete' && !confirm(`¿Eliminar ${filename}?`)) return;
                const r = await postJson(URL_LIST, { action: act, filename });
                if (r.error) { notify(r.error, false); return; }
                notify(act === 'delete' ? `${filename} eliminado` : 'Estado actualizado (reiniciá el server para aplicar)');
                loadAddons();
            });
        });
    }

    async function searchModrinth() {
        const q = searchInput.value.trim();
        resultsEl.innerHTML = '<div class="col-span-full text-center py-8 text-xs text-zinc-500"><i class="fa-solid fa-spinner fa-spin mr-1"></i> Buscando en Modrinth...</div>';
        const res = await fetch(`${URL_SEARCH}?q=${encodeURIComponent(q)}`);
        const data = await res.json();

        if (data.error) {
            resultsEl.innerHTML = `<div class="col-span-full text-center py-6 text-xs text-panel-red">${esc(data.error)}</div>`;
            return;
        }
        const hits = data.results || [];
        if (!hits.length) {
            resultsEl.innerHTML = '<div class="col-span-full text-center py-8 text-xs text-zinc-500">Sin resultados compatibles para tu software y versión actual.</div>';
            return;
        }

        resultsEl.innerHTML = hits.map(h => `
            <div class="bg-black/35 border border-white/[0.07] hover:border-panel-accent/40 rounded-xl p-4 flex flex-col justify-between gap-3 transition-colors">
                <div class="flex items-start gap-3">
                    <img src="${esc(h.icon_url) || 'https://mc-heads.net/avatar/Steve/40'}" alt="" class="w-10 h-10 rounded-lg bg-zinc-900 border border-white/10 object-cover shrink-0">
                    <div class="min-w-0">
                        <div class="text-sm font-bold text-white truncate">${esc(h.title)}</div>
                        <div class="text-[11px] text-zinc-500">por ${esc(h.author)} • ${Number(h.downloads).toLocaleString()} descargas</div>
                    </div>
                </div>
                <p class="text-xs text-zinc-400 line-clamp-2">${esc(h.description)}</p>
                <button data-pid="${esc(h.project_id)}" data-title="${esc(h.title)}" class="btn-modrinth-install w-full py-2 rounded-lg bg-panel-accent/15 hover:bg-panel-accent text-panel-accent hover:text-white border border-panel-accent/30 text-xs font-semibold transition-all">
                    <i class="fa-solid fa-download mr-1"></i> Instalar compatible
                </button>
            </div>
        `).join('');

        resultsEl.querySelectorAll('.btn-modrinth-install').forEach(btn => {
            btn.addEventListener('click', async () => {
                const orig = btn.innerHTML;
                btn.disabled = true;
                btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Instalando...';
                const r = await postJson(URL_LIST, { action: 'install', project_id: btn.dataset.pid });
                btn.disabled = false;
                btn.innerHTML = orig;
                if (r.error) { notify(r.error, false); return; }
                notify(`${btn.dataset.title} instalado (${r.filename}). Reiniciá el servidor para cargarlo.`);
                loadAddons();
            });
        });
    }

    // Subir .jar desde la PC
    uploadBtn.addEventListener('click', () => uploadInput.click());
    uploadInput.addEventListener('change', async () => {
        if (!uploadInput.files.length) return;
        const fd = new FormData();
        Array.from(uploadInput.files).forEach(f => fd.append('files', f));
        uploadBtn.disabled = true;
        uploadBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Subiendo...';
        try {
            const res = await fetch(URL_UPLOAD, { method: 'POST', headers: { 'X-CSRFToken': CSRF }, body: fd });
            const data = await res.json();
            if (data.error) notify(data.error, false);
            else notify(`Subido correctamente: ${(data.saved || []).join(', ')}`);
            loadAddons();
        } finally {
            uploadInput.value = '';
            uploadBtn.disabled = false;
            uploadBtn.innerHTML = '<i class="fa-solid fa-upload"></i> Subir .jar';
        }
    });

    document.getElementById('form-modrinth-search').addEventListener('submit', e => {
        e.preventDefault();
        searchModrinth();
    });

    // Cargar automáticamente cuando tocás la pestaña en el sidebar
    const navLink = document.querySelector('.nav-link[data-section="addons"]');
    if (navLink) {
        navLink.addEventListener('click', () => {
            loadAddons();
            if (!resultsEl.dataset.loaded) {
                resultsEl.dataset.loaded = '1';
                searchModrinth();
            }
        });
    }
})();