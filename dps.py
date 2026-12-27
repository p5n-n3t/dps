#!/usr/bin/env python3
"""DPS: responsive, read-only Docker inventory."""
import argparse, datetime as dt, glob, ipaddress, json, os, re, shutil, subprocess, sys, textwrap
from pathlib import Path
from urllib.parse import urlsplit

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=True).stdout
def clean(s):
    return re.sub(r'[\x00-\x1f\x7f-\x9f]', '', str(s))
def local_addresses():
    a={'localhost','127.0.0.1','::1','0.0.0.0','::'}
    try:
        for i in json.loads(run(['ip','-j','addr'])):
            a.update(x['local'] for x in i.get('addr_info',[]))
    except Exception: pass
    return a
def safe_url(s):
    try:
        p=urlsplit(s)
        return p.scheme in ('http','https') and p.hostname and not p.username and not p.password and not p.query and not p.fragment and not re.search(r'[\s\x00-\x1f]',s)
    except ValueError: return False
def route(out,url,origin):
    if safe_url(url) and safe_url(origin):
        p=urlsplit(origin)
        try: port=p.port or (443 if p.scheme=='https' else 80)
        except ValueError: return
        out.append((p.hostname,port,url))
def nginx_routes(data):
    out=[]
    # Parse individual loaded config files; recognize aaPanel domain-specific include files.
    sections=re.split(r'^# configuration file (.+?):\s*$',data,flags=re.M)
    if len(sections)==1: sections=['','',data]
    upstream={}
    for name,body in zip(sections[1::2],sections[2::2]):
        body=re.sub(r'(?m)^\s*#.*$','',body)
        for m in re.finditer(r'\bupstream\s+([\w.-]+)\s*\{([^{}]*)\}',body):
            peers=re.findall(r'\bserver\s+([^\s;]+)',m[2])
            if len(peers)==1: upstream[m[1]]=peers[0]
    for name,body in zip(sections[1::2],sections[2::2]):
        body=re.sub(r'(?m)^\s*#.*$','',body)
        # Tokenize braces and directives, retaining server and location context.
        stack=[]; blocks=[]; buf=''
        for token in re.findall(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[^{};\s]+|[{};]',body):
            if token=='{':
                b={'head':buf.strip(),'directives':[],'children':[]}
                (stack[-1]['children'] if stack else blocks).append(b); stack.append(b); buf=''
            elif token=='}':
                if stack: stack.pop()
                buf=''
            elif token==';':
                if stack: stack[-1]['directives'].append(buf.strip())
                buf=''
            else: buf+=(' ' if buf else '')+token
        def walk(b,hosts=(),scheme='https',path=''):
            head=b['head']; ds=b['directives']
            if head=='server':
                hosts=tuple(h for d in ds if d.startswith('server_name ') for h in d.split()[1:] if re.fullmatch(r'[A-Za-z0-9.-]+\.[A-Za-z]{2,}',h))
                scheme='https' if any(d.startswith('listen ') and ('443' in d.split() or ':443' in d or 'ssl' in d.split()) for d in ds) else 'http'
            if head.startswith('location '):
                parts=head.split()
                path=parts[-1] if len(parts)>1 and parts[-1].startswith('/') and not re.search(r'[\s$*()]',parts[-1]) else ''
            if not hosts:
                match=re.search(r'/proxy/([^/]+)/',name)
                if match and re.fullmatch(r'[A-Za-z0-9.-]+\.[A-Za-z]{2,}',match[1]): hosts=(match[1],)
            for d in ds:
                if d.startswith('proxy_pass '):
                    origin=d.split(None,1)[1].strip('"\'')
                    try:
                        p=urlsplit(origin)
                        if p.hostname in upstream: origin=p.scheme+'://'+upstream[p.hostname]
                        for h in hosts: route(out,scheme+'://'+h+path,origin)
                    except ValueError: pass
            for c in b['children']: walk(c,hosts,scheme,path)
        for b in blocks: walk(b)
    # prefer HTTPS where both protocols map to the same target
    return [r for r in out if not (r[2].startswith('http://') and (r[0],r[1],'https://'+r[2][7:]) in out)]
def discover(args,config):
    routes=[]; warnings=[]
    nginx=next((p for p in ['/www/server/nginx/sbin/nginx',shutil.which('nginx')] if p and os.path.isfile(p)),None)
    if nginx:
        try: routes+=nginx_routes(run((['sudo','-n'] if args.sudo_proxy else [])+[nginx,'-T']))
        except Exception: warnings.append('Nginx unavailable; try --sudo-proxy')
    for pat in ['~/.cloudflared/*.yml','~/.cloudflared/*.yaml','/etc/cloudflared/*.yml','/etc/cloudflared/*.yaml']:
        for f in glob.glob(os.path.expanduser(pat)):
            try:
                host=None
                try: content=Path(f).read_text()
                except PermissionError:
                    if not args.sudo_proxy: raise
                    content=run(['sudo','-n','cat',f])
                for line in content.splitlines():
                    m=re.match(r'^\s*(?:-\s*)?hostname:\s*([A-Za-z0-9.-]+)\s*$',line)
                    if m: host=m[1]
                    m=re.match(r'^\s*service:\s*["\']?(https?://[^\s"\']+)',line)
                    if m and host: route(routes,'https://'+host,m[1]); host=None
                    if re.match(r'^\s*-\s+service:',line): host=None
            except (OSError,subprocess.SubprocessError): warnings.append('Some tunnel configs unreadable')
    for r in config.get('routes',[]):
        if isinstance(r,dict): route(routes,r.get('url',''),r.get('origin',''))
    if args.cloudflare:
        import urllib.request
        cf=config.get('cloudflare',{}); token=os.getenv(cf.get('token_env','DPS_CLOUDFLARE_TOKEN'),'')
        account=cf.get('account_id','')
        if not token or not re.fullmatch(r'[a-fA-F0-9]{32}',account): warnings.append('Cloudflare read token or account missing')
        else:
            for tunnel in cf.get('tunnel_ids',[]):
                if not re.fullmatch(r'[a-fA-F0-9-]{36}',tunnel): continue
                try:
                    url='https://api.cloudflare.com/client/v4/accounts/'+account+'/cfd_tunnel/'+tunnel+'/configurations'
                    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+token})
                    with urllib.request.urlopen(req,timeout=8) as response: cfg=json.load(response)
                    for entry in cfg.get('result',{}).get('config',{}).get('ingress',[]):
                        if entry.get('hostname') and not entry.get('path'): route(routes,'https://'+entry['hostname'],entry.get('service',''))
                except Exception: warnings.append('Cloudflare tunnel lookup failed')
    return sorted(set(routes)),warnings

def duration(s):
    try:
        seconds=max(0,int((dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(re.sub(r'(\.\d{6})\d+Z$',r'\1+00:00',s).replace('Z','+00:00'))).total_seconds()))
        return (str(seconds//86400)+'d'+str(seconds%86400//3600)+'h' if seconds>=86400 else str(seconds//3600)+'h'+str(seconds%3600//60)+'m' if seconds>=3600 else str(seconds//60)+'m')
    except (TypeError,ValueError,OverflowError): return '-'
def collect(items,routes,config):
    result=[]; locals_=local_addresses()
    for d in items:
        labels=d.get('Config',{}).get('Labels') or {}; name=d['Name'].lstrip('/')
        group=labels.get('com.docker.compose.project') or name
        short=labels.get('com.docker.compose.service') or name
        group=config.get('groups',{}).get(group,{'ollama_and_openwebui':'Ollama / Open WebUI','openwebui-ollama':'Ollama / Open WebUI'}.get(group,group))
        short=config.get('names',{}).get(name,short)
        n=d.get('NetworkSettings') or {}; nets=n.get('Networks') or {}
        ips=sorted({v[k] for v in nets.values() for k in ('IPAddress','GlobalIPv6Address') if v.get(k)})
        ports=[]; targets=set()
        for key,bindings in (n.get('Ports') or {}).items():
            port,proto=key.split('/'); suffix='' if proto=='tcp' else '/'+proto
            targets.update((x,int(port)) for x in ips)
            if not bindings: ports.append(port+suffix+' int')
            else:
                for bind in bindings:
                    hp=bind['HostPort']; addr=bind['HostIp']
                    if not hp: continue
                    targets.add((addr,int(hp)))
                    if addr in ('0.0.0.0','::'): targets.update((a,int(hp)) for a in locals_)
                    elif addr in ('127.0.0.1','::1'): targets.add(('localhost',int(hp)))
                    desc=hp+'>'+port+suffix
                    if desc not in ports: ports.append(desc)
        for alias in {name,short,*[a for v in nets.values() for a in (v.get('Aliases') or [])]}:
            for key in (n.get('Ports') or {}): targets.add((alias,int(key.split('/')[0])))
        urls=sorted({url for host,port,url in routes if (host,port) in targets})
        urls+= [u for u in config.get('urls',{}).get(name,[]) if safe_url(u) and u not in urls]
        st=d['State']; state=st.get('Health',{}).get('Status') if st.get('Status')=='running' else st.get('Status')
        state=state or st.get('Status','unknown')
        result.append(dict(group=clean(group),name=clean(short),full_name=clean(name),id=d['Id'][:12],state=state,uptime=duration(st.get('StartedAt')) if st.get('Running') else '-',ip=', '.join(ips) or '-',ports=', '.join(ports) or '-',urls=urls))
    return sorted(result,key=lambda r:(r['group'],r['name'],r['id']))
def render(rows,w,color=False,links=False,layout='auto',full=False):
    w=max(20,w); out=[]; c=lambda s,n: '\x1b['+str(n)+'m'+s+'\x1b[0m' if color else s
    def wrap(s,n): return textwrap.wrap(clean(s),max(1,n),break_long_words=True,break_on_hyphens=False) or ['']
    def hyperlink(s,url): return '\x1b]8;;'+url+'\x1b\\'+s+'\x1b]8;;\x1b\\' if links else s
    def state(s): return c(s,32 if s in ('healthy','running') else 33 if s in ('starting','restarting') else 31)
    wide=layout=='table' or (layout=='auto' and w>=105)
    if wide and w<70: wide=False
    current=None
    for r in rows:
        if r['group']!=current:
            current=r['group']; out+=['',*[c(x,36) for x in wrap('== '+current,w)],c('-'*w,90)]
            if wide:
                widths=[max(13,(w-62)//2),12,10,8,15]; widths+=[w-sum(widths)-10]
                if widths[-1]<8: wide=False
                else: out.append(c('  '.join(s.ljust(n) for s,n in zip(['NAME','ID','STATE','UPTIME','DOCKER IP','HOST>CONT'],widths)),1))
        name=r['full_name'] if full else r['name']
        if wide:
            values=[name,r['id'],r['state'],r['uptime'],r['ip'],r['ports']]
            lines=[wrap(s,n) for s,n in zip(values,widths)]
            for j in range(max(map(len,lines))):
                cells=[(a[j] if j<len(a) else '').ljust(n) for a,n in zip(lines,widths)]
                cells[2]=state(cells[2]) if j==0 else cells[2]
                out.append('  '.join(cells).rstrip())
            for u in r['urls']:
                for line in wrap(u,w-5): out.append('  -> '+hyperlink(line,u))
        else:
            out.extend(c(x,1) for x in wrap(name,w))
            for key,val in [('STATE',r['state']+' / '+r['uptime']),('ID',r['id']),('IP',r['ip']),('PORT',r['ports'])]:
                n=7
                for j,line in enumerate(wrap(val,w-n)):
                    out.append((key.ljust(n) if j==0 else ' '*n)+(state(line) if key=='STATE' else line))
            for u in r['urls']:
                for j,line in enumerate(wrap(u,w-7)): out.append(('URL'.ljust(7) if j==0 else ' '*7)+hyperlink(line,u))
        out.append(c('-'*w,90))
    if not rows: out.append('No matching containers.')
    return '\n'.join(out).lstrip('\n')
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('-a','--all',action='store_true'); p.add_argument('--width',type=int)
    p.add_argument('--layout',choices=['auto','table','compact'],default='auto')
    p.add_argument('--json',action='store_true'); p.add_argument('--no-color',action='store_true')
    p.add_argument('--no-links',action='store_true'); p.add_argument('--full-names',action='store_true')
    p.add_argument('--sudo-proxy',action='store_true',help='read active nginx config using noninteractive sudo')
    p.add_argument('--no-proxy',action='store_true'); p.add_argument('--filter',default='')
    p.add_argument('--cloudflare',action='store_true',help='query configured remote tunnels using a scoped read-only API token from the environment')
    p.add_argument('--version',action='version',version='DPS 0.2.0')
    p.add_argument('--config',default=os.path.expanduser('~/.config/dps/config.json'))
    args=p.parse_args()
    try:
        cfg=json.loads(Path(args.config).read_text()) if Path(args.config).exists() else {}
        routes,warnings=([],[]) if args.no_proxy else discover(args,cfg)
        ids=run(['docker','ps']+(['-a'] if args.all else [])+['-q']).split()
        items=json.loads(run(['docker','inspect',*ids])) if ids else []
        rows=collect(items,routes,cfg)
        rows=[r for r in rows if args.filter.lower() in (r['group']+' '+r['full_name']+' '+r['state']).lower()]
        if args.json: print(json.dumps(rows,indent=2))
        else:
            tty=sys.stdout.isatty()
            print(render(rows,args.width or shutil.get_terminal_size((80,24)).columns,tty and not args.no_color and 'NO_COLOR' not in os.environ,tty and not args.no_links,args.layout,args.full_names))
        for msg in warnings:
            if args.json: print('dps: '+msg,file=sys.stderr)
            else:
                for line in textwrap.wrap('dps: '+msg,max(20,args.width or shutil.get_terminal_size((80,24)).columns)):
                    print(line,file=sys.stderr)
    except (OSError,ValueError,subprocess.SubprocessError) as e:
        print('dps: inventory failed: '+str(e),file=sys.stderr); return 1
    return 0
if __name__=='__main__': sys.exit(main())
