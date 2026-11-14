async (page) => {
  const evidenceDir = typeof EVIDENCE_DIR === 'string' ? EVIDENCE_DIR : './evidence';
  const ctx = await page.context().browser().newContext({ viewport: { width: 1365, height: 900 } });
  const p = await ctx.newPage();
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  await p.goto('https://15073.koara.live/shop/');
  await p.getByRole('heading', { name: 'Блокнот «Планы»', exact: true }).waitFor();
  await p.screenshot({ path: evidenceDir + '/desktop.png', fullPage: true });
  await p.getByRole('button', { name: 'Для паузы', exact: true }).click();
  if (await p.locator('.product-card').count() !== 1) throw new Error('Category filter failed');
  await p.getByRole('button', { name: 'Все вещи', exact: true }).click();
  await p.getByRole('searchbox', { name: 'Поиск товаров' }).fill('несуществующаявещь');
  await p.getByRole('heading', { name: 'Пока ничего не нашлось' }).waitFor();
  await p.getByRole('searchbox', { name: 'Поиск товаров' }).fill('');
  await p.getByRole('button', { name: 'Подробнее: Блокнот «Планы»', exact: true }).click();
  await p.getByRole('dialog').getByRole('heading', { name: 'Блокнот «Планы»' }).waitFor();
  await p.getByRole('button', { name: 'Закрыть окно' }).click();
  await p.getByRole('button', { name: 'В корзину: Блокнот «Планы»', exact: true }).click();
  await p.getByRole('button', { name: 'Открыть корзину' }).click();
  await p.getByRole('button', { name: 'Увеличить количество: Блокнот «Планы»' }).click();
  await p.getByRole('button', { name: /Оформить заказ/ }).click();
  await p.getByRole('button', { name: 'Создать аккаунт', exact: true }).click();
  const email = 'browser-final-' + Date.now() + '@example.test';
  await p.getByLabel('Ваше имя').fill('Анна Проверочная');
  await p.getByLabel('Email', { exact: true }).fill(email);
  await p.getByLabel(/^Пароль/).fill('UI-' + Date.now() + '-' + Math.random().toString(36));
  await p.getByRole('button', { name: /Создать аккаунт/ }).click();
  await p.getByRole('heading', { name: 'Оформление заказа' }).waitFor();
  await p.getByLabel('Комментарий к заказу').fill('Проверка рабочего приложения');
  await p.getByRole('button', { name: /Подтвердить заказ/ }).click();
  await p.getByRole('heading', { name: 'Всё на своих местах.' }).waitFor();
  await p.getByRole('button', { name: /Перейти к моим заказам/ }).click();
  await p.getByRole('link', { name: /Скачать PDF/ }).waitFor({ timeout: 45000 });
  const [download] = await Promise.all([
    p.waitForEvent('download'), p.getByRole('link', { name: /Скачать PDF/ }).first().click()
  ]);
  if (await download.failure()) throw new Error('PDF download failed');
  await download.saveAs(evidenceDir + '/browser-order.pdf');
  await p.screenshot({ path: evidenceDir + '/orders-desktop.png', fullPage: true });
  await p.getByRole('button', { name: /Выйти/ }).click();
  await p.getByRole('heading', { name: 'Для вашего ритма' }).waitFor();
  await ctx.close();
  if (errors.length) throw new Error(errors.join('; '));
  return { passed: ['catalog', 'categories', 'search', 'details', 'cart quantity', 'register during checkout', 'order', 'PDF generated and downloaded', 'logout'], pageErrors: errors };
}
