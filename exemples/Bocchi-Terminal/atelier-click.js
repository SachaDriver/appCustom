(() => {
    let lastId, lastNativeClick = 0;
    document.addEventListener('click', event => {
        if (event.isTrusted) lastNativeClick = performance.now();
    }, true);
    async function readClick() {
        try {
            const response = await fetch('atelier-click.json?t=' + Date.now(), {cache: 'no-store'});
            if (!response.ok) return;
            const click = await response.json();
            if (!click.id || click.id === lastId || Date.now() - click.at > 400) return;
            lastId = click.id;
            if (performance.now() - lastNativeClick < 200) return;
            const target = document.elementFromPoint(click.x, click.y);
            if (target && click.x < DIR_CONTAINER_WIDTH) target.click();
        } catch (_) {
            // The desktop relay can be absent when this project runs standalone.
        } finally {
            setTimeout(readClick, 120);
        }
    }
    setTimeout(readClick, 250);
})();
