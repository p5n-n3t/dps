import os, re, subprocess, unittest, pty, fcntl, termios, struct, errno
import dps
ANSI=re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]|\x1b\]8;;.*?\x1b\\')
class DPS(unittest.TestCase):
    def test_routes(self):
        config='''# configuration file /etc/nginx/conf.d/test.conf:
server { listen 443 ssl; server_name demo.example.com;
location /api/ { proxy_pass http://127.0.0.1:4000; } }'''
        self.assertIn(('127.0.0.1',4000,'https://demo.example.com/api/'),dps.nginx_routes(config))
    def test_widths(self):
        row=dict(group='a-very-long-compose-project',name='long-container-name',full_name='a-very-long-full-container-name',id='abcdef123456',state='healthy',uptime='10d8h',ip='172.18.0.1, 2001:db8::abcd',ports='4000>8080, 4001>8081, 123>123/udp',urls=['https://long-host.example.com/a/really/long/path'])
        for w in (24,32,40,42,48,60,80,105,120,160,240):
            for layout in ('auto','compact','table'):
                for line in dps.render([row],w,True,True,layout).splitlines():
                    self.assertLessEqual(len(ANSI.sub('',line)),w,(w,layout,line))
    @unittest.skipUnless(os.environ.get('DPS_LIVE_TEST')=='1','requires Docker host')
    def test_live_pty(self):
        expected=subprocess.check_output(['docker','ps','-q'],text=True).split()
        for w in (24,32,40,42,48,60,80,105,120,160,240):
            master,slave=pty.openpty()
            fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',30,w,0,0))
            p=subprocess.Popen(['python3','dps.py','--sudo-proxy'],stdout=slave,stderr=slave)
            os.close(slave); data=b''
            try:
                while True:
                    try: part=os.read(master,65536)
                    except OSError as e:
                        if e.errno==errno.EIO: break
                        raise
                    if not part: break
                    data+=part
            finally: os.close(master)
            self.assertEqual(p.wait(timeout=30),0)
            for line in ANSI.sub('',data.decode()).splitlines():
                self.assertLessEqual(len(line),w,(w,line))
            for cid in expected: self.assertIn(cid,ANSI.sub('',data.decode()))
            if not expected: self.assertIn('No matching containers',data.decode())
            print('Verified actual PTY:',w,'columns')
if __name__=='__main__': unittest.main()
