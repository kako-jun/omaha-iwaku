// Pin the sheet-end clearance to the guidance bar's exact height.
// The in-flow twin (.guidance-clear) carries the same text as the fixed bar
// (.guidance-bar), but it is a touch narrower, so its text can wrap to more
// lines than the bar and leave a few px of extra room below the counter
// line. Measure the bar and set the twin's height to match, on load and on
// every resize. Without JS the twin still reserves approximately the right
// room, so the counter line is never hidden either way.
(() => {
  const bar = document.querySelector('.guidance-bar');
  const clear = document.querySelector('.guidance-clear');
  if (!bar || !clear) return;
  const sync = () => { clear.style.height = bar.offsetHeight + 'px'; };
  sync();
  window.addEventListener('load', sync);
  window.addEventListener('resize', sync);
})();
