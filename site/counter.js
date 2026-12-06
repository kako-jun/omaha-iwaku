// The counter is optional: a failure, an odd value or being offline must show nothing.
(async () => {
  try {
    const response = await fetch('https://api.nostalgic.llll-ll.com/visit?action=increment&id=omaha-iwaku-c61dd68b&format=text', { cache: 'no-store' });
    if (!response.ok) return;
    const count = (await response.text()).trim();
    if (!/^\d+$/.test(count)) return;
    document.getElementById('visit-count').textContent = Number(count).toLocaleString();
    document.getElementById('visit-counter').hidden = false;
  } catch (_) { /* no counter while offline */ }
})();
