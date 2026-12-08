// Market tabs and company details. Without this file both market pages stay
// stacked and every company row is an ordinary link to its own page.
(() => {
  const root = document.getElementById('markets');
  if (!root) return;
  const nav = root.querySelector('.market-tabs');
  const tabs = Array.from(nav.querySelectorAll('a'));
  const panels = tabs.map((tab) => document.getElementById(tab.hash.slice(1)));
  const indexOfHash = () => tabs.findIndex((tab) => tab.hash === location.hash);

  const select = (index) => {
    tabs.forEach((tab, i) => {
      tab.setAttribute('aria-selected', String(i === index));
      tab.tabIndex = i === index ? 0 : -1;
      panels[i].hidden = i !== index;
    });
  };
  const choose = (index) => {
    select(index);
    history.replaceState(null, '', tabs[index].hash);
  };

  nav.setAttribute('role', 'tablist');
  tabs.forEach((tab, i) => {
    tab.id = 'tab-' + panels[i].id;
    tab.setAttribute('role', 'tab');
    tab.setAttribute('aria-controls', panels[i].id);
    panels[i].setAttribute('role', 'tabpanel');
    panels[i].setAttribute('aria-labelledby', tab.id);
    tab.addEventListener('click', (event) => {
      event.preventDefault();
      choose(i);
    });
    tab.addEventListener('keydown', (event) => {
      const next = {
        ArrowRight: (i + 1) % tabs.length,
        ArrowLeft: (i + tabs.length - 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
        ' ': i,
      }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      choose(next);
      tabs[next].focus();
    });
  });
  nav.hidden = false;
  root.classList.add('tabbed');
  select(Math.max(indexOfHash(), 0));
  window.addEventListener('hashchange', () => {
    if (indexOfHash() >= 0) select(indexOfHash());
  });
  // A link to one market opens at the tabs, not part way down the panel.
  if (indexOfHash() >= 0) window.addEventListener('load', () => nav.scrollIntoView());

  const dialog = document.getElementById('company-dialog');
  if (!dialog || !dialog.showModal) return;
  const body = dialog.querySelector('.dialog-body');
  let opener = null;
  let request = 0;

  const open = async (link) => {
    const current = ++request;
    try {
      const response = await fetch(link.href);
      if (!response.ok) throw new Error(String(response.status));
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      const article = page.querySelector('.company-detail');
      if (!article) throw new Error('no article');
      if (current !== request) return;
      body.replaceChildren(document.adoptNode(article));
      opener = link;
      if (!dialog.open) {
        dialog.showModal();
        // One history entry per opened detail, so "back" closes it.
        history.pushState({ company: true }, '');
      }
      dialog.scrollTop = 0;
    } catch (_) {
      // Offline or opened from a file: follow the link instead.
      if (current === request) location.href = link.href;
    }
  };

  root.addEventListener('click', (event) => {
    const row = event.target.closest('tr[data-detail]');
    if (!row || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    open(row.querySelector('a'));
  });
  dialog.addEventListener('click', (event) => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener('close', () => {
    if (opener) opener.focus({ preventScroll: true });
    // Closed by the button, Escape or the backdrop: drop the entry we added.
    if (history.state && history.state.company) history.back();
  });
  window.addEventListener('popstate', () => {
    request += 1;
    if (dialog.open) dialog.close();
  });
})();
