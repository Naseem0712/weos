import threading
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from playwright.sync_api import sync_playwright
from html.parser import HTMLParser
from urllib.parse import urlparse
import xml.etree.ElementTree as ET
import json
base=Path.cwd()/'marketing-site'
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*a,**k):super().__init__(*a,directory=str(base),**k)
 def translate_path(self,path):
  p=urlparse(path).path
  if p=='/':p='/software'
  f=Path(super().translate_path(p))
  if not f.is_file() and f.with_suffix('.html').is_file():return str(f.with_suffix('.html'))
  return str(f)
 def log_message(self,*a):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
threading.Thread(target=server.serve_forever,daemon=True).start()
origin='http://127.0.0.1:'+str(server.server_port)
paths=['/software']+['/software/'+f.stem for f in sorted((base/'software').glob('*.html'))]
errors=[]; titles=set(); descriptions=set(); linkcount={p:0 for p in paths}
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path=__import__('os').environ.get('CHROMIUM_PATH'),args=['--no-sandbox'],headless=True)
 for viewport in [{'width':390,'height':844},{'width':1440,'height':1000}]:
  page=browser.new_page(viewport=viewport)
  page.on('pageerror',lambda e:errors.append(str(e)))
  page.route('https://weos.allukraft.com/static/cutlist.webmanifest',lambda route:route.fulfill(status=200,body=(Path.cwd()/'WEOS/website/cutlist.webmanifest').read_text(),content_type='application/manifest+json'))
  for path in paths:
   response=page.goto(origin+path,wait_until='networkidle');assert response.status==200, path
   assert page.locator('h1').count()==1,path
   title=page.title();desc=page.locator('meta[name=description]').get_attribute('content')
   assert page.locator('link[rel=canonical]').get_attribute('href')=='https://weos.allukraft.com'+path
   assert not page.locator('meta[name=robots]').count()
   if viewport['width']==390:
    assert title not in titles and desc not in descriptions,path
    titles.add(title);descriptions.add(desc)
    for href in set(page.locator('a[href]').evaluate_all('a => a.map(x=>x.getAttribute("href"))')):
     if href in linkcount and href!=path:linkcount[href]+=1
   assert page.locator('a[href="https://weos.allukraft.com/signup"]').count()>=1
   assert page.locator('a[href="https://weos.allukraft.com/login"]').count()>=1
   # scroll to load all lazy imagery
   page.evaluate('window.scrollTo(0,document.body.scrollHeight)')
   page.wait_for_timeout(120)
   assert page.evaluate('Array.from(document.images).every(i=>i.complete && i.naturalWidth>0)'),path
   assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1'), (path,viewport)
   data=json.loads(page.locator('script[type="application/ld+json"]').text_content())
   assert data['@graph'][0]['url']=='https://weos.allukraft.com'+path
   # Try every interactive example.
   form=page.locator('form[data-demo]');mode=form.get_attribute('data-demo') if form.count() else 'enquiry'
   cases={'cost':('markup','65','sale','₹21,450'),'design':('width','1000','size','1,000 × 2,100 mm'),'cut':('length','3000','per','1 piece'),'stock':('need','2000','decision','New stock'),'ledger':('advance','50000','balance','₹1,80,000'),'qr':('advance','70000','balance','₹30,000')}
   if mode in cases:
    field,val,result,expect=cases[mode]
    form.locator(f'[name="{field}"]').fill(val)
    assert form.locator(f'[data-output="{result}"]').text_content()==expect,(path,form.locator(f'[data-output="{result}"]').text_content())
   elif mode=='setup':
    form.locator('[name=currency]').select_option('USD')
    assert form.locator('[data-output=money]').text_content()=='$1,000.00'
   if mode!='enquiry':
    page.locator('[data-install]').first.click()
    assert page.locator('#install-help').get_attribute('open') is not None
   assert page.locator('form[data-enquiry]').count()==1
   assert page.locator('[data-enquiry-preview]').is_visible()
   assert page.locator('form[data-enquiry] button[type=submit]').is_disabled()
   if path=='/software':
    page.goto(origin+path,wait_until='networkidle');page.screenshot(path='/workspace/shared/WEOS-marketing-'+str(viewport['width'])+'.png',full_page=True)
   print('PASS',viewport['width'],path,mode,flush=True)
  page.close()
 browser.close()
assert not errors,errors
assert all(n>=2 for n in linkcount.values()),linkcount
root=ET.parse(base/'sitemap.xml').getroot()
ns={'s':'http://www.sitemaps.org/schemas/sitemap/0.9'}
assert {x.text for x in root.findall('s:url/s:loc',ns)}=={'https://weos.allukraft.com'+p for p in paths}
print('PASS internal inlinks',linkcount)
print('PASS sitemap, all canonical URLs, unique titles/descriptions, interactive demos, image rendering, no horizontal overflow, install fallback')
