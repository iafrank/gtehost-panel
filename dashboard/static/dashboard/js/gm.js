(function () {
    const section = document.getElementById('section-eventos');
    if (!section) return;

    const URLS = {
        gm: section.dataset.urlGm,
        items: section.dataset.urlItems,
        tasks: section.dataset.urlTasks,
        presets: section.dataset.urlPresets,
        addons: section.dataset.urlAddons,
    };
    const CSRF = section.dataset.csrf;
    const msgBox = document.getElementById('gm-status-msg');

    function esc(s) {
        return String(s ?? '')
            .replace(/&/g, '&amp;').replace(/</g, '&lt;')
            .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    function notify(text, ok = true) {
        msgBox.textContent = text;
        msgBox.className = `px-4 py-2.5 rounded-xl border text-xs font-medium ${
            ok
                ? 'bg-panel-green/10 border-panel-green/30 text-panel-green'
                : 'bg-panel-red/10 border-panel-red/30 text-panel-red'
        }`;
        msgBox.classList.remove('hidden');
        setTimeout(() => msgBox.classList.add('hidden'), 4500);
    }

    async function api(url, method = 'GET', body = null) {
        const opts = { method, headers: {} };
        if (method !== 'GET') opts.headers['X-CSRFToken'] = CSRF;
        if (body !== null) {
            opts.headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(body);
        }
        const res = await fetch(url, opts);
        return res.json();
    }

    // ─── Sub-pestañas internas ───────────────────────────────────────
    const subTabs = section.querySelectorAll('.gm-subtab');
    const subPanels = section.querySelectorAll('.gm-subpanel');
    subTabs.forEach(btn => {
        btn.addEventListener('click', () => {
            const target = btn.dataset.subtab;
            subTabs.forEach(b => {
                const act = b === btn;
                b.classList.toggle('bg-panel-accent', act);
                b.classList.toggle('text-white', act);
                b.classList.toggle('bg-white/[0.04]', !act);
                b.classList.toggle('text-zinc-400', !act);
            });
            subPanels.forEach(p => p.classList.toggle('hidden', p.id !== 'gm-panel-' + target));
            if (target === 'progresion') { loadBlockedItems(); loadPresets(); }
            if (target === 'automatizacion') { loadTasks(); }
        });
    });

    // ─── 1. EN VIVO: Anuncios, Clima/Hora, Gamerules y Kits ──────────
    document.getElementById('form-gm-announce').addEventListener('submit', async e => {
        e.preventDefault();
        const res = await api(URLS.gm, 'POST', {
            kind: 'announcement',
            title: document.getElementById('gm-ann-title').value.trim(),
            subtitle: document.getElementById('gm-ann-sub').value.trim(),
            sound: document.getElementById('gm-ann-sound').value,
        });
        if (res.error) notify(res.error, false);
        else {
            notify(res.message || 'Anuncio enviado');
            document.getElementById('gm-ann-title').value = '';
            document.getElementById('gm-ann-sub').value = '';
        }
    });

    section.querySelectorAll('.gm-world-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
            const res = await api(URLS.gm, 'POST', {
                kind: 'world_control',
                sub: btn.dataset.sub,
                value: btn.dataset.val,
            });
            notify(res.error || res.message, !res.error);
        });
    });

    section.querySelectorAll('.gm-rule-btn').forEach(btn => {
        btn.addEventListener('click', async () => {
            const res = await api(URLS.gm, 'POST', {
                kind: 'gamerule',
                rule: btn.dataset.rule,
                value: btn.dataset.val,
            });
            notify(res.error || res.message, !res.error);
        });
    });

    document.getElementById('form-gm-kit').addEventListener('submit', async e => {
        e.preventDefault();
        const res = await api(URLS.gm, 'POST', {
            kind: 'give_kit',
            target: document.getElementById('gm-kit-target').value.trim() || '@a',
            item: document.getElementById('gm-kit-item').value.trim(),
            amount: document.getElementById('gm-kit-amount').value,
        });
        notify(res.error || res.message, !res.error);
    });

    // ─── 2. PROGRESIÓN: Borde del Mundo + Ítems Bloqueados ───────────
    document.getElementById('form-gm-border').addEventListener('submit', async e => {
        e.preventDefault();
        const res = await api(URLS.gm, 'POST', {
            kind: 'worldborder',
            size: document.getElementById('gm-border-size').value,
            seconds: document.getElementById('gm-border-secs').value,
        });
        notify(res.error || res.message, !res.error);
    });

    let blockedSet = new Set();
    let catalogCache = [];

    function renderBlockedItems() {
        const grid = document.getElementById('gm-items-grid');
        const customBox = document.getElementById('gm-custom-blocked');
        const catalogIds = new Set(catalogCache.map(c => c.id));

        grid.innerHTML = catalogCache.map(c => {
            const isBlocked = blockedSet.has(c.id);
            return `
                <button type="button" data-item-id="${esc(c.id)}"
                        class="gm-item-toggle text-left p-3 rounded-xl border transition-all flex items-center justify-between gap-2 ${
                            isBlocked
                                ? 'bg-panel-red/15 border-panel-red/40 text-white'
                                : 'bg-black/35 border-white/[0.06] text-zinc-300 hover:border-panel-accent/40'
                        }">
                    <div class="min-w-0">
                        <div class="text-xs font-semibold truncate">${esc(c.label)}</div>
                        <div class="text-[10px] font-mono text-zinc-500 truncate">${esc(c.tier)}</div>
                    </div>
                    <span class="shrink-0 text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${
                        isBlocked ? 'bg-panel-red/25 text-panel-red' : 'bg-panel-green/15 text-panel-green'
                    }">${isBlocked ? 'Bloqueado' : 'Activo'}</span>
                </button>
            `;
        }).join('');

        grid.querySelectorAll('.gm-item-toggle').forEach(btn => {
            btn.addEventListener('click', () => {
                const id = btn.dataset.itemId;
                if (blockedSet.has(id)) blockedSet.delete(id);
                else blockedSet.add(id);
                renderBlockedItems();
            });
        });

        const extras = Array.from(blockedSet).filter(id => !catalogIds.has(id));
        customBox.innerHTML = extras.length
            ? extras.map(id => `
                <span class="inline-flex items-center gap-1.5 text-[11px] font-mono px-2.5 py-1 rounded-lg bg-panel-red/15 text-panel-red border border-panel-red/30">
                    ${esc(id)}
                    <button type="button" data-rm-item="${esc(id)}" class="hover:text-white">&times;</button>
                </span>
            `).join('')
            : '<span class="text-[11px] text-zinc-600">Sin ítems personalizados bloqueados.</span>';

        customBox.querySelectorAll('[data-rm-item]').forEach(btn => {
            btn.addEventListener('click', () => {
                blockedSet.delete(btn.dataset.rmItem);
                renderBlockedItems();
            });
        });
    }

    async function loadBlockedItems() {
        const data = await api(URLS.items);
        if (data.error) return;
        blockedSet = new Set(data.items || []);
        catalogCache = data.catalog || [];
        if (data.world_border_size) {
            document.getElementById('gm-border-size').value = data.world_border_size;
        }
        renderBlockedItems();
    }

    document.getElementById('form-gm-custom-item').addEventListener('submit', e => {
        e.preventDefault();
        const input = document.getElementById('gm-custom-item-id');
        let val = input.value.trim().toLowerCase();
        if (!val) return;
        if (!val.includes(':')) val = 'minecraft:' + val;
        blockedSet.add(val);
        input.value = '';
        renderBlockedItems();
    });

    document.getElementById('btn-save-blocked-items').addEventListener('click', async () => {
        const res = await api(URLS.items, 'POST', { items: Array.from(blockedSet) });
        if (res.error) notify(res.error, false);
        else notify(`Datapack actualizado (${blockedSet.size} receta(s) bloqueada(s)). Se aplicó /reload.`);
    });

    // ─── Etapas / Paquetes de Mods o Plugins ─────────────────────────
    async function loadPresets() {
        const [presetsData, addonsData] = await Promise.all([api(URLS.presets), api(URLS.addons)]);
        const picker = document.getElementById('gm-preset-addons-picker');
        const listEl = document.getElementById('gm-presets-list');

        const addons = addonsData.addons || [];
        picker.innerHTML = addons.length
            ? addons.map(a => `
                <label class="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs font-mono text-zinc-300 cursor-pointer">
                    <input type="checkbox" value="${esc(a.filename)}" class="preset-file-cb accent-panel-accent">
                    <span class="truncate max-w-[200px]">${esc(a.filename)}</span>
                </label>
            `).join('')
            : '<span class="text-xs text-zinc-600">Instalá mods o plugins primero en la pestaña Mods / Plugins para agruparlos en etapas.</span>';

        const presets = presetsData.presets || [];
        if (!presets.length) {
            listEl.innerHTML = '<div class="text-xs text-zinc-600 text-center py-6">Todavía no creaste ninguna etapa de mods/plugins.</div>';
            return;
        }
        listEl.innerHTML = presets.map(p => `
            <div class="flex flex-wrap items-center justify-between gap-3 p-4 rounded-xl bg-black/35 border border-white/[0.06]">
                <div class="min-w-0">
                    <div class="text-sm font-bold text-white">${esc(p.name)}</div>
                    <div class="text-[11px] font-mono text-zinc-500 mt-0.5">${p.files.length} archivo(s) en /${esc(p.folder)}/</div>
                </div>
                <div class="flex flex-wrap items-center gap-2">
                    <button data-pact="apply" data-pmode="unlock" data-pid="${p.id}" class="p-btn text-xs px-3 py-1.5 rounded-lg bg-panel-green/15 hover:bg-panel-green/25 text-panel-green font-semibold">
                        <i class="fa-solid fa-lock-open mr-1"></i> Desbloquear etapa
                    </button>
                    <button data-pact="apply" data-pmode="exclusive" data-pid="${p.id}" class="p-btn text-xs px-3 py-1.5 rounded-lg bg-panel-accent/15 hover:bg-panel-accent/25 text-panel-accent font-semibold">
                        Solo esta etapa
                    </button>
                    <button data-pact="delete" data-pid="${p.id}" class="p-btn text-xs px-2.5 py-1.5 rounded-lg bg-white/[0.05] hover:bg-panel-red/20 text-zinc-400 hover:text-panel-red">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </div>
        `).join('');

        listEl.querySelectorAll('.p-btn').forEach(btn => {
            btn.addEventListener('click', async () => {
                const act = btn.dataset.pact;
                const id = Number(btn.dataset.pid);
                if (act === 'delete' && !confirm('¿Eliminar esta etapa?')) return;
                const res = await api(URLS.presets, 'POST', { action: act, id, mode: btn.dataset.pmode || 'unlock' });
                if (res.error) notify(res.error, false);
                else notify(act === 'apply' ? 'Etapa aplicada. Reiniciá el servidor para cargar los cambios.' : 'Etapa eliminada');
                loadPresets();
            });
        });
    }

    document.getElementById('form-gm-preset').addEventListener('submit', async e => {
        e.preventDefault();
        const name = document.getElementById('gm-preset-name').value.trim();
        const files = Array.from(document.querySelectorAll('.preset-file-cb:checked')).map(cb => cb.value);
        const res = await api(URLS.presets, 'POST', { action: 'create', name, files });
        if (res.error) { notify(res.error, false); return; }
        document.getElementById('gm-preset-name').value = '';
        notify(`Etapa "${name}" guardada`);
        loadPresets();
    });

    // ─── 3. AUTOMATIZACIÓN: Auto-apagado + Tareas Programadas ────────
    async function loadTasks() {
        const data = await api(URLS.tasks);
        document.getElementById('gm-idle-minutes').value = data.auto_shutdown_minutes ?? 0;

        const listEl = document.getElementById('gm-tasks-list');
        const tasks = data.tasks || [];
        if (!tasks.length) {
            listEl.innerHTML = '<div class="text-xs text-zinc-600 text-center py-8">Sin tareas programadas todavía.</div>';
            return;
        }
        listEl.innerHTML = tasks.map(t => `
            <div class="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 rounded-xl bg-black/35 border border-white/[0.06]">
                <div class="min-w-0">
                    <div class="text-sm font-semibold ${t.enabled ? 'text-white' : 'text-zinc-500 line-through'}">${esc(t.name)}</div>
                    <div class="text-[11px] font-mono text-zinc-500">
                        ${esc(t.run_time)} hs • ${esc(t.days === 'all' ? 'Todos los días' : t.days)} • ${esc(t.action_label)} ${t.payload ? `(${esc(t.payload)})` : ''}
                    </div>
                </div>
                <div class="flex items-center gap-2">
                    <button data-tact="toggle" data-tid="${t.id}" class="t-btn text-xs px-3 py-1.5 rounded-lg font-semibold ${t.enabled ? 'bg-panel-yellow/15 text-panel-yellow' : 'bg-panel-green/15 text-panel-green'}">
                        ${t.enabled ? 'Pausar' : 'Activar'}
                    </button>
                    <button data-tact="delete" data-tid="${t.id}" class="t-btn text-xs px-2.5 py-1.5 rounded-lg bg-white/[0.05] hover:bg-panel-red/20 text-zinc-400 hover:text-panel-red">
                        <i class="fa-solid fa-trash"></i>
                    </button>
                </div>
            </div>
        `).join('');

        listEl.querySelectorAll('.t-btn').forEach(btn => {
            btn.addEventListener('click', async () => {
                const act = btn.dataset.tact;
                const id = Number(btn.dataset.tid);
                if (act === 'delete' && !confirm('¿Eliminar esta tarea programada?')) return;
                await api(URLS.tasks, 'POST', { action: act, id });
                notify(act === 'delete' ? 'Tarea eliminada' : 'Estado de la tarea actualizado');
                loadTasks();
            });
        });
    }

    document.getElementById('form-gm-idle').addEventListener('submit', async e => {
        e.preventDefault();
        const mins = document.getElementById('gm-idle-minutes').value;
        await api(URLS.tasks, 'POST', { action: 'set_idle', auto_shutdown_minutes: mins });
        notify(Number(mins) > 0 ? `Auto-apagado configurado en ${mins} minutos sin jugadores.` : 'Auto-apagado desactivado.');
    });

    document.getElementById('form-gm-task').addEventListener('submit', async e => {
        e.preventDefault();
        await api(URLS.tasks, 'POST', {
            action: 'create',
            name: document.getElementById('gm-task-name').value.trim(),
            action_type: document.getElementById('gm-task-type').value,
            payload: document.getElementById('gm-task-payload').value.trim(),
            run_time: document.getElementById('gm-task-time').value,
            days: document.getElementById('gm-task-days').value,
        });
        document.getElementById('gm-task-name').value = '';
        document.getElementById('gm-task-payload').value = '';
        notify('Tarea programada creada y sincronizada');
        loadTasks();
    });

    // Cargar al abrir la pestaña desde el sidebar
    const navLink = document.querySelector('.nav-link[data-section="eventos"]');
    if (navLink) {
        navLink.addEventListener('click', () => {
            loadBlockedItems();
            loadTasks();
        });
    }
})();