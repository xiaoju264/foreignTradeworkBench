const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require(process.env.WORKBENCH_PLAYWRIGHT || 'playwright');

async function main(){
  const browser=await chromium.launch({headless:true,executablePath:process.env.WORKBENCH_BROWSER});
  try{
    const page=await browser.newPage({viewport:{width:1440,height:900}});
    await page.goto('http://127.0.0.1:8000/');
    await page.getByText('HANGZHOU HAIPAI IMPORT & EXPORT CO., LTD.',{exact:true}).waitFor();
    const preview=page.locator('.preview-panel');
    const label=await preview.getByText('Buyer',{exact:true}).boundingBox();
    const value=await preview.getByText('NORTHSTAR IMPORTS LTD.',{exact:true}).first().boundingBox();
    assert.ok(label&&value&&value.x-label.x<115,'Buyer value must be adjacent to the short label column');
    await preview.getByText('2520.00',{exact:true}).waitFor();
    await page.screenshot({path:path.resolve(__dirname,'../.test-output/haipai-preview.png')});
    console.log('Demo automatically loaded; compact Buyer alignment and total verified.');
  }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exit(1);});
