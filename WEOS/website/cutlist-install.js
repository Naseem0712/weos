(() => {
  'use strict';
  const help = document.getElementById('cutlistInstallHelp');
  const dialog = document.getElementById('cutlistInstallDialog');
  const install = document.getElementById('cutlistNativeInstall');
  const status = document.getElementById('cutlistInstallStatus');
  if (!help || !dialog || !install || !status) return;

  const standalone = window.matchMedia('(display-mode: standalone)');
  let pendingPrompt;
  let installed = false;
  const update = () => {
    help.hidden = installed || standalone.matches || navigator.standalone === true;
    install.hidden = help.hidden || !pendingPrompt;
  };

  // Not all browsers offer the native prompt. The manual Safari/Chrome
  // instructions work independently and the app registers no caching worker.
  window.addEventListener('beforeinstallprompt', (event) => {
    if (typeof event.prompt !== 'function') return;
    event.preventDefault();
    pendingPrompt = event;
    update();
  });
  window.addEventListener('appinstalled', () => {
    pendingPrompt = undefined;
    installed = true;
    status.textContent = 'CutList was added. Open it from its app icon.';
    update();
  });
  standalone.addEventListener?.('change', update);

  function openGuide() {
    if (installed || standalone.matches || navigator.standalone === true) return;
    status.textContent = '';
    if (!dialog.open) dialog.showModal();
  }
  help.addEventListener('click', openGuide);
  document.getElementById('coInstallShortcut')?.addEventListener('click', openGuide);
  document.addEventListener('cutlist-install-guide', openGuide);
  install.addEventListener('click', async () => {
    if (!pendingPrompt) return;
    const prompt = pendingPrompt;
    pendingPrompt = undefined;
    status.tabIndex = -1;
    status.focus();
    update();
    try {
      const result = await prompt.prompt();
      const outcome = result?.outcome || (await prompt.userChoice)?.outcome;
      if (!installed) status.textContent = outcome === 'accepted'
        ? 'Finish adding CutList using your browser’s confirmation.'
        : 'You can still add CutList from the browser menu.';
    } catch (_) {
      status.textContent = 'You can add CutList from the browser menu.';
    }
  });
  update();
})();
