"""Compare all 18 legacy commands with the frozen pre-frame-batch base.

Run from the repository root with the official SDK virtualenv interpreter.
This verification tool (not a unit test) needs g++, git, and the full base commit.
Only disposable native fixtures are started: never the tracker or real config.
All archive, compiler, host and adapter scratch belongs to temporary contexts.
Promoted from the prepared differential (SHA-256
ea4a7a4082ecad5861546fa37404082021f976f7ca7b8ec73412f01e2cc023d6).
"""

import argparse, asyncio, contextlib, io, json, os, pathlib, re, select, shutil, socket, subprocess, sys, tarfile, tempfile, traceback
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
ROOT=pathlib.Path.cwd(); BASE='394294934bec666d15c885ca6f05e18163ac261a'; TOKEN='a1'*32
sys.path.insert(0,str(ROOT/'tools'))
from dnft_mcp_cell import CELL_GUIDE
GUIDE_POINTER='Noise and Triangle value rules are listed at the end.\n'
NOISE_POINTER='atomic note {note,octave} or noise 0..15, instrument'
NOISE_FIELD={'maximum':15,'minimum':0,'title':'Noise','type':'integer'}
ADDITIVE_VERBS={'frame_context','edit_frames','render_wav','render_status'}
ADDITIVE_TOOLS={'dnft_frame_context','dnft_edit_frames','dnft_media_jobs','dnft_oscilloscope_start',
                'dnft_oscilloscope_status','dnft_audio_analysis_start','dnft_audio_analysis_status',
                'dnft_audio_analysis_report','dnft_render_wav','dnft_render_status','dnft_open'}
sys.dont_write_bytecode = True
sys.path.insert(0,str(ROOT/'tools'))
import dnft_mcp_inspection as inspection
commands={'ping':[], 'status':[], **{cmd:[0]*len(fields) for cmd,fields in inspection.OPERATIONS.items()},'edit_context':[0]*4}
tools={'dnft_ping':{},'dnft_status':{},**{name:{k:0 for k,_ in inspection.OPERATIONS[cmd]} for name,cmd in inspection.TOOL_OPERATIONS.items()},'dnft_edit_context':dict(track=0,channel=0,pattern=0,row=0)}
def run(args, **kw):
 # Only fresh compilation gets 90 seconds; git and other subprocess bounds stay put.
 timeout = 90 if args[0] == 'g++' else 20
 print(f"Running {args[0]} (timeout {timeout}s)", flush=True)
 try:
  p = subprocess.run(args, capture_output=True, timeout=timeout, **kw)
 except subprocess.TimeoutExpired as exc:
  emit_streams(exc.stdout, exc.stderr)
  raise
 emit_streams(p.stdout if args[0] == 'g++' or p.returncode else b'', p.stderr)
 if p.returncode:
  raise RuntimeError(f"{args[0]} exited {p.returncode}")
 return p.stdout


def run_probe(args, **kw):
 try:
  return subprocess.run(args, **kw)
 except subprocess.TimeoutExpired as exc:
  emit_streams(exc.stdout, exc.stderr)
  raise


def emit_streams(stdout, stderr):
 for stream, payload in ((sys.stdout, stdout), (sys.stderr, stderr)):
  if payload:
   stream.write(payload.decode('utf-8', errors='backslashreplace') if isinstance(payload, bytes) else payload)
   stream.flush()


@contextlib.contextmanager
def adapter_errors(label):
 with tempfile.TemporaryFile(mode='w+') as errors:
  try:
   yield errors
  finally:
   failing = sys.exc_info()[0] is not None
   errors.seek(0)
   diagnostic = errors.read()
   emit_streams('', diagnostic)
   if not failing:
    assert diagnostic == '', f'{label} adapter stderr not empty'


def finish_host(proc):
 # Do not mask the original capture failure with a teardown assertion.
 failing = sys.exc_info()[0] is not None
 if proc.poll() is None:
  proc.terminate()
 try:
  stdout, stderr = proc.communicate(timeout=3)
 except subprocess.TimeoutExpired:
  proc.kill()
  stdout, stderr = proc.communicate(timeout=3)
  emit_streams(stdout, stderr)
  raise
 emit_streams(stdout, stderr)
 if not failing:
  assert stdout == '' and stderr == '', (stdout, stderr)
  assert proc.returncode == 0, proc.returncode
 else:
  print(f'Fixture teardown exit: {proc.returncode}', file=sys.stderr, flush=True)

def normalize(x):
 if isinstance(x,dict): return {k:('IDENTITY' if k=='document_id' else normalize(v)) for k,v in x.items()}
 if isinstance(x,list): return [normalize(v) for v in x]
 return x

async def capture(tree, out):
 action=out/'Action.cpp';action.write_text((tree/'Source/Action.cpp').read_text().replace('#include "stdafx.h"',''))
 host=out/'host'
 run(['g++','-std=c++17','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-ISource','Source/LocalAgentBridge.cpp','Source/LocalAgentEdit.cpp',str(action),'tests/local_bridge_edit_host.cpp','-o',str(host)],cwd=tree)
 with socket.socket() as reserve: reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
 env={k:v for k,v in os.environ.items() if not k.upper().startswith('DNFT_BRIDGE_')};env.update(DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=TOKEN,DNFT_BRIDGE_ALLOW_WRITE='1')
 proc=subprocess.Popen([str(host)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 tcp=[];probes=[];calls=[]
 def exchange(command):
  with socket.create_connection(('127.0.0.1',port),timeout=3) as sock:
   sock.sendall((TOKEN+'\t'+command+'\n').encode());raw=b''
   while True:
    chunk=sock.recv(2049)
    if not chunk:break
    raw+=chunk
    if raw.endswith(b'\n'):break
  return json.loads(raw)
 try:
  assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline()=='ready\n'
  ctx=exchange('edit_context 0 0 0 0');identity=ctx['document_id'];before=ctx['cell']
  localcmds=dict(commands,set_pitch=[0,0,0,0,identity,before,1,3],set_cell=[0,0,0,0,identity,before,'003','0103'+'00'*10])
  for cmd,args in localcmds.items():
   for suffix in ('',' edit_frames'):
    text=' '.join(map(str,[cmd,*args]))+suffix
    tcp.append((cmd,suffix,normalize(exchange(text))))
   p=run_probe([sys.executable,str(tree/'tools/agent_bridge_probe.py'),cmd,*map(str,args),'edit_frames'],env=env,capture_output=True,timeout=5)
   probes.append((cmd,p.returncode,p.stdout.replace(identity.encode(),b'IDENTITY'),p.stderr.replace(identity.encode(),b'IDENTITY')))
  with adapter_errors('legacy') as errors:
   params=StdioServerParameters(command=sys.executable,args=[str(tree/'tools/dnft_mcp.py')],env=env,cwd=str(out))
   async with stdio_client(params,errlog=errors) as (read,write):
    async with ClientSession(read,write,read_timeout_seconds=8) as client:
     await client.initialize()
     listing={t.name:t.model_dump(by_alias=True) for t in (await client.list_tools()).tools}
     # Only the exact known additive tools may appear beyond the 18 legacy ones.
     added=listing.keys()&ADDITIVE_TOOLS
     assert added in (set(),ADDITIVE_TOOLS),('additive tools',sorted(added))
     for name in added: listing.pop(name)
     assert len(listing)==18,sorted(listing)
     localtools=dict(tools,dnft_set_pitch=dict(track=0,channel=0,pattern=0,row=0,document_id=identity,expected_cell=before,note=1,octave=3),dnft_set_cell=dict(track=0,channel=0,pattern=0,row=0,document_id=identity,expected_cell=before,changes={'note':{'note':1,'octave':3}}))
     assert len(localtools)==14,(len(localtools),localtools.keys())
     for name,args in localtools.items():
      for variant in (args,dict(args,edit_frames=True)):
       result=await client.call_tool(name,variant)
       obj=result.model_dump(by_alias=True)
       # The SDK serializes structured results a second time in textual content.
       for item in obj.get('content',[]):
        if item.get('type')=='text': item['text']=item['text'].replace(identity,'IDENTITY')
       calls.append((name,normalize(obj)))
  return dict(tcp=tcp,probes=probes,calls=calls,schemas=listing)
 finally:
  finish_host(proc)


async def capture_matrix(tree,out):
 resolver=out/'resolver.cpp';content=(tree/'Source/FamiTrackerTypes.cpp').read_text()
 resolver.write_text('#include "FamiTrackerTypes.h"\n'+content[content.index('effect_t GetEffectFromChar('):])
 host=out/'matrix-host'
 run(['g++','-std=c++17','-Wall','-Wextra','-Werror','-ISource','Source/LocalAgentBridge.cpp',str(resolver),'tests/frame_matrix_host.cpp','-o',str(host)],cwd=tree)
 with socket.socket() as reserve:reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
 env={k:v for k,v in os.environ.items() if not k.upper().startswith('DNFT_BRIDGE_')};env.update(DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=TOKEN)
 proc=subprocess.Popen([str(host)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 tcp=[];probes=[];calls=[]
 try:
  assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline()=='ready\n'
  for suffix in ('',' edit_frames'):
   with socket.create_connection(('127.0.0.1',port),timeout=3) as sock:
    sock.sendall((TOKEN+'\tframe_matrix 0 0 0 0 0000001'+suffix+'\n').encode());raw=b''
    while True:
     chunk=sock.recv(32769)
     if not chunk:break
     raw+=chunk
     if raw.endswith(b'\n'):break
   tcp.append(('frame_matrix',suffix,normalize(json.loads(raw))))
  p=run_probe([sys.executable,str(tree/'tools/agent_bridge_probe.py'),'frame_matrix','0','0','0','0','0000001','edit_frames'],env=env,capture_output=True,timeout=5)
  probes.append(('frame_matrix',p.returncode,p.stdout,p.stderr))
  with adapter_errors('legacy') as errors:
   params=StdioServerParameters(command=sys.executable,args=[str(tree/'tools/dnft_mcp.py')],env=env,cwd=str(out))
   async with stdio_client(params,errlog=errors) as (read,write):
    async with ClientSession(read,write,read_timeout_seconds=8) as client:
     await client.initialize()
     args=dict(track=0,frame=0,row_end=0,channels=[0],format='raw')
     for variant in (args,dict(args,edit_frames=True)):
      result=await client.call_tool('dnft_frame_matrix',variant)
      obj=result.model_dump(by_alias=True)
      for item in obj.get('content',[]):
       if item.get('type')=='text':item['text']=item['text'].replace('a'*32,'IDENTITY')
      calls.append(('dnft_frame_matrix',normalize(obj)))
  return dict(tcp=tcp,probes=probes,calls=calls)
 finally:
  finish_host(proc)


async def capture_frame_pattern(tree,out):
 host=out/'frame-pattern-host';action=out/'Action.cpp';resolver=out/'resolver.cpp'
 run(['g++','-std=c++17','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-ISource','Source/LocalAgentBridge.cpp','Source/LocalAgentEdit.cpp',str(action),str(resolver),'tests/frame_pattern_host.cpp','-o',str(host)],cwd=tree)
 with socket.socket() as reserve:reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
 env={k:v for k,v in os.environ.items() if not k.upper().startswith('DNFT_BRIDGE_')};env.update(DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=TOKEN,DNFT_BRIDGE_ALLOW_WRITE='1')
 proc=subprocess.Popen([str(host)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 tcp=[];probes=[];calls=[]
 def exchange(command):
  with socket.create_connection(('127.0.0.1',port),timeout=3) as sock:
   sock.sendall((TOKEN+'\t'+command+'\n').encode());raw=b''
   while True:
    chunk=sock.recv(2049)
    if not chunk:break
    raw+=chunk
    if raw.endswith(b'\n'):break
  return json.loads(raw)
 try:
  assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline()=='ready\n'
  identity=exchange('status')['document_id']
  for suffix in ('',' edit_frames'):
   tcp.append(('set_frame_pattern',suffix,normalize(exchange('set_frame_pattern 0 3 2 '+identity+' 5 2'+suffix))))
  p=run_probe([sys.executable,str(tree/'tools/agent_bridge_probe.py'),'set_frame_pattern','0','3','2',identity,'5','2','edit_frames'],env=env,capture_output=True,timeout=5)
  probes.append(('set_frame_pattern',p.returncode,p.stdout,p.stderr))
  with adapter_errors('legacy') as errors:
   params=StdioServerParameters(command=sys.executable,args=[str(tree/'tools/dnft_mcp.py')],env=env,cwd=str(out))
   async with stdio_client(params,errlog=errors) as (read,write):
    async with ClientSession(read,write,read_timeout_seconds=8) as client:
     await client.initialize()
     args=dict(track=0,frame=3,channel=2,document_id=identity,expected_pattern=2,pattern=5)
     for variant in (args,dict(args,edit_frames=True)):
      result=await client.call_tool('dnft_set_frame_pattern',variant)
      obj=result.model_dump(by_alias=True)
      for item in obj.get('content',[]):
       if item.get('type')=='text':item['text']=item['text'].replace(identity,'IDENTITY')
      calls.append(('dnft_set_frame_pattern',normalize(obj)))
  return dict(tcp=tcp,probes=probes,calls=calls)
 finally:
  finish_host(proc)

async def capture_insertion(tree,out):
 host=out/'frame-insertion-host';action=out/'Action.cpp';resolver=out/'resolver.cpp'
 run(['g++','-std=c++17','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-ISource','Source/LocalAgentBridge.cpp','Source/LocalAgentEdit.cpp',str(action),str(resolver),'tests/frame_insertion_host.cpp','-o',str(host)],cwd=tree)
 with socket.socket() as reserve:reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
 env={k:v for k,v in os.environ.items() if not k.upper().startswith('DNFT_BRIDGE_')};env.update(DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=TOKEN,DNFT_BRIDGE_ALLOW_WRITE='1')
 proc=subprocess.Popen([str(host)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 tcp=[];probes=[];calls=[]
 def exchange(command):
  with socket.create_connection(('127.0.0.1',port),timeout=3) as sock:
   sock.sendall((TOKEN+'\t'+command+'\n').encode());raw=b''
   while True:
    chunk=sock.recv(2049)
    if not chunk:break
    raw+=chunk
    if raw.endswith(b'\n'):break
  return json.loads(raw)
 try:
  assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline()=='ready\n'
  identity=exchange('status')['document_id']
  for suffix in ('',' edit_frames'):
   tcp.append(('insert_frame',suffix,normalize(exchange('insert_frame 0 0 '+identity+' 6 0000000000'+suffix))))
  p=run_probe([sys.executable,str(tree/'tools/agent_bridge_probe.py'),'insert_frame','0','0',identity,'7','0000000000','edit_frames'],env=env,capture_output=True,timeout=5)
  probes.append(('insert_frame',p.returncode,p.stdout,p.stderr))
  with adapter_errors('legacy') as errors:
   params=StdioServerParameters(command=sys.executable,args=[str(tree/'tools/dnft_mcp.py')],env=env,cwd=str(out))
   async with stdio_client(params,errlog=errors) as (read,write):
    async with ClientSession(read,write,read_timeout_seconds=8) as client:
     await client.initialize()
     args=dict(track=0,frame=0,document_id=identity,expected_frame_count=7,expected_patterns=[0]*5)
     for variant in (args,dict(args,edit_frames=True)):
      result=await client.call_tool('dnft_insert_frame',variant)
      obj=result.model_dump(by_alias=True)
      for item in obj.get('content',[]):
       if item.get('type')=='text':item['text']=item['text'].replace(identity,'IDENTITY')
      calls.append(('dnft_insert_frame',normalize(obj)))
  return dict(tcp=tcp,probes=probes,calls=calls)
 finally:
  finish_host(proc)

async def capture_cells(tree,out):
 host=out/'cell-batch-host';action=out/'Action.cpp';resolver=out/'resolver.cpp'
 run(['g++','-std=c++17','-Wall','-Wextra','-Werror','-Wno-unused-parameter','-ISource','Source/LocalAgentBridge.cpp','Source/LocalAgentEdit.cpp',str(action),str(resolver),'tests/cell_batch_host.cpp','-o',str(host)],cwd=tree)
 with socket.socket() as reserve:reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1]
 env={k:v for k,v in os.environ.items() if not k.upper().startswith('DNFT_BRIDGE_')};env.update(DNFT_BRIDGE_PORT=str(port),DNFT_BRIDGE_TOKEN=TOKEN,DNFT_BRIDGE_ALLOW_WRITE='1')
 proc=subprocess.Popen([str(host)],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
 tcp=[];probes=[];calls=[]
 def exchange(command):
  with socket.create_connection(('127.0.0.1',port),timeout=3) as sock:
   sock.sendall((TOKEN+'\t'+command+'\n').encode());raw=b''
   while True:
    chunk=sock.recv(131073)
    if not chunk:break
    raw+=chunk
    if raw.endswith(b'\n'):break
  return json.loads(raw)
 try:
  assert select.select([proc.stdout],[],[],5)[0] and proc.stdout.readline()=='ready\n'
  ctx=exchange('edit_context 0 0 0 0');identity=ctx['document_id'];before=ctx['cell']
  command='set_cells 0 '+identity+' 1 0 0 0 '+before+' 003 0103'+'00'*10
  for suffix in ('',' edit_frames'):
   tcp.append(('set_cells',suffix,normalize(exchange(command+suffix))))
  p=run_probe([sys.executable,str(tree/'tools/agent_bridge_probe.py'),'set_cells','edit_frames'],input=b'NEVER_READ_THIS_ON_INVALID_ARGV',env=env,capture_output=True,timeout=5)
  probes.append(('set_cells',p.returncode,p.stdout.replace(identity.encode(),b'IDENTITY'),p.stderr.replace(identity.encode(),b'IDENTITY')))
  before=exchange('edit_context 0 0 0 0')['cell']
  with adapter_errors('legacy') as errors:
   params=StdioServerParameters(command=sys.executable,args=[str(tree/'tools/dnft_mcp.py')],env=env,cwd=str(out))
   async with stdio_client(params,errlog=errors) as (read,write):
    async with ClientSession(read,write,read_timeout_seconds=8) as client:
     await client.initialize()
     args=dict(track=0,document_id=identity,cells=[dict(channel=0,pattern=0,row=0,expected_cell=before,changes={'note':{'note':2,'octave':3}})])
     for variant in (args,dict(args,edit_frames=True)):
      result=await client.call_tool('dnft_set_cells',variant);obj=result.model_dump(by_alias=True)
      for item in obj.get('content',[]):
       if item.get('type')=='text':item['text']=item['text'].replace(identity,'IDENTITY')
      calls.append(('dnft_set_cells',normalize(obj)))
  return dict(tcp=tcp,probes=probes,calls=calls)
 finally:
  finish_host(proc)

async def compare():
 assert (ROOT/'tools/dnft_mcp.py').is_file(), 'Run from the repository root'
 assert shutil.which('g++'), 'g++ must be available on PATH'
 assert shutil.which('git'), 'git must be available on PATH'

 with tempfile.TemporaryDirectory(prefix='dnft-frame-batch-diff-') as tmp:
  root=pathlib.Path(tmp);base=root/'base';base.mkdir();bwork=root/'bwork';bwork.mkdir();cwork=root/'cwork';cwork.mkdir()
  archive=run(['git','archive',BASE,'Source','tools','tests'])
  with tarfile.open(fileobj=io.BytesIO(archive)) as tar:tar.extractall(base,filter='data')
  b=await capture(base,bwork);c=await capture(ROOT,cwork)
  bm=await capture_matrix(base,bwork);cm=await capture_matrix(ROOT,cwork)
  for key in bm:b[key]+=bm[key];c[key]+=cm[key]
  bf=await capture_frame_pattern(base,bwork);cf=await capture_frame_pattern(ROOT,cwork)
  for key in bf:b[key]+=bf[key];c[key]+=cf[key]
  bi=await capture_insertion(base,bwork);ci=await capture_insertion(ROOT,cwork)
  for key in bi:b[key]+=bi[key];c[key]+=ci[key]
  bc=await capture_cells(base,bwork);cc=await capture_cells(ROOT,cwork)
  for key in bc:b[key]+=bc[key];c[key]+=cc[key]
  # The channel guide and the optional noise field are the only permitted legacy
  # changes; strip their exact text and schema so every other schema/description byte stays compared.
  for name in ('dnft_set_cell','dnft_set_cells'):
   text=c['schemas'][name]['description']
   assert text.count(CELL_GUIDE)==1 and text.rstrip().endswith(CELL_GUIDE),('channel guide',name)
   text=text.replace(CELL_GUIDE,'').replace(GUIDE_POINTER,'')
   if name=='dnft_set_cell':
    assert text.count(NOISE_POINTER)==1,('noise pointer',name)
    text=text.replace(NOISE_POINTER,'atomic note {note,octave}, instrument')
   changes=c['schemas'][name]['inputSchema']['$defs']['CellChanges']
   assert changes['properties'].pop('noise',None)==NOISE_FIELD and 'noise' not in changes.get('required',[]),('noise field',name)
   c['schemas'][name]['description']=text.rstrip()
   b['schemas'][name]['description']=b['schemas'][name]['description'].rstrip()
  # The requested additive probe command necessarily appears in argparse usage.
  # Permit only that exact advertised choice; all other stderr bytes stay exact.
  def additive_help_only(err):
   legacy = set(commands) | {'set_pitch', 'set_cell', 'frame_matrix', 'set_frame_pattern', 'insert_frame', 'set_cells'}
   def choices(match):
    names = match.group(0)[1:-1].decode('ascii').split(',')
    kept = [name for name in names if name not in ADDITIVE_VERBS]
    if len(names) == len(kept) + len(ADDITIVE_VERBS) and set(kept) == legacy:
     return ('{' + ','.join(kept) + '}').encode('ascii')
    return match.group(0)
   return re.sub(rb'\{[a-z_,]+\}', choices, err)
  c['probes']=[(cmd,code,out,additive_help_only(err)) for cmd,code,out,err in c['probes']]
  for side in (b,c):
   assert len(side['tcp'])==36 and len(side['probes'])==18 and len(side['calls'])==36 and len(side['schemas'])==18, ('coverage totals', {k:len(v) for k,v in side.items()})
  for key in b:
   assert b[key]==c[key],(key,[(x,y) for x,y in zip(b[key],c[key]) if x!=y][:3] if isinstance(b[key],list) else {'base': b[key], 'current': c[key]})
  return {'base':BASE,'native_replies':len(b['tcp']),'probe_exact_exit_stdout_stderr':len(b['probes']),'sdk_calls':len(b['calls']),'unchanged_tool_schemas':len(b['schemas']),'adapter_stderr':'empty','host_exit':0,'result':'PASS'}


def main():
 parser = argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--evidence-json', type=pathlib.Path,
                     help='write PASS totals or FAIL diagnostics to this artifact path')
 args = parser.parse_args()
 evidence = {'base': BASE, 'result': 'FAIL'}
 code = 1
 try:
  evidence = asyncio.run(compare())
  code = 0
 except Exception as exc:
  evidence['error_type'] = type(exc).__name__
  evidence['error'] = str(exc)
  traceback.print_exc()
 finally:
  print(json.dumps(evidence), flush=True)
  if args.evidence_json:
   args.evidence_json.parent.mkdir(parents=True, exist_ok=True)
   args.evidence_json.write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
 return code


if __name__ == '__main__':
 sys.exit(main())
