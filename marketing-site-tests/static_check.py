from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urlparse
import json, xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]/'marketing-site'
BASE='https://weos.allukraft.com'
class Page(HTMLParser):
 def __init__(self):super().__init__();self.tags=[];self.attrs=[];self.text=[];self.title='';self.schema='';self.state=''
 def handle_starttag(self,tag,attrs):
  a=dict(attrs);self.tags.append(tag);self.attrs.append((tag,a))
  if tag=='title':self.state='title'
  if tag=='script' and a.get('type')=='application/ld+json':self.state='schema'
 def handle_data(self,data):
  if self.state=='title':self.title+=data
  elif self.state=='schema':self.schema+=data
 def handle_endtag(self,tag):
  if tag in ('title','script'):self.state=''
 def find(self,t,**a):return [attrs for tag,attrs in self.attrs if t==tag and all(attrs.get(k)==v for k,v in a.items())]
paths={'/software':ROOT/'software.html'}
paths.update({'/software/'+f.stem:f for f in (ROOT/'software').glob('*.html')})
titles=set();descs=set();inlinks={k:0 for k in paths}
for route,f in paths.items():
 p=Page();p.feed(f.read_text())
 assert p.tags.count('h1')==1,route
 assert p.title not in titles and p.title; titles.add(p.title)
 desc=p.find('meta',name='description')[0]['content'];assert desc not in descs;descs.add(desc)
 assert p.find('link',rel='canonical')[0]['href']==BASE+route
 assert not p.find('meta',name='robots')
 assert p.find('a',href=BASE+'/signup') and p.find('a',href=BASE+'/login')
 assert 'Free to use' in f.read_text()
 assert not ('WoodenMax' in f.read_text() or 'AlluKraft' in f.read_text()),route
 assert p.find('form',**{'data-enquiry':None})
 assert all(p.find('input',name=k) for k in ('name','email','phone','city','country','consent'))
 assert p.find('textarea',name='message') and p.find('select',name='purpose')
 if route!='/software/enquiry':assert p.find('button',**{'data-install':None}) and p.find('form')
 for href in set(a['href'] for a in p.find('a') if 'href' in a):
  if href.startswith('/software/assets/'):assert (ROOT/href.lstrip('/')).is_file(),href
  elif href.startswith('/'):assert href in paths,href
  if href in inlinks and href!=route:inlinks[href]+=1
 for tag,a in p.attrs:
  if tag in ('img','video','source','script','link'):
   for key in ('src','poster','href'):
    value=a.get(key,'')
    if value.startswith('/software/assets/'):assert (ROOT/value.lstrip('/')).is_file(),value
  if tag=='img':assert 'alt' in a,route
 js=json.loads(p.schema);assert js['@graph'][0]['url']==BASE+route
 assert all(x.get('@type') not in ('Offer','AggregateRating','Product','Review') for x in js['@graph'])
 print('PASS',route)
assert all(x>=2 for x in inlinks.values()),inlinks
ns={'s':'http://www.sitemaps.org/schemas/sitemap/0.9'}
assert {x.text for x in ET.parse(ROOT/'sitemap.xml').getroot().findall('s:url/s:loc',ns)}=={BASE+k for k in paths}
print(f'PASS {len(paths)} route files, metadata, schema JSON, links, images and sitemap;',inlinks)
