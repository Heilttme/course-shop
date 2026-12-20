async (page) => {
  if (typeof TEST_ADMIN !== 'object') throw new Error('Provide a disposable administrator fixture');
  const evidenceDir = typeof EVIDENCE_DIR === 'string' ? EVIDENCE_DIR : './evidence';
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto('https://15073.koara.live/shop/');
  await page.locator('.header').getByRole('button', { name: 'Личный кабинет' }).click();
  await page.getByLabel('Email', { exact: true }).fill(TEST_ADMIN.email);
  await page.getByLabel(/^Пароль/).fill(TEST_ADMIN.password);
  await page.getByRole('button', { name: /^Войти/ }).click();
  await page.getByRole('heading', { name: 'Рабочий стол', exact: true }).waitFor();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: evidenceDir + '/design-v2-admin-catalog.png', fullPage: true });
  await page.getByRole('button', { name: 'Состояние обработки' }).click();
  await page.getByRole('columnheader', { name: 'Событие', exact: true }).waitFor();
  await page.getByRole('cell', { name: 'Успешный вход', exact: true }).first().waitFor();
  await page.screenshot({ path: evidenceDir + '/design-v2-admin-ops.png', fullPage: true });
  const warnings = await page.locator('.audit-event.warning').count();
  const auditRows = await page.locator('.audit-table tbody tr').count();
  await page.setViewportSize({ width: 390, height: 844 });
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) throw new Error('Mobile audit overflow');
  await page.getByRole('button', { name: 'Выйти', exact: true }).click();
  return { status: 'passed', localizedAudit: true, auditRows, warningRows: warnings, mobileOverflow: false };
}
