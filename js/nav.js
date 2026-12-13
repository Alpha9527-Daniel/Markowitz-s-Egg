// 顶部导航：二级菜单点击展开 / 点击外部或 Esc 收起；窄屏菜单折叠
(function () {
  const items = Array.from(document.querySelectorAll('[data-nav-item]'));

  function closeAll(except) {
    items.forEach((item) => {
      if (item === except) return;
      item.dataset.open = 'false';
      const btn = item.querySelector('[data-nav-toggle]');
      if (btn) btn.setAttribute('aria-expanded', 'false');
    });
  }

  items.forEach((item) => {
    const btn = item.querySelector('[data-nav-toggle]');
    if (!btn) return;
    btn.addEventListener('click', (event) => {
      event.preventDefault();
      event.stopPropagation();
      const willOpen = item.dataset.open !== 'true';
      closeAll(item);
      item.dataset.open = String(willOpen);
      btn.setAttribute('aria-expanded', String(willOpen));
    });
  });

  document.addEventListener('click', (event) => {
    if (!event.target.closest('[data-nav-item]')) closeAll(null);
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeAll(null);
  });

  const mobileBtn = document.querySelector('[data-nav-mobile-toggle]');
  const mobilePanel = document.querySelector('[data-nav-mobile]');
  if (mobileBtn && mobilePanel) {
    mobileBtn.addEventListener('click', () => {
      const opened = mobilePanel.dataset.open !== 'true';
      mobilePanel.dataset.open = String(opened);
      mobileBtn.setAttribute('aria-expanded', String(opened));
    });
  }
})();
