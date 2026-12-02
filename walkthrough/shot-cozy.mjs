import { chromium } from 'playwright';
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 2100, height: 900 } });
await p.goto('file://' + process.cwd() + '/.cache/cozy/mock.html'); await p.waitForTimeout(2500);
const rows = await p.locator('.row').all();
await rows[0].screenshot({ path: '.cache/cozy/steps-options.png' }); await rows[1].screenshot({ path: '.cache/cozy/slide-options.png' });
await b.close();
