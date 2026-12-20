const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const crypto = require('node:crypto');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const evidence = path.join(root, 'evidence');
const shop = process.env.SHOP_BASE || 'https://localhost:18443/shop/';

async function credentials() {
  const content = await fs.readFile(path.join(root, 'secrets/defense/shop.env'), 'utf8');
  return Object.fromEntries(content.trim().split('\n').map(line => {
    const separator = line.indexOf('=');
    return [line.slice(0, separator), line.slice(separator + 1)];
  }));
}

async function storefront(browser) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, ignoreHTTPSErrors: true });
  const errors = [];
  const statuses = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('response', response => {
    if (response.url().startsWith(shop)) statuses.push(response.status());
  });
  await page.goto(shop);
  await page.getByRole('heading', { name: 'Блокнот «Планы»', exact: true }).waitFor();
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: path.join(evidence, 'defense-store.png'), animations: 'disabled' });

  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: path.join(evidence, 'defense-mobile.png'), animations: 'disabled' });
  await page.getByRole('button', { name: 'В корзину: Блокнот «Планы»', exact: true }).click();
  await page.getByRole('button', { name: 'Открыть корзину' }).click();
  await page.getByRole('button', { name: /Оформить заказ/ }).click();
  await page.getByRole('button', { name: 'Создать аккаунт', exact: true }).click();
  await page.getByLabel('Ваше имя').fill('Посетитель защиты');
  await page.getByLabel('Email', { exact: true }).fill(`demo-${crypto.randomUUID()}@example.test`);
  await page.getByLabel(/^Пароль/).fill(crypto.randomBytes(24).toString('hex'));
  await page.getByRole('button', { name: /Создать аккаунт/ }).click();
  await page.getByRole('heading', { name: 'Оформление заказа' }).waitFor();
  await page.getByRole('button', { name: /Подтвердить заказ/ }).click();
  await page.getByRole('heading', { name: 'Всё на своих местах.' }).waitFor();
  await page.getByRole('button', { name: /Перейти к моим заказам/ }).click();
  const pdf = page.getByRole('link', { name: /Скачать PDF/ });
  await pdf.waitFor({ timeout: 20000 });
  const [download] = await Promise.all([page.waitForEvent('download'), pdf.click()]);
  const output = path.join(evidence, 'defense-order.pdf');
  await download.saveAs(output);
  assert.equal((await fs.readFile(output)).subarray(0, 5).toString(), '%PDF-');
  await page.screenshot({ path: path.join(evidence, 'defense-mobile-order.png') });
  assert.deepEqual(errors, []);
  assert(statuses.every(status => status < 400), statuses.join(', '));
  await page.close();
  return { requests: statuses.length, statuses, noMobileOverflow: true, download: true };
}

async function dashboards(browser) {
  const alerts = await browser.newPage({ viewport: { width: 1440, height: 850 } });
  await alerts.goto('http://127.0.0.1:19093/#/alerts');
  await alerts.getByText('ShopGatewayServerErrors', { exact: false }).first().waitFor({ timeout: 8000 });
  await alerts.screenshot({ path: path.join(evidence, 'defense-alertmanager.png') });
  await alerts.close();
  const env = await credentials();
  const grafana = await browser.newPage({ viewport: { width: 1440, height: 1100 } });
  await grafana.goto('http://127.0.0.1:13000/d/quiet-desk?orgId=1&from=now-15m&to=now');
  await grafana.locator('input[name=user]').fill('admin');
  await grafana.locator('input[name=password]').fill(env.GRAFANA_PASSWORD);
  await grafana.getByRole('button', { name: 'Log in', exact: true }).click();
  await grafana.getByText('Доступность целей', { exact: true }).waitFor();
  await grafana.getByText('API за балансировщиком', { exact: true }).waitFor();
  await grafana.screenshot({ path: path.join(evidence, 'defense-grafana.png') });
  await grafana.close();
}

async function roles(browser) {
  const env = await credentials();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, ignoreHTTPSErrors: true });
  await page.goto(shop);
  await page.getByRole('heading', { name: 'Блокнот «Планы»', exact: true }).waitFor();
  await page.screenshot({ path: path.join(evidence, 'defense-store.png'), animations: 'disabled' });
  await page.getByRole('button', { name: 'Личный кабинет', exact: true }).first().click();
  await page.getByLabel('Email', { exact: true }).fill(env.ADMIN_EMAIL);
  await page.getByLabel(/^Пароль/).fill(env.ADMIN_PASSWORD);
  await page.getByRole('dialog').getByRole('button', { name: /Войти/ }).click();
  await page.getByRole('button', { name: 'Пользователи', exact: true }).click();
  const role = page.getByLabel('Роль', { exact: true }).first();
  await role.waitFor();
  assert.equal(await role.inputValue(), 'admin');
  await page.screenshot({ path: path.join(evidence, 'defense-roles.png') });
  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: path.join(evidence, 'defense-mobile-roles.png') });
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    if (process.argv.includes('--dashboards')) {
      await dashboards(browser);
    } else if (process.argv.includes('--roles')) {
      await roles(browser);
    } else {
      const result = await storefront(browser);
      await fs.writeFile(path.join(evidence, 'defense-browser.json'), JSON.stringify(result, null, 2) + '\n');
      console.log(result);
    }
  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
