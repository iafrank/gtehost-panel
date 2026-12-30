function bindVersionSelector(softwareSelect, versionSelect, initialVersion) {
    if (!softwareSelect || !versionSelect) return;

    async function loadVersions(keepInitial) {
        const sw = softwareSelect.value;
        const prev = keepInitial ? initialVersion : versionSelect.value;
        versionSelect.disabled = true;
        versionSelect.innerHTML = '<option value="">Cargando versiones...</option>';

        try {
            const res = await fetch(`/api/versions/?software=${encodeURIComponent(sw)}`);
            const data = await res.json();
            const list = data.versions || [];

            versionSelect.innerHTML = list
                .map(v => `<option value="${v}">${v}</option>`)
                .join('');

            if (prev && list.includes(prev)) {
                versionSelect.value = prev;
            } else if (keepInitial && prev) {
                const opt = document.createElement('option');
                opt.value = prev;
                opt.textContent = prev;
                versionSelect.prepend(opt);
                versionSelect.value = prev;
            }
        } catch {
            versionSelect.innerHTML = `<option value="${prev || '1.21.4'}">${prev || '1.21.4'}</option>`;
        } finally {
            versionSelect.disabled = false;
        }
    }

    softwareSelect.addEventListener('change', () => loadVersions(false));
    loadVersions(true);
}