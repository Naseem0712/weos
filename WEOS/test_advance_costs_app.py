"""Synthetic application-level acceptance test; no external or production data."""
from copy import deepcopy
from uuid import uuid4
from unittest.mock import patch
from contextlib import ExitStack
from fastapi.testclient import TestClient
from WEOS.api.server import app
A,B='22BBBBB0000B1Z5','22CCCCC0000C1Z5'
def job(g,pid,qid,value,status='approved'):
  return {'companyGst':g,'projectId':pid,'name':'Fixture '+pid,'customer':'Fixture Buyer',
          'quotationId':qid,'status':status,'version':1,'currency':'INR','grandTotal':value,'totalGrand':value,
          'totalTaxable':value,'totalGst':0,'orderTerms':{'approvedAmount':value,'includedGst':0}}
docs={'Job-A':job(A,'Job-A','QT-1',185000),'Job-B':job(A,'Job-B','QT-2',100000),
      'Job-C':job(B,'Job-C','QT-3',50000),'Job-D':job(A,'Job-D','QT-4',80000,'draft')}
def load_doc(pid):
  if pid not in docs: raise FileNotFoundError(pid)
  return deepcopy(docs[pid])
def mk(kind, amount=None, **details):
  return dict(requestId=str(uuid4()),date='2026-12-20',kind=kind,**({} if amount is None else {'amount':amount}),**details)
def suite(client):
  a={'X-WEOS-Session':'owner-a'}
  b={'X-WEOS-Session':'owner-b'}
  def write(pid,data,headers=a,qid=None):
    return client.post('/api/projects/'+pid+'/advance-costs',headers=headers,json={'quoteId':qid or docs[pid]['quotationId'],**data})
  def read(pid,headers=a,qid=None):
    return client.get('/api/projects/'+pid+'/advance-costs',params={'quoteId':qid or docs[pid]['quotationId']},headers=headers)
  def yes(r):
    assert r.is_success,(r.status_code,r.text)
    return r.json()
  def post(pid,data):
    return yes(write(pid,data))
  accounts_url='/api/advance-costs/labour-accounts'
  assert client.get(accounts_url).status_code in (401,403)
  worker_request=dict(requestId=str(uuid4()),name='Fixture Worker',phone='9876500099',note='Internal')
  def create_worker(request, headers=a):
    body=yes(client.post(accounts_url, headers=headers, json=request))
    return body.get('account',body)
  worker_id=create_worker(worker_request)['id']
  assert create_worker(worker_request)['id']==worker_id
  assert client.post(accounts_url,headers=a,json=dict(worker_request,note='Changed retry')).status_code in (400,409)
  same_name_id=create_worker(dict(worker_request,requestId=str(uuid4()),phone='9876500098'))['id']
  foreign_id=create_worker(dict(worker_request,requestId=str(uuid4())),headers=b)['id']
  assert len({worker_id,same_name_id,foreign_id})==3
  assert {x['id'] for x in yes(client.get(accounts_url,headers=a))['accounts']}=={worker_id,same_name_id}
  assert {x['id'] for x in yes(client.get(accounts_url,headers=b))['accounts']}=={foreign_id}
  assert read('Job-A',headers={}).status_code in (401,403)
  assert read('Job-A',headers=b).status_code in (403,404)
  assert read('Job-A',qid='QT-2').status_code in (400,409)
  assert write('Job-A',mk('expense',100,category='glass',name='Forbidden'),headers=b).status_code in (403,404)
  costs=mk('expense',items=[{'category':'profiles','name':'Aluminium profiles','amount':30000},{'category':'hardware','name':'Butterfly hinges','amount':20000}],name='Supplier bill')
  post('Job-A',costs)
  post('Job-A',costs)
  assert len(yes(read('Job-A'))['entries'])==1
  assert write('Job-A',dict(costs,name='Changed retry')).status_code in (400,409)
  assert write('Job-A',mk('labour-deal',15000,worker='Fixture Worker',scope='supply')).status_code in (400,409,422)
  assert write('Job-A',mk('labour-deal',15000,workerId=foreign_id,scope='supply')).status_code in (400,404,409)
  agreement=post('Job-A',mk('labour-deal',workerId=worker_id,name='Supply work',area=100,rate=150,scope='supply',installer='Customer'))
  first=next(x for x in agreement['entries'] if x['kind']=='labour-deal')
  assert first['workerId']==worker_id
  assert write('Job-B',mk('labour-payment',2000,paymentStage='advance',dealId=first['id'])).status_code in (400,404,409)
  assert write('Job-A',mk('labour-payment',2000,paymentStage='advance',workerId=same_name_id,dealId=first['id'])).status_code in (400,404,409)
  assert write('Job-A',mk('labour-payment',2000,dealId=first['id'])).status_code in (400,409,422)
  part=mk('labour-payment',2000,workerId=worker_id,paymentStage='advance',dealId=first['id'])
  post('Job-A',part)
  post('Job-A',part) # idempotent retry
  post('Job-A',mk('labour-payment',2000,workerId=worker_id,paymentStage='running',dealId=first['id']))
  post('Job-A',mk('labour-payment',1000,workerId=worker_id,paymentStage='final',dealId=first['id']))
  assert {x.get('paymentStage') for x in yes(read('Job-A'))['entries'] if x['kind']=='labour-payment'}=={'advance','running','final'}
  assert write('Job-B',mk('labour-handover',dealId=first['id'],workerId=worker_id)).status_code in (400,404,409)
  assert write('Job-A',mk('labour-handover',dealId=first['id'],workerId=same_name_id)).status_code in (400,404,409)
  handover=mk('labour-handover',dealId=first['id'],workerId=worker_id)
  post('Job-A',handover)
  post('Job-A',handover)
  assert len([e for e in yes(read('Job-A'))['entries'] if e['kind']=='labour-handover'])==1
  post('Job-A',mk('extra-income',10000,name='Additional revenue'))
  post('Job-A',mk('revenue-deduction',5000,name='Discount after order'))
  post('Job-A',mk('overhead',5000,name='Overhead'))
  quote= yes(read('Job-A'))
  assert (quote['revenue'],quote['labourCommitted'],quote['labourPaid'],quote['totalCost'],quote['profit'])==(190000,15000,5000,70000,120000),quote
  assert abs(quote['margin']-63.16)<=0.01,quote
  post('Job-B',mk('labour-deal',8000,workerId=worker_id,name='Installation',scope='installation'))
  post('Job-B',mk('labour-deal',2100,workerId=same_name_id,name='Paintwork',scope='supply'))
  workers=yes(client.get('/api/advance-costs/workers',headers=a))['workers']
  worker=next(x for x in workers if x.get('workerId')==worker_id)
  other_worker=next(x for x in workers if x.get('workerId')==same_name_id)
  assert (other_worker['agreed'],other_worker['paid'],other_worker['balance'])==(2100,0,2100),other_worker
  assert (worker['agreed'],worker['paid'],worker['balance'])==(23000,5000,18000),worker
  assert len(worker['projects'])==2
  first_project=next(p for p in worker['projects'] if p['quoteId']=='QT-1')
  assert {p['paymentStage'] for p in first_project.get('paymentHistory',[])}=={'advance','running','final'}
  assert first_project['due']==10000  # A partial Final entry is still only a partial payment.
  assert first_project['handedOverDue']==10000
  assert worker['handedOverDue']==10000  # Job B's unpaid continuing work is not handed over yet.
  assert worker['totalAdvance']==2000
  role=next(r for r in first_project['roles'] if r['id']==first['id'])
  assert (role['area'],role['rate'],role['agreed'],role['handoverDate'])==(100,150,15000,'2026-12-20')
  assert not next(p for p in worker['projects'] if p['quoteId']=='QT-2').get('paymentHistory')
  from WEOS.api.labour_portal import _public_data
  worker_view=_public_data({'company':A,'worker':worker_id},{'name':'Fixture Worker'})['ledgers'][0]
  assert worker_view['agreed']==23000 and worker_view['paidByStage']['advance']==2000
  assert worker_view['handedOverDue']==10000 and len(worker_view['projects'])==2
  shown=next(p for p in worker_view['projects'] if p['quote']=='QT-1')['agreements'][0]
  assert (shown['area'],shown['rate'],shown['agreed'],shown['handoverDate'])==(100,150,15000,'2026-12-20')
  assert 'customer' not in shown and 'name' not in shown
  assert not yes(client.get('/api/advance-costs/workers',headers=b))['workers']
  assert yes(read('Job-D'))['profit'] is None
  assert (docs['Job-A']['grandTotal'], docs['Job-B']['grandTotal'])==(185000,100000)
  print('PASS: worker account identity, multi-project assignment, staged payments, due, expenses, profit, and tenant separation.')

if __name__=='__main__':
  import sys
  from WEOS.factory import advance_costs as costs
  store={}
  def get(key,**kwargs): return deepcopy(store.get(key))
  def edit(key,kind,callback,**kwargs):
    result=callback(deepcopy(store.get(key)),None)
    store[key]=deepcopy(result)
    return deepcopy(result)
  def list_rows(*,kind=None,prefix=None,**kwargs):
    return [{'key':k,'kind':kind,'payload':deepcopy(v)} for k,v in store.items() if not prefix or k.startswith(prefix)]
  def auth(t): return {'owner-a':A,'owner-b':B}.get(t)
  with ExitStack() as st:
    st.enter_context(patch('WEOS.factory.company_store.gst_for_session_token',side_effect=auth))
    st.enter_context(patch('WEOS.factory.project_store.load_project',side_effect=load_doc))
    st.enter_context(patch('WEOS.api.server.load_project',side_effect=load_doc))
    st.enter_context(patch('WEOS.factory.order_account.additions',return_value=[]))
    for mod in ('WEOS.db.durable_store',costs.__name__):
      target=sys.modules[mod]
      for name,value in [('get_json',get),('mutate_json',edit),('list_payloads',list_rows)]:
        if hasattr(target,name): st.enter_context(patch.object(target,name,side_effect=value))
    st.enter_context(patch.object(costs,'tenant_workers',side_effect=lambda company:costs.summarize_workers(company,store.values())))
    suite(TestClient(app,base_url='https://testserver'))
