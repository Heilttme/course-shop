async (page) => {
  if (typeof TEST_ADMIN !== 'object') throw new Error('Use a disposable administrator fixture');
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto('https://15073.koara.live/shop/');
  await page.getByRole('heading', {name:'Блокнот «Планы»',exact:true}).waitFor();
  await page.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode().catch(()=>null)));});
  await page.screenshot({path:EVIDENCE_DIR+'/validation-store.png'});
  await page.locator('.header').getByRole('button',{name:'Личный кабинет'}).click();
  await page.getByLabel('Email',{exact:true}).fill(TEST_ADMIN.email);
  await page.getByLabel(/^Пароль/).fill(TEST_ADMIN.password);
  await page.getByRole('button',{name:/^Войти/}).click();
  await page.getByRole('heading',{name:'Рабочий стол',exact:true}).waitFor();
  const response = page.waitForResponse(r=>r.url().endsWith('/shop/api/admin/ops')&&r.status()===200);
  await page.getByRole('button',{name:'Состояние обработки',exact:true}).click();
  const ops=await (await response).json();
  await page.getByRole('region',{name:'Состояние подготовки документов'}).waitFor();
  if(ops.queue.status!=='ok'||ops.queue.consumers<1)throw new Error('Document consumer is unavailable');
  await page.screenshot({path:EVIDENCE_DIR+'/validation-admin-processing.png'});
  const [refreshed]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/shop/api/admin/ops')),page.getByRole('button',{name:/Обновить состояние/}).click()]);
  if(refreshed.status()!==200)throw new Error('Refresh failed: '+refreshed.status()+' '+await refreshed.text());
  await page.getByRole('region',{name:'Состояние подготовки документов'}).waitFor();
  await page.setViewportSize({width:390,height:844});
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw new Error('Mobile diagnostics overflow');
  await page.screenshot({path:EVIDENCE_DIR+'/validation-mobile-processing.png'});
  await page.getByRole('button',{name:'Выйти',exact:true}).click();
  if(errors.length)throw new Error(errors.join('; '));
  return {status:'passed',queueAvailable:true,documentConsumers:ops.queue.consumers,delayedDocuments:ops.processing.delayed,refreshWorks:true,mobileOverflow:false,pageErrors:errors};
}
