import { chromium } from 'playwright';
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 2200, height: 960 } });
await p.goto('file://' + process.cwd() + '/.cache/cozy/subtle.html'); await p.waitForTimeout(13000);
const rows = await p.locator('.row').all();
await rows[0].screenshot({ path: '.cache/cozy/subtle-steps.png' }); await rows[1].screenshot({ path: '.cache/cozy/subtle-slides.png' });
await b.close();
