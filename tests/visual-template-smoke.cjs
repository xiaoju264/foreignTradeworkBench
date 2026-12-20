const path = require('node:path');
const assert = require('node:assert/strict');
const {chromium}=require(process.env.WORKBENCH_PLAYWRIGHT||'playwright');

async function main(){
  const root=path.resolve(__dirname,'..');
  const browser=await chromium.launch({headless:true,executablePath:process.env.WORKBENCH_BROWSER});
  try{
    const page=await browser.newPage({viewport:{width:1600,height:1050},acceptDownloads:true});
    await page.goto(process.env.WORKBENCH_URL||'http://127.0.0.1:8765');
    await page.getByRole('button',{name:'模板库',exact:true}).click();
    await page.getByRole('button',{name:'导入模板',exact:true}).click();
    await page.locator('.intake-dialog input[type=file]').first().setInputFiles(process.env.WORKBENCH_SAMPLE);
    await page.getByText('原图版式 · 点击蓝绿色字段区域编辑绑定，水印与原图图案保留').waitFor({timeout:60000});
    assert.equal(await page.locator('.template-dialog .sheet-image').count(),3);
    await page.screenshot({path:path.join(root,'.test-output','visual-template-editor.png')});
    await page.getByRole('button',{name:'保存模板',exact:true}).click();
    await page.getByRole('button',{name:'模板字段',exact:true}).waitFor();
    await page.getByLabel('装箱单号',{exact:false}).fill('PL-2026-001');
    await page.getByLabel('中文公司名称',{exact:false}).fill('示例贸易有限公司');
    await page.getByPlaceholder('请输入出口商名称',{exact:true}).fill('EXAMPLE TRADING CO., LTD.');
    await page.getByPlaceholder('请输入收货人',{exact:true}).fill('SAMPLE CUSTOMER LTD.');
    await page.getByRole('button',{name:'商品明细',exact:true}).click();
    await page.getByLabel('规格型号',{exact:true}).fill('MODEL-X25');
    await page.getByLabel('箱号',{exact:true}).fill('CTN-01');
    await page.getByLabel('商品名称及描述',{exact:true}).fill('Stainless Steel Kitchenware');
    await page.getByLabel('总数量',{exact:true}).fill('500');
    await page.getByLabel('净重 kg',{exact:true}).fill('120');
    await page.getByLabel('毛重 kg',{exact:true}).fill('135');
    await page.locator('.preview-panel').getByText('MODEL-X25',{exact:true}).waitFor();
    await page.locator('.preview-panel').getByText('PL-2026-001',{exact:true}).waitFor();
    await page.screenshot({path:path.join(root,'.test-output','visual-template-workbench.png')});
    const download=page.waitForEvent('download');
    await page.getByRole('button',{name:'导出 Excel',exact:true}).click();
    await (await download).saveAs(path.join(root,'.test-output','visual-sample.xlsx'));
    // Capture the same live preview at its actual canvas size, with no viewport cropping.
    const size=await page.locator('.preview-panel .paper').evaluate(element=>{const copy=element.cloneNode(true);copy.style.position='relative';copy.style.transform='none';copy.style.boxShadow='none';document.body.replaceChildren(copy);document.body.style.margin='0';return {width:Math.ceil(parseFloat(copy.style.width)),height:Math.ceil(parseFloat(copy.style.height))};});
    await page.setViewportSize(size);
    await page.locator('.paper').screenshot({path:path.join(root,'.test-output','visual-template-preview.png')});
    console.log('Visual template browser flow passed, including 3 artwork segments and dynamic header/item fields.');
  }finally{await browser.close();}
}
main().catch(e=>{console.error(e);process.exit(1);});
