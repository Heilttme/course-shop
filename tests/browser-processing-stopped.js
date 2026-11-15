async (page) => {
  if(typeof TEST_ADMIN!=='object')throw new Error('Use a disposable administrator fixture');
  await page.goto('https://15073.koara.live/shop/');
  await page.locator('.header').getByRole('button',{name:'Личный кабинет'}).click();
  await page.getByLabel('Email',{exact:true}).fill(TEST_ADMIN.email);
  await page.getByLabel(/^Пароль/).fill(TEST_ADMIN.password);
  await page.getByRole('button',{name:/^Войти/}).click();
  await page.getByRole('heading',{name:'Рабочий стол',exact:true}).waitFor();
  const response=page.waitForResponse(r=>r.url().endsWith('/shop/api/admin/ops')&&r.status()===200);
  await page.getByRole('button',{name:'Состояние обработки',exact:true}).click();
  const ops=await(await response).json();
  await page.getByRole('heading',{name:'Подготовка PDF приостановлена',exact:true}).waitFor();
  if(ops.queue.status!=='ok'||ops.queue.consumers!==0)throw new Error('Test requires a real stopped consumer and available broker');
  await page.screenshot({path:EVIDENCE_DIR+'/validation-worker-stopped.png'});
  await page.getByRole('button',{name:'Выйти',exact:true}).click();
  return {status:'passed',brokerAvailable:true,consumerCount:0,pausedWarningVisible:true};
}
