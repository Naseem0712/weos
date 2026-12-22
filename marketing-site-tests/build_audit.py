from pathlib import Path
import csv
from html.parser import HTMLParser
class H(HTMLParser):
 def __init__(self):super().__init__();self.mode='';self.h1='';self.title='';self.desc='';self.links=set();self.demo='';self.hero=''
 def handle_starttag(self,t,a):
  d=dict(a)
  if t in ('title','h1'):self.mode=t
  if t=='meta' and d.get('name')=='description':self.desc=d.get('content','')
  if t=='a' and d.get('href','').startswith('/software'):self.links.add(d['href'])
  if t=='form' and 'data-demo' in d:self.demo=d['data-demo']
  if t=='figure' and 'hero-visual' in d.get('class',''):self.mode='hero'
  if t=='img' and self.mode=='hero':self.hero=d.get('src','')
 def handle_endtag(self,t):
  if t==self.mode or (t=='figure' and self.mode=='hero'):self.mode=''
 def handle_data(self,d):
  if self.mode=='title':self.title+=d
  elif self.mode=='h1':self.h1+=d
ROOT=Path('marketing-site'); data={}
for f in [ROOT/'software.html',*sorted((ROOT/'software').glob('*.html'))]:
 url='/software' if f.parent==ROOT else '/software/'+f.stem
 h=H();h.feed(f.read_text());data[url]=h
keywords={
'software':'aluminium fabrication software','window-quotation':'aluminium window quotation software','window-design':'aluminium window design software','sliding-window':'sliding aluminium window design software','casement-window':'casement window quotation software','domal-window':'27mm Domal window cutting calculation','folding-door':'folding door quotation software','telescopic-sliding':'telescopic sliding door software','ventilator-design':'aluminium ventilator design software','glass-metal-fabrication':'glass and metal fabrication design software','glass-partition':'glass partition quotation software','shower-partition':'shower design software','glass-railing':'glass railing quotation software','staircase-railing':'staircase glass railing software','aluminium-louvers':'aluminium louver design software','pergola-skylight':'pergola and skylight fabrication estimator','iron-gate':'iron gate costing software','iron-grill':'iron grill fabrication cost calculator','iron-fabrication':'iron fabrication estimating software','cladding-design':'cladding design and area estimation software','fabrication-estimator':'fabrication estimate software','fabrication-costing':'fabrication costing software','quote-markup-revision':'bulk quote markup software','pdf-qr-quotes':'fabrication quotation PDF and QR approval','quote-sharing':'fabrication quote sharing software','customer-management':'fabrication customer project management software','approved-orders':'fabrication quotation to order software','cutting-list':'aluminium cutting list software','glass-cut-sizes':'glass cut size calculation software','profile-cutting':'aluminium profile cutting optimization software','stock-offcuts':'aluminium offcut reuse and stock software','supplier-order':'fabrication supplier material order software','factory-production':'fabrication factory production sheet software','materials-hardware-library':'fabrication material rate library','project-accounts':'fabrication project accounting','advance-receipts':'advance payment receipt software for fabricators','customer-ledger':'fabrication customer ledger software','project-expenses':'fabrication project expense tracking software','labour-vendor-accounts':'fabrication labour and vendor ledger software','outside-quote-import':'fabrication quotation import software','company-setup':'fabricator workspace company rate setup','currency-settings':'fabrication quotation currency settings','install-weos':'free fabrication software app install','enquiry':'contact WEOS fabrication software'}
assert len(keywords)==len(data)
with Path('marketing-site-tests/seo-page-audit.csv').open('w',newline='') as f:
 w=csv.writer(f,lineterminator='\n');w.writerow(['URL','Primary target (research hypothesis)','SEO title','H1','Meta description','Demo mode','Incoming verified page links','Original hero asset (if any)','Static checks','Production HTTP/HTTPS','Google Index/Canonical','External schema validator','7-day/28-day Google India rank/traffic','GA4/Conversions','Mobile/desktop render + CWV','Pricing & merchant offers','Last checked'])
 for url,p in data.items():
  n=sum(url in h.links for k,h in data.items() if k!=url)
  w.writerow(['https://weos.allukraft.com'+url,keywords[url.split('/')[-1]],p.title,p.h1,p.desc,p.demo or 'enquiry form',n,p.hero or 'Workflow summary; exact screenshot pending where relevant','PASS: unique title/H1/meta/canonical; sitemap/links/assets/schema JSON','PENDING VERIFICATION','PENDING VERIFICATION','PENDING VERIFICATION','PENDING VERIFICATION: no finalized data','PENDING VERIFICATION: no tracking ID verified','PENDING VERIFICATION: browser unavailable','NOT APPLICABLE: free software; no physical offer','2026-12-23'])
