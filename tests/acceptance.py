"""End-to-end HTTP acceptance against the real deployed stack."""
import http.cookiejar
import json
import os
import pathlib
import secrets
import ssl
import time
import unittest
import urllib.error
import urllib.request
import uuid

BASE=os.environ.get('SHOP_BASE','https://15073.koara.live/shop')
ORIGIN=BASE.split('/shop')[0]
ROOT=pathlib.Path(os.environ.get('QUIET_DESK_ROOT','/opt/quiet-desk'))
ENV_FILE=pathlib.Path(os.environ.get('QUIET_DESK_ENV_FILE',ROOT/'.env'))


class Client:
 def __init__(self):
  self.jar=http.cookiejar.CookieJar()
  handlers=[urllib.request.HTTPCookieProcessor(self.jar)]
  if os.environ.get('SHOP_CA'):
   handlers.append(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=os.environ['SHOP_CA'])))
  self.opener=urllib.request.build_opener(*handlers)
 def call(self,method,path,body=None,expected=200,csrf=True):
  time.sleep(.25)
  headers={'Content-Type':'application/json','Origin':ORIGIN}
  if csrf:headers['X-Shop-Request']='1'
  req=urllib.request.Request(BASE+'/api'+path,data=json.dumps(body).encode() if body is not None else None,method=method,headers=headers)
  for attempt in range(2):
   try:r=self.opener.open(req,timeout=15)
   except urllib.error.HTTPError as e:r=e
   if r.status!=429 or expected==429 or not os.environ.get('SHOP_CA') or attempt:
    break
   delay=r.headers.get('Retry-After','')
   if not delay.isdigit() or not 1<=int(delay)<=60:
    break
   r.close()
   time.sleep(int(delay)+0.1)
  payload=r.read()
  assert r.status==expected,(method,path,r.status,payload[:200])
  if 'application/json' in r.headers.get('Content-Type',''):return json.loads(payload),r.headers
  return payload,r.headers


class Acceptance(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.admin=Client();cls.a=Client();cls.b=Client()
  cfg=dict(l.split('=',1) for l in ENV_FILE.read_text().splitlines() if '=' in l)
  cls.admin.call('POST','/auth/login',{'email':cfg['ADMIN_EMAIL'],'password':cfg['ADMIN_PASSWORD']})
  cls.users=[]
  for c in [cls.a,cls.b]:
   email='qa-'+secrets.token_hex(6)+'@example.test';password=secrets.token_urlsafe(18)
   user,headers=c.call('POST','/auth/register',{'name':'Проверка магазина','email':email,'password':password},201)
   cls.users.append((email,password,user))
  cls.products=cls.a.call('GET','/products')[0]
 def test_01_health_and_hello(self):
  self.assertEqual(self.a.call('GET','/health')[0]['status'],'ok')
 def test_02_cookie_security(self):
  c=Client();_,h=c.call('POST','/auth/login',{'email':self.users[0][0],'password':self.users[0][1]})
  cookie=h.get('Set-Cookie');self.assertIn('HttpOnly',cookie);self.assertIn('Secure',cookie);self.assertIn('SameSite=strict',cookie);self.assertIn('Path=/shop',cookie)
 def test_03_auth_and_permissions(self):
  Client().call('GET','/orders',expected=401)
  self.a.call('GET','/admin/orders',expected=403)
  self.a.call('GET','/admin/ops',expected=403)
  self.a.call('POST','/auth/login',{'email':self.users[0][0],'password':'wrong-password'},expected=401)
  self.a.call('POST','/auth/register',{'email':self.users[0][0],'password':'another-password','name':'Другой'},expected=409)
 def test_04_csrf_and_validation(self):
  self.a.call('POST','/orders',{},expected=403,csrf=False)
  self.a.call('POST','/orders',{},expected=422)
  self.a.call('POST','/auth/register',{'email':'wrong','password':'short','name':'x'},expected=422)
 def test_05_catalog_cache(self):
  a,h=self.a.call('GET','/products');b,k=self.a.call('GET','/products')
  self.assertGreaterEqual(len(a),6);self.assertEqual(a,b);self.assertEqual(k.get('X-Catalog-Cache'),'HIT')
 def test_06_product_crud_and_cache_invalidation(self):
  p={'name':'QA временный товар','description':'Создан автоматической проверкой CRUD','category':'Бумага','price_cents':12345,'art':'planner','color':'#b4c6b5'}
  self.a.call('POST','/admin/products',p,expected=403)
  row,_=self.admin.call('POST','/admin/products',p,201)
  try:
   items,h=self.a.call('GET','/products');self.assertTrue(any(i['id']==row['id'] for i in items))
   p['price_cents']=23456
   edited,_=self.admin.call('PUT','/admin/products/'+str(row['id']),p);self.assertEqual(edited['price_cents'],23456)
   items,_=self.a.call('GET','/products');self.assertEqual(next(i for i in items if i['id']==row['id'])['price_cents'],23456)
  finally:self.admin.call('DELETE','/admin/products/'+str(row['id']))
  items,_=self.a.call('GET','/products');self.assertFalse(any(i['id']==row['id'] for i in items))
 def test_07_order_snapshot_idempotency_and_pdf(self):
  p=self.products[0]
  body={'recipient':'Иван Проверочный','contact':self.users[0][0],'note':'<test> & тест кириллицы','idempotency_key':str(uuid.uuid4()),'items':[{'product_id':p['id'],'quantity':2,'price_cents':1}],'total_cents':1}
  order,_=self.a.call('POST','/orders',body,201)
  second,_=self.a.call('POST','/orders',body,201)
  self.assertEqual(order['id'],second['id']);self.assertEqual(order['total_cents'],p['price_cents']*2)
  self.b.call('GET','/orders/'+order['id'],expected=404)
  self.b.call('GET','/orders/'+order['id']+'/document',expected=404)
  Client().call('GET','/orders/'+order['id']+'/document',expected=401)
  end=time.monotonic()+40
  while time.monotonic()<end:
   row,_=self.a.call('GET','/orders/'+order['id'])
   if row['status']=='document_ready':break
   time.sleep(1)
  self.assertEqual(row['status'],'document_ready')
  pdf,h=self.a.call('GET','/orders/'+order['id']+'/document');self.assertTrue(pdf.startswith(b'%PDF-'));self.assertGreater(len(pdf),5000);self.assertIn('attachment',h.get('Content-Disposition'))
  (ROOT/'evidence/sample-order.pdf').write_bytes(pdf)
  self.assertEqual(row['items'][0]['name'],p['name'])
 def test_08_order_invalid_and_unavailable_items(self):
  body={'recipient':'QA tester','contact':'qa@example.test','idempotency_key':str(uuid.uuid4()),'items':[{'product_id':99999999,'quantity':1}]}
  self.a.call('POST','/orders',body,expected=409)
  body['items']=[{'product_id':self.products[0]['id'],'quantity':0}]
  self.a.call('POST','/orders',body,expected=422)
  body['items']=[{'product_id':self.products[0]['id'],'quantity':1}]*2
  self.a.call('POST','/orders',body,expected=422)
 def test_09_logout_invalidates_session(self):
  c=Client();c.call('POST','/auth/login',{'email':self.users[1][0],'password':self.users[1][1]});c.call('POST','/auth/logout');c.call('GET','/me',expected=401)
 def test_10_security_headers(self):
  r=self.a.opener.open(BASE+'/',timeout=10)
  self.assertIn("frame-ancestors 'none'",r.headers.get('Content-Security-Policy',''));self.assertEqual(r.headers.get('X-Frame-Options'),'DENY')

if __name__=='__main__':unittest.main(verbosity=2)
