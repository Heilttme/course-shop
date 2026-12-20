const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const root = path.resolve(__dirname, '../..');

(async () => {
  const filename = path.resolve(process.argv[2] || '');
  if (!filename.startsWith(path.join(root, 'scripts', 'tests') + path.sep)) throw new Error('Use a test script from this project');
  const evidenceDir = path.join(root, 'evidence');
  fs.mkdirSync(evidenceDir, { recursive: true });
  const globals = { URL, console, EVIDENCE_DIR: evidenceDir };
  if (process.env.SHOP_TEST_ADMIN_FILE) globals.TEST_ADMIN = JSON.parse(fs.readFileSync(process.env.SHOP_TEST_ADMIN_FILE, 'utf8'));
  const fn = vm.runInNewContext('(' + fs.readFileSync(filename, 'utf8') + ')', globals);
  const browser = await chromium.launch({ headless: true, channel: process.env.BROWSER_CHANNEL || 'chrome' });
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    const page = await context.newPage();
    const result = await fn(page);
    if (process.argv[3]) {
      const report = path.resolve(process.argv[3]);
      if (!report.startsWith(evidenceDir + path.sep)) throw new Error('Save browser reports under evidence/');
      fs.writeFileSync(report, JSON.stringify(result, null, 2));
    }
    console.log(JSON.stringify(result, null, 2));
    if (result.status === 'failed') process.exitCode = 1;
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error.stack); process.exitCode = 1; });
