async (page) => {
  const evidenceDir = typeof EVIDENCE_DIR === 'string' ? EVIDENCE_DIR : './evidence';
  const issues = [];
  page.on('pageerror', error => issues.push(error.message));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await page.goto('https://15073.koara.live/shop/');
  await page.getByRole('heading', { name: 'Блокнот «Планы»', exact: true }).waitFor();
  await page.getByRole('heading', { name: 'Для вашего ритма' }).scrollIntoViewIfNeeded();
  await page.evaluate(async () => { await document.fonts.ready; await Promise.all([...document.images].map(i => i.decode())); });
  await page.evaluate(() => scrollTo({ top: 0, behavior: 'instant' }));
  await page.screenshot({ path: evidenceDir + '/design-v2-desktop.png', fullPage: true });
  const viewports = [];
  for (const width of [320, 360, 375, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    const measurement = await page.evaluate(() => ({
      width: innerWidth, overflow: document.documentElement.scrollWidth > innerWidth,
      heroLines: Math.round(document.querySelector('.hero h1').getBoundingClientRect().height / parseFloat(getComputedStyle(document.querySelector('.hero h1')).lineHeight))
    }));
    if (measurement.overflow || measurement.heroLines !== 3) throw new Error('Responsive layout failed at ' + width);
    viewports.push(measurement);
  }
  await page.getByRole('button', { name: 'В корзину: Блокнот «Планы»', exact: true }).click();
  await page.getByRole('button', { name: 'Открыть корзину' }).click();
  await page.locator('#overlay').click({ position: { x: 5, y: 200 } });
  if (await page.locator('#drawer').isHidden()) throw new Error('Backdrop unexpectedly dismissed cart');
  await page.getByRole('button', { name: 'Закрыть корзину' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.evaluate(() => scrollTo({ top: 0, behavior: 'instant' }));
  await page.screenshot({ path: evidenceDir + '/design-v2-mobile.png', fullPage: true });
  await page.getByRole('button', { name: 'Открыть корзину' }).click();
  await page.getByRole('button', { name: 'Увеличить количество: Блокнот «Планы»' }).click();
  await page.screenshot({ path: evidenceDir + '/design-v2-mobile-cart.png' });
  await page.getByRole('button', { name: /Оформить заказ/ }).click();
  await page.getByRole('heading', { name: 'С возвращением' }).waitFor();
  await page.screenshot({ path: evidenceDir + '/design-v2-mobile-login.png' });
  await page.getByRole('button', { name: 'Закрыть окно' }).click();
  if (issues.length) throw new Error(issues.join('; '));
  return { status: 'passed', viewports, backdropDismissal: false, mobileCartAndLogin: true, pageErrors: issues };
}
