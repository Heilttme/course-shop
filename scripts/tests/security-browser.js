async (page) => {
  const evidenceDir = typeof EVIDENCE_DIR === 'string' ? EVIDENCE_DIR : './evidence';
  const target = 'https://15073.koara.live/shop/';
  const context = await page.context().browser().newContext({ viewport: { width: 1365, height: 900 } });
  const p = await context.newPage();
  const payload = 'QA <img data-qa-xss src=x onerror=window.__deskXss=1>';
  const email = 'qa-xss-' + Date.now() + '@example.test';
  let id;
  try {
    const response = await context.request.post(target + 'api/auth/register', {
      headers: { 'Origin': 'https://15073.koara.live', 'X-Shop-Request': '1' },
      data: { name: payload, email, password: 'QA-' + Date.now() + '-' + Math.random().toString(36) }
    });
    if (response.status() !== 201) throw new Error('Could not create the isolated XSS fixture');
    id = (await response.json()).id;
    await p.goto(target);
    await p.getByRole('heading', { name: 'Блокнот «Планы»', exact: true }).waitFor();
    await p.locator('.header').getByRole('button', { name: 'Личный кабинет' }).click();
    await p.locator('#profile-name').filter({ hasText: payload }).waitFor();
    if (await p.locator('[data-qa-xss]').count()) throw new Error('Profile payload created an HTML element');
    if (await p.evaluate(() => window.__deskXss)) throw new Error('Profile payload executed JavaScript');
    await p.screenshot({ path: evidenceDir + '/security-xss-profile.png', fullPage: true });
    await p.getByRole('navigation').getByRole('button', { name: 'Коллекция', exact: true }).click();
    await p.getByRole('button', { name: /^В корзину:/ }).first().click();
    await p.getByRole('button', { name: 'Открыть корзину' }).click();
    await p.getByRole('button', { name: /Оформить заказ/ }).click();
    if (await p.getByLabel('Имя получателя').inputValue() !== payload) throw new Error('Checkout did not preserve the literal profile value');
    if (await p.locator('[data-qa-xss]').count()) throw new Error('Checkout payload escaped the input attribute');
    if (await p.evaluate(() => window.__deskXss)) throw new Error('Checkout payload executed JavaScript');
    await p.screenshot({ path: evidenceDir + '/security-xss-checkout.png' });
    await p.getByRole('button', { name: 'Закрыть окно' }).click();
    await p.locator('.header').getByRole('button', { name: 'Личный кабинет' }).click();
    await p.getByRole('button', { name: /Выйти/ }).click();
    return { id: 'SEC-15', status: 'passed', profileIsText: true, checkoutAttributeIsText: true, injectedElements: 0, markerExecuted: false, fixtureUserId: id };
  } finally {
    await context.close();
  }
}
